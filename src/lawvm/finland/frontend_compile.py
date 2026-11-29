"""Frontend extraction pipeline for Finnish amendment replay.

This module contains ``normalize_and_compile_ops`` — the orchestrator for the
entire PEG-to-AmendmentOp pipeline — along with the helpers that exist solely
to serve it.

Extracted from ``grafter.py`` (Tier-3 extraction per GRAFTER_DECOMPOSITION_ANALYSIS.md,
Phase N).  ``grafter.py`` re-exports all public names from this module for
backward compatibility.

Pipeline stages executed here:
1. PEG extraction (``extract_johtolause_legal_ops``)
2. LO normalization chain (chapter-scope strips/assignments)
3. ``AmendmentOp`` conversion via ``AmendmentOp.from_lo``
4. Johtolause supplement passes (item-shift, named table row)
5. Metadata enrichment (source statute/date/title on every op)
6. Fallback parsers (heuristic, body-root-replace, title)
7. Frontend observation emission (deduplication signals, scope-anchor analysis)
"""

from collections import Counter, OrderedDict
import contextvars
import copy
from contextlib import contextmanager
from functools import lru_cache, wraps
import hashlib
import logging
import re
from lawvm.core.regex_safety import compile_classifier_regex
from dataclasses import dataclass, field, replace as dc_replace
from datetime import date
from difflib import SequenceMatcher
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, ParamSpec, TypeVar, cast
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence

import lxml.etree as etree

from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

_SECTION_LABEL_ORDER_RE = compile_classifier_regex(
    r"(\d+)([a-z]?)",
    flags=re.I,
    classifier_id="fi.frontend_compile.section_label_order",
    enable_prefilter=True,
)
_DIGITS_RE = compile_classifier_regex(
    r"\d+",
    classifier_id="fi.frontend_compile.digits",
    enable_prefilter=True,
)
_LETTER_SUFFIX_SECTION_RE = compile_classifier_regex(
    r"(?P<stem>\d+)[a-z]",
    flags=re.I,
    classifier_id="fi.frontend_compile.letter_suffix_section",
    enable_prefilter=True,
)
_LETTER_SUFFIX_CONTINUATION_PREVIOUS_RE = compile_classifier_regex(
    r"(\d+)([a-z]?)",
    flags=re.I,
    classifier_id="fi.frontend_compile.letter_suffix_continuation_previous",
    enable_prefilter=True,
)
_LETTER_SUFFIX_CONTINUATION_CURRENT_RE = compile_classifier_regex(
    r"(\d+)([a-z])",
    flags=re.I,
    classifier_id="fi.frontend_compile.letter_suffix_continuation_current",
    enable_prefilter=True,
)

_NAMED_TABLE_ROW_SINGLE_ROOT_SCOPE_RULE_ID = (
    "fi.named_table_row_single_live_unique_root_scope.v1"
)

# A source-declared ``... joka samalla siirretään N lukuun`` rider can arrive
# after scope lowering has already put the exact section target under ``N``.
# In that shape the destination is represented by the typed target address;
# retain the rider as evidence but mark the exact, source-owned proof so the
# timeline waist does not mistake it for an unowned second migration.
_SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG = (
    "same_destination_move_replace_rider"
)
_SAME_DESTINATION_MOVE_REPLACE_RIDER_RULE_ID = (
    "LOWER.SAME_DESTINATION_MOVE_REPLACE_RIDER"
)

# The parser's token span is the typed owner of an operation's source clause.
# This rule only projects that already-owned span onto the raw amendment bytes
# for evidence; it never derives target/action semantics and fails closed when
# the normalized span is absent, split by markup, or repeated in the artifact.
FI_PARSE_WITNESS_SOURCE_ANCHOR_RULE_ID = "fi.source_anchor.parse_witness_span.v1"
FI_PARSE_WITNESS_CONTEXT_ANCHOR_RULE_ID = (
    "fi.source_anchor.parse_witness_preceding_citation.v1"
)

# Source-anchor projection is a pure evidence computation.  Cited-version
# scope compilation can revisit one immutable amendment source under many live
# master snapshots, so re-scanning the same raw bytes for the same typed parser
# span is avoidable.  The key is content-addressed and carries no XML root;
# retaining the bounded result across amendment boundaries is therefore safe.
_SOURCE_ANCHOR_CACHE_MAX = 16_384

@dataclass(frozen=True, slots=True)
class _SourceAnchorCacheKey:
    source_artifact_id: str
    source_sha256: str
    parser_text_sha256: str
    source_span: tuple[int, int]


_source_anchor_cache: "OrderedDict[_SourceAnchorCacheKey, SourceAnchor | None]" = OrderedDict()

# A cited-version sidecar can mention both language manifestations of one
# section while the operative source expression owns one exact descendant.
# In that shape the sidecar is provenance evidence, not a reason to discard
# the parser-owned descendant operation.  The operation remains unretimed and
# carries no guessed target-version dependency.
FI_DESCENDANT_TARGET_VERSION_PROVENANCE_ONLY_RULE_ID = (
    "fi.target_version_selector.descendant_provenance_only.v1"
)
FI_HEADING_TARGET_VERSION_PROVENANCE_ONLY_RULE_ID = (
    "fi.target_version_selector.heading_provenance_only.v1"
)
# The late target-version passes may use this proof to avoid re-running a
# binder whose typed output is already present on every affected operation.
# This names the optimisation boundary; it does not grant replay authority.
FI_TARGET_VERSION_BINDING_STABLE_PASS_RULE_ID = (
    "fi.target_version_binding.stable_pass.v1"
)

if TYPE_CHECKING:
    from lawvm.core.provenance import SourceAnchor
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingDisagreement,
    )
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.statute import ReplayState

from lawvm.core.filter_result import (
    FilterResult,
    RejectedItem,
    assert_filter_result_conservation,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TargetVersionDependency,
    require_exact_legal_address_projection,
)
from lawvm.core.provenance import (
    ExpiryOverride,
    SourceAnchor,
    compute_source_anchor,
    compute_source_anchor_after_unique_context,
)
from lawvm.core.ir_helpers import irnode_to_text, structural_subtree_hash
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.compile_result import StrictProfile
from lawvm.core.phase_result import Finding
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.statute_validity import expires_on_from_valid_until
from lawvm.core.target_scope import TargetUnitKind
from lawvm.core.target_selector import ScopeStatus, TargetScope, TargetSelector
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalEventKind,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.ops import FailedOp
from lawvm.finland.ops import ScopeConfidence
from lawvm.finland.ops import ScopeResolutionConfidence, ScopeResolutionSource
from lawvm.finland.ops import classify_legal_operation_conversion_skip
from lawvm.finland.ops import validate_fi_repeal_payload
from lawvm.finland.ops import (
    lo_with_added_scope_tag,
    lo_with_scope_confidence,
    normalize_scope_confidence,
    projection_scope_confidence,
    projection_scope_confidence_for_op,
)
from lawvm.finland.ops import _lo_with_path_update
from lawvm.finland.ops import _op_target_subsection_label
from lawvm.finland.ops import move_destination_from_unit_kind
from lawvm.finland.normalize import (
    _sec1_fallback_peg_skip_required,
    _extract_root_replace_ops_from_body_fallback,
    _dedupe_fallback_ops_ir,
    parse_ops_fallback_heuristic_with_coverage,
    parse_ops_title_fallback,
)
from lawvm.core.clause_ast import ClauseAstLoweringDiagnostic
from lawvm.finland.johtolause import (
    ClauseParseResult,
    extract_legal_ops_from_parse_result as extract_johtolause_legal_ops_from_parse_result,
    parse_clause as parse_johtolause_clause,
)
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.johtolause.api import (
    ClauseParserEvidenceTape,
    prepare_clause_parser_evidence,
)
from lawvm.finland.johtolause.surface_model import (
    SurfaceTargetVersionBinding,
    SurfaceWitness,
)
from lawvm.finland.source_language import (
    FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
    FI_TARGET_VERSION_BINDING_RULE_ID,
    FI_TARGET_VERSION_CHAIN_LATEST_RULE_ID,
    SourceExpressionLanguageWitness,
    TargetVersionLanguageAdmissionProof,
    TargetVersionLanguageCandidate,
    TargetVersionLanguage,
    TargetVersionConstruction,
    language_admission_source_witness,
    source_expression_language_witness,
)
from lawvm.finland.target_version_recovery import (
    FI_TARGET_VERSION_RECOVERY_DEFER_RULE_ID,
    TargetVersionRecoveryBinding,
    TargetVersionRecoveryBindingSet,
)
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_OFF,
    PARSE_TOTALITY_SAMPLED,
    ParseTotalityPolicy,
)
from lawvm.finland.johtolause.dotted_target_resolution import (
    DOTTED_SOURCE_PROOF_BLOCKED_FINDING_KIND,
    DOTTED_SOURCE_PROOF_FINDING_KIND,
    resolve_dotted_subprovision_operations,
)
from lawvm.finland.johtolause_supplements import (
    _MIXED_EXPLICIT_TARGET_TAG,
    _NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID,
    _tag_explicit_item_shift_after_repeal_hints,
    _tag_numbered_table_target_clause_ops,
    _supplement_mixed_explicit_clause_ops,
    _supplement_item_and_moment_clause_ops,
    _supplement_jolloin_moment_renumber_ops,
    _supplement_missing_repeals_after_item_shift_clause,
    _supplement_named_table_row_mixed_clause_ops,
    _supplement_sparse_osalta_row_omission_repeals,
    _tag_named_table_row_single_clause_ops,
)
from lawvm.finland.scope import (
    _johtolause_explicitly_mentions_chaptered_section_target,
    _same_label_move_sections_for_chapter,
    _unique_section_chapter,
    infer_letter_suffix_section_chapter_from_stem_host,
    strip_unjustified_chapter_scope_from_unique_sections as _strip_unjustified_chapter_scope_from_unique_sections,
    assign_chapter_scope_from_johtolause as _assign_chapter_scope_from_johtolause,
    assign_scope_from_renumber_destinations as _assign_scope_from_renumber_destinations,
)
from lawvm.finland.cited_scope_artifact import (
    CitedScopeQueryBatch,
    CitedScopeQueryProduct,
    CitedScopeSourceAccount,
    CitedScopeSourceAccountResidual,
    CitedScopeTopologyDigest,
    CitedVersionScopeArtifact,
    cited_scope_topology_digest,
    project_cited_scope_artifact,
)
from lawvm.finland.cited_scope_state_account import (
    CitedScopeStateReadAccount,
    FallbackFamily,
)
from lawvm.finland.scoped_section_resolver import section_paths_for_label
from lawvm.finland.references.sections import parse_body_provision_tail
from lawvm.finland.metadata import (
    TemporaryProvisionExpiryOverride,
    TemporarySectionExpiryOverride,
    _statute_issue_date,
    _amendment_effective_date,
    _amendment_expiry_date,
    _expiry_date_precedes_effective_date,
    _infer_expiry_date_from_temporary_payload_text,
    _temporary_provision_expiry_overrides,
    _temporary_section_expiry_overrides,
    _parse_section_list_labels,
    _normalize_fi_parse_text,
    _metadata_is_supported_formula,
    _metadata_source_xml_path,
    parse_whole_law_validity,
    get_johtolause,
)

from lawvm.finland.corpus import get_corpus
from lawvm.finland.fallback_op_ids import mint_fallback_op_id
from lawvm.finland.helpers import (
    _expand_section_range,
    _normalize_source_part_num,
    _normalize_source_section_num,
    _norm_num_token,
)
from lawvm.finland.frontend_observations import (
    _duplicate_frontend_target_observations,
    _destinationless_move_or_relabel_observations,
    _semantic_collapse_move_or_renumber_observations,
    _scope_anchor_dependence_observations,
)
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.target_selector_facades import fi_section_target, replace_target

_WHITESPACE_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="fi.frontend_compile.whitespace",
    enable_prefilter=False,
)
_TEMPORARY_SECTION_PREFIX_RE = compile_classifier_regex(
    r"^\s*(?:uusi|uudet)\s*",
    flags=re.IGNORECASE,
    classifier_id="fi.frontend_compile.temporary_section_prefix",
    enable_prefilter=False,
)
_TEMPORARY_CHAPTER_TARGET_RE = re.compile(
    r"\b(?:uusi\s+)?\d+\s*[a-z]?\s+luku\b",
    flags=re.IGNORECASE,
)

logger = logging.getLogger(__name__)

# Stable witness rule id minted on structural ops recovered by the
# fallback-extraction lane (Heuristic #29, parse_ops_fallback_heuristic_with_coverage).
# These ops carry op.fallback_provenance=True and the
# "extraction_fallback_heuristic" extraction-provenance tag, but no parser-rule
# witness; this id makes the lane visible to the spec ledger.  Diagnostic-only
# metadata with zero replay semantics.
FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID = "fi.fallback_extraction_recovery"
FI_HISTORICAL_TOP_LEVEL_KOHTA_SUBSECTION_RULE_ID = (
    "fi.historical_top_level_kohta_as_subsection"
)
FI_ACT_WIDE_BODY_SECTION_REPLACE_RULE_ID = "fi.act_wide_body_section_replace"
FI_BODY_ROOT_REPLACE_FALLBACK_RULE_ID = "fi.body_root_replace_fallback"
FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID = "fi.enacting_formula_body_replace_fallback"
FI_ENACTING_FORMULA_BODY_INSERT_FALLBACK_RULE_ID = "fi.enacting_formula_body_insert_fallback"
FI_TITLE_FALLBACK_RULE_ID = "fi.title_fallback"
FI_MIXED_EXPLICIT_TARGET_CANONICAL_OPERATION_RULE_ID = (
    "fi.mixed_explicit_target_canonical_operation.v1"
)
FI_BODY_PART_SCOPE_FROM_SOURCE_BODY_RULE_ID = (
    "fi_body_part_scope_from_source_body"
)
FI_LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID = (
    "fi_live_chapter_owner_part_scope_for_section_insert"
)
FI_OPERATION_SOURCE_PART_SCOPE_WITHOUT_CHAPTER_RULE_ID = (
    "fi.operation_source_part_scope_without_chapter.v1"
)
FI_LETTER_SUFFIX_DESCENDANT_SCOPE_FROM_STEM_RULE_ID = (
    "fi.letter_suffix_descendant_scope_from_stem.v1"
)
_OPERATION_SOURCE_PART_SCOPE_TAG = "operation_source_part_scope_without_chapter"
_LETTER_SUFFIX_STEM_SCOPE_TAG = "chapter_scope_from_letter_suffix_stem_host"


@dataclass(frozen=True, slots=True)
class _PartScopeCompletion:
    """Typed result for source-body part/chapter scope completion."""

    part: str
    chapter: str
    rule_id: str


@dataclass(frozen=True, slots=True)
class _FrontendTargetView:
    """Typed target facts used by frontend elaboration and fallback filters."""

    target_unit_kind: TargetUnitKind
    target_section: str
    target_chapter: str | None
    target_part: str | None
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None


@lru_cache(maxsize=4096)
def _frontend_target_view(selector: TargetSelector) -> _FrontendTargetView:
    """Read target facts directly from the stored typed selector."""
    target_chapter: str | None = None
    target_part: str | None = None
    for segment in selector.scope.path:
        if segment.kind == "chapter":
            target_chapter = segment.label
        elif segment.kind == "part":
            target_part = segment.label

    target_section = ""
    target_unit_kind: str | None = None
    target_paragraph: int | None = None
    target_item: str | None = None
    target_subitem: str | None = None
    for segment in selector.relative_path:
        if segment.kind in {"section", "chapter", "part"}:
            target_unit_kind = segment.kind
            target_section = segment.label
        elif segment.kind == "subsection":
            target_paragraph = int(segment.label)
        elif segment.kind == "item":
            target_item = segment.label
        elif segment.kind == "subitem":
            target_subitem = segment.label

    if target_unit_kind not in {"section", "chapter", "part"}:
        raise ValueError(
            "frontend target selector has no supported unit focus: "
            f"{selector.relative_path!r}"
        )
    return _FrontendTargetView(
        target_unit_kind=target_unit_kind,
        target_section=target_section,
        target_chapter=target_chapter,
        target_part=target_part,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_subitem=target_subitem,
        target_special=selector.special_raw,
    )


FI_ADDITIVE_FALLBACK_CANONICAL_TARGET_OWNED_REASON = (
    "ELAB.ADDITIVE_FALLBACK_CANONICAL_TARGET_ALREADY_OWNED"
)
_PARENTHESIZED_LEADING_LABEL_RE = re.compile(r"^\s*\((\d+(?:\s*[a-z])?)\)")
_POSTPOSED_KOHTA_LABELS_RE = re.compile(
    r"\bkohd(?:an|at|ien)\s+([0-9a-zA-Z\s,–—\-]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _AdditiveFallbackTargetIdentity:
    """Canonical syntax identity used only to partition fallback candidates."""

    action: OpType
    target_path: tuple[tuple[str, str], ...]
    target_scope_status: str
    target_special: FacetKind | None
    destination_path: tuple[tuple[str, str], ...]
    destination_special: FacetKind | None


@dataclass(frozen=True, slots=True)
class _AdditiveFallbackClaimIdentity:
    """Scope-independent identity for detecting weaker duplicate proposals."""

    action: OpType
    relative_target_path: tuple[tuple[str, str], ...]
    target_special: FacetKind | None
    destination_path: tuple[tuple[str, str], ...]
    destination_special: FacetKind | None


@dataclass(frozen=True, slots=True)
class _AdditiveFallbackAdmission:
    """Conserved additive-fallback candidate partition and its receipts."""

    partition: FilterResult[AmendmentOp]
    findings: tuple[Finding, ...]

# ---------------------------------------------------------------------------
# _tree_title — tiny lxml helper, lives here because it was first introduced
# to serve _enrich_ops_from_amendment_tree.  Re-exported from grafter.py.
# ---------------------------------------------------------------------------


def _tree_title(tree: "etree._Element") -> str:
    """Extract the document title text from an AKN lxml tree."""
    title_el = tree.find(".//{*}docTitle")
    return etree.tostring(title_el, method="text", encoding="unicode").strip() if title_el is not None else "Unknown"


def _ambiguous_unscoped_additive_fallback_insert_observation(
    existing_ops: list[AmendmentOp],
    fallback_op: AmendmentOp,
    *,
    amendment_id: str,
) -> Finding | None:
    """Reject unscoped additive fallback item inserts when section ownership is multi-scoped."""
    if (
        fallback_op.op_type != OpType.INSERT
        or _frontend_target_view(fallback_op.target_selector).target_chapter is not None
        or _frontend_target_view(fallback_op.target_selector).target_section is None
        or _frontend_target_view(fallback_op.target_selector).target_paragraph is None
        or _frontend_target_view(fallback_op.target_selector).target_item is None
        or _frontend_target_view(fallback_op.target_selector).target_special is not None
        or not has_recognizer(fallback_op.provenance, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC)
    ):
        return None

    candidate_chapters = sorted(
        {
            _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)
            for op in existing_ops
            if _frontend_target_view(op.target_selector).target_section == _frontend_target_view(fallback_op.target_selector).target_section and _frontend_target_view(op.target_selector).target_chapter
        }
    )
    if len(candidate_chapters) <= 1:
        return None

    return Finding(
        kind="ELAB.REJECTED_OPERATION",
        role="observation",
        stage="frontend_compile",
        detail={
            "message": "Unscoped additive fallback insert was rejected because the amendment carries multiple explicit chapter-scoped owners for that section.",
            "reason_code": "ELAB.AMBIGUOUS_UNSCOPED_FALLBACK_INSERT_MULTI_SCOPE",
            "description": fallback_op.description(),
            "target_section": _frontend_target_view(fallback_op.target_selector).target_section,
            "target_paragraph": _frontend_target_view(fallback_op.target_selector).target_paragraph,
            "target_item": _frontend_target_view(fallback_op.target_selector).target_item,
            "candidate_chapters": candidate_chapters,
        },
        source_statute=amendment_id,
        blocking=False,
    )


def _direct_child_localname(el: "etree._Element") -> str:
    tag = el.tag
    return str(tag).rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _section_num_label(el: "etree._Element") -> str:
    num_el = el.find("{*}num")
    if num_el is None or not num_el.text:
        return ""
    return _normalize_source_section_num(num_el.text)


def _direct_subsection_num_label(el: "etree._Element") -> str | None:
    num_el = el.find("{*}num")
    if num_el is None or not num_el.text:
        return None
    label = _norm_num_token(re.sub(r"\s*(?:mom(?:entti)?|momentin).*$", "", num_el.text).strip())
    return label or None


@dataclass(frozen=True, slots=True)
class _SourceBodyLabelIndex:
    """Call-local structural facts for repeated source-body label queries.

    The index contains only the typed label facts the incumbent predicates
    derive.  It stores no XML element or source root and has no replay
    authority; the enclosing normalization call owns its lifetime.
    """

    parenthesized_payload_labels_by_section: dict[str, frozenset[str]]
    direct_subsection_labels_by_section: dict[
        str,
        tuple[tuple[str | None, ...], ...],
    ]
    flat_whole_section_keys: frozenset[tuple[str, str | None]]


def _build_source_body_label_index(
    muutos_tree: "etree._Element",
) -> _SourceBodyLabelIndex:
    parenthesized_payload_labels: dict[str, set[str]] = {}
    direct_subsection_labels: dict[str, list[tuple[str | None, ...]]] = {}
    flat_whole_section_keys: set[tuple[str, str | None]] = set()

    for section in muutos_tree.findall(".//{*}section"):
        section_label = _section_num_label(section)
        parenthesized = parenthesized_payload_labels.setdefault(section_label, set())
        for paragraph in section.findall(".//{*}p"):
            text = etree.tostring(paragraph, method="text", encoding="unicode").strip()
            # lawvm-regex: prefilter leading (N) label lexer over the amendment's own body <p> text payload; pure label-token shape, mints no legal state
            match = _PARENTHESIZED_LEADING_LABEL_RE.match(text)
            if match is not None:
                parenthesized.add(_norm_num_token(match.group(1)))
        direct_subsection_labels.setdefault(section_label, []).append(
            tuple(
                _direct_subsection_num_label(child)
                for child in section
                if _direct_child_localname(child) == "subsection"
            )
        )

    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is not None:
        for section in body.findall(".//{*}section"):
            num_el = section.find("{*}num")
            if num_el is None or not num_el.text:
                continue
            parent = section.getparent()
            if parent is None or etree.QName(parent.tag).localname not in {"body", "hcontainer"}:
                continue
            flat_whole_section_keys.add(
                (
                    _normalize_source_section_num(num_el.text),
                    _part_label_for_source_element(section),
                )
            )

    return _SourceBodyLabelIndex(
        parenthesized_payload_labels_by_section={
            label: frozenset(values)
            for label, values in parenthesized_payload_labels.items()
        },
        direct_subsection_labels_by_section={
            label: tuple(values)
            for label, values in direct_subsection_labels.items()
        },
        flat_whole_section_keys=frozenset(flat_whole_section_keys),
    )


def _source_body_label_index_for_tree(
    muutos_tree: "etree._Element",
) -> _SourceBodyLabelIndex | None:
    cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
    if cache is None:
        return None
    tree_identity = id(muutos_tree)
    index = cache.source_body_label_indexes.get(tree_identity)
    if index is None:
        index = _build_source_body_label_index(muutos_tree)
        cache.source_body_label_indexes[tree_identity] = index
    return index


def _single_body_section_subsection_labels(
    muutos_tree: "etree._Element",
    section_label: str,
) -> tuple[str | None, ...] | None:
    index = _source_body_label_index_for_tree(muutos_tree)
    if index is not None:
        matches = (index.direct_subsection_labels_by_section[_norm_num_token(section_label)] if _norm_num_token(section_label) in index.direct_subsection_labels_by_section else ())
        return matches[0] if len(matches) == 1 else None

    sections = [
        sec
        for sec in muutos_tree.findall(".//{*}section")
        if _section_num_label(sec) == _norm_num_token(section_label)
    ]
    if len(sections) != 1:
        return None
    return tuple(
        _direct_subsection_num_label(child)
        for child in sections[0]
        if _direct_child_localname(child) == "subsection"
    )


def _single_payload_already_owned_fallback_insert_observation(
    existing_ops: list[AmendmentOp],
    fallback_op: AmendmentOp,
    *,
    amendment_id: str,
    muutos_tree: "etree._Element",
) -> Finding | None:
    """Reject fallback subsection inserts that would reuse one unnumbered body payload.

    In mixed-section formulas the coarse fallback can see a later ``uusi 6
    momentti`` and bind it to the previous body section. If that body section
    has exactly one unnumbered subsection payload, and the PEG path already
    emitted a subsection insert for the same section, accepting the fallback
    would smuggle the same payload into a second target.
    """
    fallback_target = _frontend_target_view(fallback_op.target_selector)
    if (
        fallback_op.op_type != OpType.INSERT
        or not fallback_target.target_section
        or fallback_target.target_paragraph is None
        or fallback_target.target_item is not None
        or fallback_target.target_special is not None
        or not has_recognizer(fallback_op.provenance, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC)
    ):
        return None

    labels = _single_body_section_subsection_labels(muutos_tree, fallback_target.target_section)
    if labels != (None,):
        return None

    owned_paragraphs = sorted(
        {
            target.target_paragraph
            for op in existing_ops
            for target in (_frontend_target_view(op.target_selector),)
            if op.op_type == OpType.INSERT
            and target.target_section == fallback_target.target_section
            and target.target_paragraph is not None
            and target.target_paragraph != fallback_target.target_paragraph
            and target.target_item is None
            and target.target_special is None
        }
    )
    if not owned_paragraphs:
        return None

    return Finding(
        kind="ELAB.REJECTED_OPERATION",
        role="observation",
        stage="frontend_compile",
        detail={
            "message": "Fallback subsection insert was rejected because the source body has one unnumbered subsection payload already owned by a parsed insert for this section.",
            "reason_code": "ELAB.FALLBACK_INSERT_SINGLE_PAYLOAD_ALREADY_OWNED",
            "description": fallback_op.description(),
            "target_section": fallback_target.target_section,
            "target_paragraph": fallback_target.target_paragraph,
            "owned_paragraphs": owned_paragraphs,
        },
        source_statute=amendment_id,
        blocking=False,
    )


def _fallback_identity_label(kind: str, label: str) -> str:
    """Normalize one selector label without resolving an unspecified scope."""
    if kind == "part":
        return _normalize_source_part_num(label)
    if kind == "section":
        return _normalize_source_section_num(label)
    return _norm_num_token(label)


def _fallback_address_identity(
    address: LegalAddress | None,
) -> tuple[tuple[tuple[str, str], ...], FacetKind | None]:
    if address is None:
        return (), None
    return (
        tuple(
            (kind, _fallback_identity_label(kind, label))
            for kind, label in address.path
        ),
        address.special,
    )


def _additive_fallback_target_identity(
    op: AmendmentOp,
) -> _AdditiveFallbackTargetIdentity:
    """Build a comparable identity while preserving unresolved scope status.

    A part is intrinsically root-scoped, so the Finland legacy codec's
    ``UNSPECIFIED`` versus redundant self-scope encoding is not semantic. Other
    targets keep their exact scope status; this comparison therefore cannot
    turn an unscoped fallback section into a scoped target.
    """
    selector = op.target_selector
    if selector.major_kind() == "part":
        part_segment = next(
            segment for segment in selector.relative_path if segment.kind == "part"
        )
        target_path = (
            ("part", _fallback_identity_label("part", part_segment.label)),
        )
        scope_status = "intrinsic_part_root"
    else:
        target_path = tuple(
            (segment.kind, _fallback_identity_label(segment.kind, segment.label))
            for segment in (*selector.scope.path, *selector.relative_path)
        )
        scope_status = selector.scope.scope_status.value

    destination = None
    if op.lo is not None:
        destination = op.lo.destination or op.lo.anchor
    destination_path, destination_special = _fallback_address_identity(destination)
    return _AdditiveFallbackTargetIdentity(
        action=op.op_type,
        target_path=target_path,
        target_scope_status=scope_status,
        target_special=selector.special,
        destination_path=destination_path,
        destination_special=destination_special,
    )


def _additive_fallback_claim_identity(
    op: AmendmentOp,
) -> _AdditiveFallbackClaimIdentity:
    """Identify the claimed leaf while deliberately excluding enclosing scope."""
    selector = op.target_selector
    destination = None
    if op.lo is not None:
        destination = op.lo.destination or op.lo.anchor
    destination_path, destination_special = _fallback_address_identity(destination)
    return _AdditiveFallbackClaimIdentity(
        action=op.op_type,
        relative_target_path=tuple(
            (segment.kind, _fallback_identity_label(segment.kind, segment.label))
            for segment in selector.relative_path
        ),
        target_special=selector.special,
        destination_path=destination_path,
        destination_special=destination_special,
    )


def _additive_fallback_scope_is_weaker(
    candidate: AmendmentOp,
    owner: AmendmentOp,
) -> bool:
    candidate_selector = candidate.target_selector
    owner_selector = owner.target_selector
    if (
        candidate_selector.scope.scope_status is ScopeStatus.UNSPECIFIED
        and owner_selector.scope.scope_status is not ScopeStatus.UNSPECIFIED
    ):
        return True
    candidate_witness = projection_scope_confidence(
        scope_confidence=candidate.scope_confidence,
        scope_provenance_tags=candidate.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(candidate.target_selector).target_chapter,
    )
    owner_witness = projection_scope_confidence(
        scope_confidence=owner.scope_confidence,
        scope_provenance_tags=owner.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(owner.target_selector).target_chapter,
    )
    return (
        candidate_witness is not None
        and owner_witness is not None
        and candidate_witness.confidence is ScopeResolutionConfidence.INFERRED
        and owner_witness.confidence
        in {
            ScopeResolutionConfidence.EXPLICIT,
            ScopeResolutionConfidence.REWRITTEN,
        }
    )


def _additive_fallback_rejection_finding(
    candidate: AmendmentOp,
    *,
    amendment_id: str,
    reason_code: str,
    message: str,
    johto: str,
    retained_op: AmendmentOp | None = None,
    detail: Mapping[str, object] | None = None,
) -> Finding:
    identity = _additive_fallback_target_identity(candidate)
    return Finding(
        kind="ELAB.REJECTED_OPERATION",
        role="observation",
        stage="frontend_compile",
        detail={
            **dict(detail or {}),
            "message": message,
            "reason_code": reason_code,
            "candidate_op_id": candidate.op_id,
            "retained_op_id": retained_op.op_id if retained_op is not None else "",
            "description": candidate.description(),
            "canonical_target_path": identity.target_path,
            "canonical_scope_status": identity.target_scope_status,
            "source_clause": _WHITESPACE_RE.sub(" ", johto or "").strip()[:400],
        },
        source_statute=amendment_id,
        blocking=False,
    )


def _admit_additive_fallback_candidates(
    existing_ops: list[AmendmentOp],
    candidates: list[AmendmentOp],
    *,
    amendment_id: str,
    johto: str,
    muutos_tree: "etree._Element",
) -> _AdditiveFallbackAdmission:
    """Partition every additive fallback proposal before it gains authority."""
    owners: dict[_AdditiveFallbackTargetIdentity, list[AmendmentOp]] = {}
    for existing in existing_ops:
        owners.setdefault(
            _additive_fallback_target_identity(existing),
            [],
        ).append(existing)
    owners_by_claim: dict[
        _AdditiveFallbackClaimIdentity,
        list[AmendmentOp],
    ] = {}
    for existing in existing_ops:
        owners_by_claim.setdefault(
            _additive_fallback_claim_identity(existing),
            [],
        ).append(existing)
    accepted: list[AmendmentOp] = []
    rejected: list[RejectedItem[AmendmentOp]] = []
    findings: list[Finding] = []

    def reject(
        candidate: AmendmentOp,
        *,
        reason_code: str,
        message: str,
        retained_op: AmendmentOp | None = None,
        detail: Mapping[str, object] | None = None,
    ) -> None:
        rejected.append(
            RejectedItem(
                item=candidate,
                reason=message,
                reason_code=reason_code,
                blocking=False,
            )
        )
        findings.append(
            _additive_fallback_rejection_finding(
                candidate,
                amendment_id=amendment_id,
                reason_code=reason_code,
                message=message,
                johto=johto,
                retained_op=retained_op,
                detail=detail,
            )
        )

    for candidate in candidates:
        identity = _additive_fallback_target_identity(candidate)
        retained_owners = tuple(owners[identity] if identity in owners else ())
        if retained_owners:
            reject(
                candidate,
                reason_code=FI_ADDITIVE_FALLBACK_CANONICAL_TARGET_OWNED_REASON,
                message=(
                    "Additive fallback candidate was rejected because an "
                    "existing typed operation already owns the same canonical "
                    "action and target."
                ),
                retained_op=(
                    retained_owners[0] if len(retained_owners) == 1 else None
                ),
                detail={
                    "owner_op_ids": tuple(owner.op_id for owner in retained_owners),
                },
            )
            continue

        stronger_scope_owners = tuple(
            owner
            for owner in (owners_by_claim[_additive_fallback_claim_identity(candidate)] if _additive_fallback_claim_identity(candidate) in owners_by_claim else ())
            if _additive_fallback_scope_is_weaker(candidate, owner)
        )
        if stronger_scope_owners:
            reject(
                candidate,
                reason_code=(
                    "ELAB.ADDITIVE_FALLBACK_WEAKER_SCOPE_ALREADY_OWNED"
                ),
                message=(
                    "Weaker-scope additive fallback candidate was rejected "
                    "because a typed operation already owns the same leaf "
                    "under stronger scope evidence."
                ),
                retained_op=(
                    stronger_scope_owners[0]
                    if len(stronger_scope_owners) == 1
                    else None
                ),
                detail={
                    "owner_op_ids": tuple(
                        owner.op_id for owner in stronger_scope_owners
                    ),
                    "owner_scope_statuses": tuple(
                        owner.target_selector.scope.scope_status.value
                        for owner in stronger_scope_owners
                    ),
                },
            )
            continue

        guarded_rejection = _ambiguous_unscoped_additive_fallback_insert_observation(
            existing_ops,
            candidate,
            amendment_id=amendment_id,
        ) or _single_payload_already_owned_fallback_insert_observation(
            existing_ops,
            candidate,
            amendment_id=amendment_id,
            muutos_tree=muutos_tree,
        )
        if guarded_rejection is not None:
            guarded_detail = dict(guarded_rejection.detail)
            reason_code = str(guarded_detail.pop("reason_code"))
            message = str(guarded_detail.pop("message"))
            reject(
                candidate,
                reason_code=reason_code,
                message=message,
                detail=guarded_detail,
            )
            continue
        if candidate.op_type != OpType.INSERT:
            reject(
                candidate,
                reason_code="ELAB.ADDITIVE_FALLBACK_NON_INSERT_REJECTED",
                message="Additive fallback admission accepts only INSERT candidates.",
            )
            continue
        if _frontend_target_view(candidate.target_selector).target_special is not None:
            reject(
                candidate,
                reason_code="ELAB.ADDITIVE_FALLBACK_SPECIAL_TARGET_REJECTED",
                message=(
                    "Additive fallback admission rejects facet targets because "
                    "the fallback does not prove facet ownership."
                ),
            )
            continue
        accepted.append(candidate)
        owners.setdefault(identity, []).append(candidate)
        owners_by_claim.setdefault(
            _additive_fallback_claim_identity(candidate),
            [],
        ).append(candidate)

    partition = FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
    )
    assert_filter_result_conservation(candidates, partition)
    if len(findings) != len(rejected):
        raise RuntimeError(
            "FI_ADDITIVE_FALLBACK_REJECTION_RECEIPT_DRIFT: every rejected "
            "candidate must emit exactly one finding"
        )
    return _AdditiveFallbackAdmission(
        partition=partition,
        findings=tuple(findings),
    )


def _reject_overbroad_section_repeals_for_deep_targets(
    ops: list[AmendmentOp],
    *,
    johto: str,
    amendment_id: str,
) -> tuple[list[AmendmentOp], list[Finding]]:
    """Reject whole-section repeals when the clause explicitly targets a deeper unit.

    PEG/sec1-fallback and coarse fallback can both under-specify dotted
    ``kohta``/``alakohta`` repeal depth as a whole-section ``REPEAL <section>``.
    That violates the mutation-boundary contract by widening a child repeal
    into a parent deletion. Keep the unsupported overbroad repeal visible
    instead of mutating the parent.
    """
    deep_repeal_sections = {
        _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
        for op in ops
        if op.op_type == OpType.REPEAL
        and _frontend_target_view(op.target_selector).target_section
        and _frontend_target_view(op.target_selector).target_item is not None
    }
    if not deep_repeal_sections:
        return ops, []

    kept: list[AmendmentOp] = []
    findings: list[Finding] = []
    for op in ops:
        if (
            op.op_type == OpType.REPEAL
            and _frontend_target_view(op.target_selector).target_unit_kind == "section"
            and _frontend_target_view(op.target_selector).target_paragraph is None
            and _frontend_target_view(op.target_selector).target_item is None
            and _frontend_target_view(op.target_selector).target_special is None
            and _norm_num_token(_frontend_target_view(op.target_selector).target_section or "") in deep_repeal_sections
        ):
            findings.append(
                Finding(
                    kind="ELAB.REJECTED_OPERATION",
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        "message": "Whole-section repeal was rejected because the clause explicitly targets deeper kohta/alakohta scope.",
                        "reason_code": "ELAB.OVERBROAD_SECTION_REPEAL_FOR_DEEP_TARGET",
                        "description": op.description(),
                        "target_section": _frontend_target_view(op.target_selector).target_section or "",
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
            continue
        kept.append(op)
    return kept, findings


def _parser_produced_structural_targets(ops: list[LegalOperation]) -> bool:
    """True when grammar lowering yielded executable structural target ops."""
    structural_actions = {
        StructuralAction.REPEAL,
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.RENUMBER,
    }
    return any(op.action in structural_actions and bool(op.target.path) for op in ops)


def _parenthesized_payload_labels_for_section(
    muutos_tree: "etree._Element",
    *,
    section_label: str,
) -> set[str]:
    index = _source_body_label_index_for_tree(muutos_tree)
    if index is not None:
        return set(
            index.parenthesized_payload_labels_by_section[_norm_num_token(section_label)] if _norm_num_token(section_label) in index.parenthesized_payload_labels_by_section else ()
        )

    labels: set[str] = set()
    target = _norm_num_token(section_label)
    for section in muutos_tree.findall(".//{*}section"):
        if _section_num_label(section) != target:
            continue
        for paragraph in section.findall(".//{*}p"):
            text = etree.tostring(paragraph, method="text", encoding="unicode").strip()
            # lawvm-regex: prefilter leading (N) label lexer over the amendment's own body <p> text payload; pure label-token shape, mints no legal state
            match = _PARENTHESIZED_LEADING_LABEL_RE.match(text)
            if match is not None:
                labels.add(_norm_num_token(match.group(1)))
    return labels


def _live_direct_subsection_labels(master: "ReplayState | None", op: AmendmentOp) -> set[str]:
    if master is None or _frontend_target_view(op.target_selector).target_unit_kind != "section" or not _frontend_target_view(op.target_selector).target_section:
        return set()
    section = master.find_section(
        _norm_num_token(_frontend_target_view(op.target_selector).target_section),
        _frontend_target_view(op.target_selector).target_chapter,
        _frontend_target_view(op.target_selector).target_part,
    )
    if section is None:
        return set()
    return {
        _norm_num_token(str(child.label or ""))
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label
    }


def _postposed_kohta_labels_for_section(johto: str, *, section_label: str) -> set[str]:
    normalized = _normalize_fi_parse_text(johto)
    lower = normalized.lower()
    needle = f"{_norm_num_token(section_label)} §:n"
    start = lower.find(needle.lower())
    if start < 0:
        return set()
    tail = normalized[start + len(needle) : start + len(needle) + 240]
    tail = re.split(r"\b(?:lisätään|kumotaan|siirretään)\b|[.;]", tail, maxsplit=1, flags=re.IGNORECASE)[0]
    labels: set[str] = set()
    # lawvm-regex: owning_parser postposed-kohta label recognizer over a bounded slice of the FI-owned normalized johto surface; not a cross-plane raw_text read
    for match in _POSTPOSED_KOHTA_LABELS_RE.finditer(tail):
        labels.update(_parse_section_list_labels(match.group(1)))
    return {_norm_num_token(label) for label in labels if _norm_num_token(label).isdigit()}


def _retarget_op_to_subsection(
    op: AmendmentOp,
    *,
    subsection_label: str,
    provenance_tag: str,
    op_id: str | None = None,
) -> AmendmentOp:
    lo = _lo_with_path_update(op.lo, subsection=subsection_label, item=None) if op.lo is not None else None
    return dc_replace(
        op,
        op_id=op_id if op_id is not None else op.op_id,
        **replace_target(
            op,
            target_paragraph=int(subsection_label),
            target_item=None,
            target_special=None,
        ),
        lo=lo,
        extraction_provenance_tags=tuple(
            dict.fromkeys((*op.extraction_provenance_tags, provenance_tag))
        ),
        witness_rule_id=provenance_tag,
    )


def _normalize_historical_top_level_kohta_subsection_ops(
    ops: list[AmendmentOp],
    *,
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState | None",
    amendment_id: str,
) -> tuple[list[AmendmentOp], list[Finding]]:
    """Map old top-level ``kohta`` wording onto sibling subsection targets.

    Some historical Finnish definition sections model parenthesized ``(1)``,
    ``(2)``, ... entries as direct ``subsection`` siblings in the source XML
    while the johtolause calls them ``kohdat``.  The modern parser otherwise
    treats ``N §:n kohdan 24`` as a broad section replace and ``uudet (29) ja
    (30) kohdat`` as item inserts under subsection 1.  Rewrite only when the
    source payload and live section both prove the top-level subsection lane.
    """
    if master is None or not ops:
        return ops, []

    findings: list[Finding] = []
    rewrite_sections: dict[str, set[str]] = {}
    broad_replaces: dict[str, AmendmentOp] = {}

    for op in ops:
        if (
            _frontend_target_view(op.target_selector).target_unit_kind == "section"
            and op.op_type == OpType.REPLACE
            and _frontend_target_view(op.target_selector).target_section
            and _frontend_target_view(op.target_selector).target_paragraph is None
            and _frontend_target_view(op.target_selector).target_item is None
            and _frontend_target_view(op.target_selector).target_special is None
        ):
            section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
            replace_labels = _postposed_kohta_labels_for_section(johto, section_label=section_label)
            payload_labels = _parenthesized_payload_labels_for_section(
                muutos_tree,
                section_label=section_label,
            )
            live_labels = _live_direct_subsection_labels(master, op)
            owned_replace_labels = replace_labels & payload_labels & live_labels
            if owned_replace_labels:
                rewrite_sections[section_label] = owned_replace_labels
                broad_replaces[section_label] = op
                continue

    if not rewrite_sections:
        return ops, []

    emitted_labels_by_section: dict[str, set[str]] = {section: set() for section in rewrite_sections}
    output: list[AmendmentOp] = []
    for op in ops:
        section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
        if op is broad_replaces.get(section_label):
            for label in sorted(rewrite_sections[section_label], key=lambda value: int(value)):
                op_id = op.op_id if len(rewrite_sections[section_label]) == 1 else f"{op.op_id}__histkohta_{label}"
                output.append(
                    _retarget_op_to_subsection(
                        op,
                        subsection_label=label,
                        provenance_tag=FI_HISTORICAL_TOP_LEVEL_KOHTA_SUBSECTION_RULE_ID,
                        op_id=op_id,
                    )
                )
                emitted_labels_by_section.setdefault(section_label, set()).add(label)
            continue
        payload_labels = (
            _parenthesized_payload_labels_for_section(muutos_tree, section_label=section_label)
            if section_label in rewrite_sections
            else set()
        )
        if (
            section_label in rewrite_sections
            and _frontend_target_view(op.target_selector).target_unit_kind == "section"
            and op.op_type in {OpType.INSERT, OpType.REPLACE}
            and _frontend_target_view(op.target_selector).target_paragraph == 1
            and _frontend_target_view(op.target_selector).target_item
            and _frontend_target_view(op.target_selector).target_special is None
        ):
            item_label = _norm_num_token(_frontend_target_view(op.target_selector).target_item)
            if item_label.isdigit() and item_label in payload_labels:
                retargeted = _retarget_op_to_subsection(
                    op,
                    subsection_label=item_label,
                    provenance_tag=FI_HISTORICAL_TOP_LEVEL_KOHTA_SUBSECTION_RULE_ID,
                )
                output.append(retargeted)
                emitted_labels_by_section.setdefault(section_label, set()).add(item_label)
                continue
        output.append(op)

    for section_label, labels in rewrite_sections.items():
        broad = broad_replaces[section_label]
        emitted = sorted((emitted_labels_by_section[section_label] if section_label in emitted_labels_by_section else ()), key=lambda value: int(value))
        findings.append(
            Finding(
                kind="ELAB.HISTORICAL_TOP_LEVEL_ITEM_AS_SUBSECTION",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": (
                        "Historical top-level kohta wording was mapped to direct subsection targets "
                        "because source payload and live section expose parenthesized subsection siblings."
                    ),
                    "rule_id": FI_HISTORICAL_TOP_LEVEL_KOHTA_SUBSECTION_RULE_ID,
                    "target_section": section_label,
                    "retargeted_labels": emitted,
                    "broad_replace_description": broad.description(),
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )

    return output, findings


@dataclass(frozen=True, slots=True)
class _TargetVersionBindingEvidence:
    cited_statute_id: str
    language: TargetVersionLanguage
    construction: TargetVersionConstruction
    target_labels: tuple[str, ...]
    target_subsection_labels: tuple[str, ...]
    cited_statute_chain: tuple[str, ...]
    rule_id: str
    source_span: tuple[int, int]


@dataclass(frozen=True, slots=True)
class _TargetVersionBindingProduct:
    """Validated target-version evidence shared by one compile phase.

    The parser-owned selector bindings are immutable source-stage evidence.
    Keeping their validated/coalesced form separate from the mutable
    ``AmendmentOp`` list lets the first and final selector passes reuse the
    same proof without changing which findings or strict rejections they
    emit.  This carrier has no replay authority.
    """

    source_snippet: str
    source_language: TargetVersionLanguage
    evidence_by_label: tuple[
        tuple[str, tuple[_TargetVersionBindingEvidence, ...]],
        ...,
    ]
    rejected_target_labels: frozenset[str]
    findings: tuple[Finding, ...]
    reject_all: bool = False

    def evidence_for(
        self,
        target_label: str,
    ) -> tuple[_TargetVersionBindingEvidence, ...]:
        normalized = _norm_num_token(target_label)
        for label, evidence in self.evidence_by_label:
            if label == normalized:
                return evidence
        return ()

    def evidence_for_operation(
        self,
        target_label: str,
        subsection_label: str | None,
    ) -> tuple[_TargetVersionBindingEvidence, ...]:
        """Select evidence for one exact operation target.

        Subsection-specific evidence applies only to that momentti (or its
        descendants). A section-wide binding remains the incumbent fallback
        when no more specific binding exists. This is the sidecar's target
        granularity, not a second scope resolver.
        """

        evidence = self.evidence_for(target_label)
        if subsection_label is None:
            return tuple(
                item
                for item in evidence
                if not item.target_subsection_labels
            )
        normalized_subsection = _norm_num_token(subsection_label)
        specific = tuple(
            item
            for item in evidence
            if normalized_subsection in item.target_subsection_labels
        )
        if specific:
            return specific
        return tuple(
            item
            for item in evidence
            if not item.target_subsection_labels
        )

    def recovery_binding_set(self) -> TargetVersionRecoveryBindingSet:
        """Project unique generic section evidence for body recovery.

        Recovery can only rebind an exact section candidate.  Descendant/item
        construction families and competing evidence stay out of this carrier;
        they remain governed by the ordinary selector pass and its residuals.
        """

        bindings: list[TargetVersionRecoveryBinding] = []
        for target_label, evidence in self.evidence_by_label:
            if len(evidence) != 1:
                continue
            selected = evidence[0]
            if selected.construction is not TargetVersionConstruction.GENERIC:
                continue
            if selected.target_subsection_labels:
                continue
            bindings.append(
                TargetVersionRecoveryBinding(
                    target_label=target_label,
                    cited_statute_id=selected.cited_statute_id,
                    rule_id=selected.rule_id,
                    source_span=selected.source_span,
                )
            )
        return TargetVersionRecoveryBindingSet(
            bindings=tuple(bindings),
            rejected_target_labels=self.rejected_target_labels,
        )


def _target_version_evidence_for_selector(
    product: _TargetVersionBindingProduct | None,
    selector: TargetSelector,
) -> tuple[_TargetVersionBindingEvidence, ...]:
    """Read the selector product for one operation target exactly once."""

    if product is None:
        return ()
    target_view = _frontend_target_view(selector)
    if target_view.target_unit_kind != "section" or not target_view.target_section:
        return ()
    return product.evidence_for_operation(
        _norm_num_token(target_view.target_section),
        (
            str(target_view.target_paragraph)
            if target_view.target_paragraph is not None
            else None
        ),
    )


def _build_target_version_binding_product(
    *,
    parse_result: ClauseParseResult | None,
    amendment_id: str,
    source_language_witness: SourceExpressionLanguageWitness | None,
) -> _TargetVersionBindingProduct:
    """Validate and coalesce parser-owned cited-version bindings once."""

    if parse_result is None or not parse_result.target_version_bindings:
        return _TargetVersionBindingProduct(
            source_snippet="",
            source_language=(
                source_language_witness.language
                if source_language_witness is not None
                else TargetVersionLanguage.UNSPECIFIED
            ),
            evidence_by_label=(),
            rejected_target_labels=frozenset(),
            findings=(),
        )

    source_snippet = (
        parse_result.clause_ast.source_text[:400]
        if type(parse_result) is ClauseParseResult
        else ""
    )
    source_language = (
        source_language_witness.language
        if source_language_witness is not None
        else TargetVersionLanguage.UNSPECIFIED
    )
    findings: list[Finding] = []
    reject_all = False
    rejected_target_labels: set[str] = set()
    label_to_binding_evidence: dict[
        str,
        list[_TargetVersionBindingEvidence],
    ] = {}

    for binding in parse_result.target_version_bindings:
        if type(binding) is not SurfaceTargetVersionBinding:
            reject_all = True
            continue
        if (
            type(binding.target_labels) is not tuple
            or not binding.target_labels
            or any(
                type(label) is not str or not _norm_num_token(label)
                for label in binding.target_labels
            )
        ):
            reject_all = True
            continue
        cited_id = _canonical_target_version_statute_id(
            binding.cited_statute_id,
            amendment_id=amendment_id,
        )
        if (
            type(cited_id) is not str
            or not cited_id.strip()
            or cited_id != cited_id.strip()
        ):
            rejected_target_labels.update(
                _norm_num_token(label)
                for label in binding.target_labels
                if _norm_num_token(label)
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector lacked its cited statute "
                            "identity and affected operations were withheld."
                        ),
                        "reason_code": "ELAB.TARGET_VERSION_SELECTOR_SOURCE_MISSING",
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        if type(binding.language) is not TargetVersionLanguage:
            rejected_target_labels.update(
                _norm_num_token(label)
                for label in binding.target_labels
                if _norm_num_token(label)
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector carried an invalid "
                            "language identity and affected operations were "
                            "withheld."
                        ),
                        "reason_code": "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_INVALID",
                        "candidate_statute_id": cited_id,
                        "source_snippet": source_snippet,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        if type(binding.construction) is not TargetVersionConstruction:
            reject_all = True
            continue
        witness = binding.witness
        if (
            type(witness) is not SurfaceWitness
            or type(witness.rule_id) is not str
            or not witness.rule_id.strip()
            or witness.rule_id != witness.rule_id.strip()
            or witness.source_span is None
            or type(witness.source_span) is not tuple
            or len(witness.source_span) != 2
            or any(type(index) is not int for index in witness.source_span)
            or witness.source_span[0] < 0
            or witness.source_span[1] <= witness.source_span[0]
        ):
            rejected_target_labels.update(
                _norm_num_token(label)
                for label in binding.target_labels
                if _norm_num_token(label)
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector lacked its canonical "
                            "source witness and was not promoted to ordering "
                            "authority."
                        ),
                        "reason_code": "ELAB.TARGET_VERSION_SELECTOR_WITNESS_MISSING",
                        "candidate_statute_id": cited_id,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        source_span = witness.source_span
        if witness.rule_id != FI_TARGET_VERSION_BINDING_RULE_ID:
            rejected_target_labels.update(
                _norm_num_token(label)
                for label in binding.target_labels
                if _norm_num_token(label)
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector carried a noncanonical "
                            "binding rule and was not promoted to ordering "
                            "authority."
                        ),
                        "reason_code": "ELAB.TARGET_VERSION_SELECTOR_WITNESS_RULE_INVALID",
                        "candidate_statute_id": cited_id,
                        "candidate_rule_id": witness.rule_id,
                        "source_snippet": source_snippet,
                        "source_span": source_span,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        normalized_target_labels = tuple(
            _norm_num_token(label) for label in binding.target_labels
        )
        normalized_subsection_labels = tuple(
            dict.fromkeys(
                label
                for raw_label in binding.target_subsection_labels
                if (label := _norm_num_token(raw_label))
            )
        )
        raw_chain = (
            binding.cited_statute_chain
            if binding.cited_statute_chain
            else (binding.cited_statute_id,)
        )
        cited_statute_chain = tuple(
            _canonical_target_version_statute_id(
                chain_id,
                amendment_id=amendment_id,
            )
            for chain_id in raw_chain
        )
        if (
            not cited_statute_chain
            or any(not chain_id for chain_id in cited_statute_chain)
            or cited_statute_chain[-1] != cited_id
        ):
            rejected_target_labels.update(
                label for label in normalized_target_labels if label
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector carried an inconsistent "
                            "citation chain and its targets were withheld."
                        ),
                        "reason_code": (
                            "ELAB.TARGET_VERSION_SELECTOR_CHAIN_INVALID"
                        ),
                        "candidate_statute_ids": list(raw_chain),
                        "selected_statute_id": cited_id,
                        "source_snippet": source_snippet,
                        "source_span": source_span,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        evidence = _TargetVersionBindingEvidence(
            cited_statute_id=cited_id,
            language=binding.language,
            construction=binding.construction,
            target_labels=normalized_target_labels,
            target_subsection_labels=normalized_subsection_labels,
            cited_statute_chain=cited_statute_chain,
            rule_id=witness.rule_id,
            source_span=source_span,
        )
        for label in normalized_target_labels:
            if label:
                label_to_binding_evidence.setdefault(label, []).append(evidence)

    evidence_by_label = tuple(
        (
            label,
            _coalesce_target_version_binding_evidence(
                tuple(dict.fromkeys(evidence))
            ),
        )
        for label, evidence in sorted(label_to_binding_evidence.items())
    )
    seen_chain_observations: set[
        tuple[
            tuple[str, ...],
            tuple[str, ...],
            tuple[str, ...],
            tuple[int, int],
        ]
    ] = set()
    for _label, evidence in evidence_by_label:
        for item in evidence:
            if len(item.cited_statute_chain) <= 1:
                continue
            observation_key = (
                item.cited_statute_chain,
                item.target_labels,
                item.target_subsection_labels,
                item.source_span,
            )
            if observation_key in seen_chain_observations:
                continue
            seen_chain_observations.add(observation_key)
            findings.append(
                Finding(
                    kind="ELAB.TARGET_VERSION_SELECTOR_CHAIN_LATEST",
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "One source-ordered cited-act chain selected its "
                            "last citation as the target version."
                        ),
                        "rule_id": (
                            FI_TARGET_VERSION_CHAIN_LATEST_RULE_ID
                        ),
                        "candidate_statute_ids": list(
                            item.cited_statute_chain
                        ),
                        "selected_statute_id": item.cited_statute_id,
                        "target_labels": list(item.target_labels),
                        "target_subsection_labels": list(
                            item.target_subsection_labels
                        ),
                        "source_span": list(item.source_span),
                        "replay_authorized": False,
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
    return _TargetVersionBindingProduct(
        source_snippet=source_snippet,
        source_language=source_language,
        evidence_by_label=evidence_by_label,
        rejected_target_labels=frozenset(rejected_target_labels),
        findings=tuple(findings),
        reject_all=reject_all,
    )


def build_target_version_recovery_binding_set(
    *,
    parse_result: ClauseParseResult | None,
    amendment_id: str,
    source_language_witness: SourceExpressionLanguageWitness | None,
) -> TargetVersionRecoveryBindingSet:
    """Build the typed selector carrier consumed by uncovered recovery.

    This is deliberately a projection of the already validated selector
    product, not a second parser or a raw-text fallback.  The recovery lane
    receives only one canonical generic section binding per label.
    """

    return _build_target_version_binding_product(
        parse_result=parse_result,
        amendment_id=amendment_id,
        source_language_witness=source_language_witness,
    ).recovery_binding_set()


def _canonical_target_version_statute_id(
    cited_statute_id: str,
    *,
    amendment_id: str,
) -> str:
    """Expand an old two-digit cited year from the citing act's year.

    The scanner has already inverted Finland's ``number/year`` notation, so an
    old citation such as ``1193/91`` arrives as ``91/1193``.  The citing act
    supplies the missing century: choose the latest matching year that is not
    later than that act.  If either identity lacks this exact shape, preserve
    it unresolved rather than guessing.
    """

    cited_match = re.fullmatch(r"(\d{2})/(\d{1,5})", cited_statute_id)
    amendment_match = re.fullmatch(r"(\d{4})/\d{1,5}(?:-\d{3})?", amendment_id)
    if cited_match is None or amendment_match is None:
        return cited_statute_id
    short_year, number = cited_match.groups()
    amendment_year = int(amendment_match.group(1))
    cited_year = amendment_year // 100 * 100 + int(short_year)
    if cited_year > amendment_year:
        cited_year -= 100
    if cited_year < 1734:
        return cited_statute_id
    return f"{cited_year}/{int(number)}"


def _coalesce_target_version_binding_evidence(
    evidence: Sequence[_TargetVersionBindingEvidence],
) -> tuple[_TargetVersionBindingEvidence, ...]:
    """Collapse repeated witnesses for the same semantic source candidate."""

    grouped: dict[
        tuple[
            str,
            tuple[str, ...],
            TargetVersionLanguage,
            TargetVersionConstruction,
            str,
        ],
        list[_TargetVersionBindingEvidence],
    ] = {}
    for item in evidence:
        grouped.setdefault(
            (
                item.cited_statute_id,
                item.cited_statute_chain,
                item.language,
                item.construction,
                item.rule_id,
            ),
            [],
        ).append(item)
    return tuple(
        _TargetVersionBindingEvidence(
            cited_statute_id=cited_id,
            language=language,
            construction=construction,
            target_labels=tuple(
                dict.fromkeys(
                    label
                    for item in items
                    for label in item.target_labels
                )
            ),
            target_subsection_labels=tuple(
                dict.fromkeys(
                    label
                    for item in items
                    for label in item.target_subsection_labels
                )
            ),
            cited_statute_chain=chain,
            rule_id=rule_id,
            source_span=min(item.source_span for item in items),
        )
        for (
            cited_id,
            chain,
            language,
            construction,
            rule_id,
        ), items in sorted(
            grouped.items(),
            key=lambda item: (
                item[0][0],
                item[0][1],
                item[0][2].value,
                item[0][3].value,
                item[0][4],
            ),
        )
    )


def _is_exact_body_section_address(
    address: LegalAddress,
    *,
    section_label: str,
) -> bool:
    """Recognize the canonical FI body-section path admitted by this rule."""

    if (
        address.special is not None
        or address.ordinals
        or address.root is not None
        or not address.path
        or address.path[-1] != ("section", section_label)
        or any(not label for _kind, label in address.path)
    ):
        return False
    prefix_kinds = tuple(kind for kind, _label in address.path[:-1])
    return prefix_kinds in (
        (),
        ("part",),
        ("chapter",),
        ("part", "chapter"),
    )


def _is_exact_body_descendant_address(
    address: LegalAddress,
    *,
    section_label: str,
) -> bool:
    """Recognize one explicit, body-owned descendant under a section.

    This is deliberately narrower than a generic path check.  It admits only
    the same canonical body prefixes as :func:`_is_exact_body_section_address`
    and a legal descendant chain (subsection → item → subitem).  Facets,
    ordinals, roots, duplicate section segments, and container-only addresses
    remain unresolved and therefore retain the existing blocking behaviour.
    """

    if (
        address.special is not None
        or address.ordinals
        or address.root is not None
        or not address.path
        or address.path[-1][0] not in {"subsection", "item", "subitem"}
        or any(not label for _kind, label in address.path)
    ):
        return False
    section_indices = [
        index
        for index, (kind, label) in enumerate(address.path)
        if kind == "section" and label == section_label
    ]
    if len(section_indices) != 1:
        return False
    section_index = section_indices[0]
    prefix_kinds = tuple(kind for kind, _label in address.path[:section_index])
    if prefix_kinds not in (
        (),
        ("part",),
        ("chapter",),
        ("part", "chapter"),
    ):
        return False
    suffix_kinds = tuple(kind for kind, _label in address.path[section_index + 1 :])
    if not suffix_kinds:
        return False
    if suffix_kinds[0] != "subsection":
        return False
    if len(suffix_kinds) == 1:
        return True
    return suffix_kinds[1:] in (("item",), ("item", "subitem"))


def _is_exact_body_heading_address(
    address: LegalAddress,
    *,
    section_label: str,
) -> bool:
    """Recognize a heading facet on one canonical body section."""

    if (
        address.special is not FacetKind.HEADING
        or address.ordinals
        or address.root is not None
        or not address.path
        or address.path[-1] != ("section", section_label)
        or any(not label for _kind, label in address.path)
    ):
        return False
    prefix_kinds = tuple(kind for kind, _label in address.path[:-1])
    return prefix_kinds in (
        (),
        ("part",),
        ("chapter",),
        ("part", "chapter"),
    )


def _target_version_dependency_for_binding(
    operation: LegalOperation,
    *,
    target_norm: str,
    binding: _TargetVersionBindingEvidence,
    language_admission_proof: TargetVersionLanguageAdmissionProof | None = None,
) -> TargetVersionDependency:
    """Build the canonical dependency used by the selector binder.

    Keeping this small typed constructor shared by the incumbent binder and
    its stable-pass proof prevents the optimisation from re-implementing a
    subtly different dependency path or rule-id choice.
    """

    rule_id = (
        language_admission_proof.rule_id
        if language_admission_proof is not None
        else (
            FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID
            if binding.construction is TargetVersionConstruction.ITEM_SCOPED
            else binding.rule_id
        )
    )
    if language_admission_proof is not None:
        dependency_path = operation.target.path
    else:
        dependency_path: tuple[tuple[str, str], ...] = (
            ("section", target_norm),
        )
        scoped_path: list[tuple[str, str]] = []
        for kind, label in operation.target.path:
            scoped_path.append((kind, label))
            if kind == "section":
                break
        if scoped_path and scoped_path[-1][0] == "section":
            dependency_path = tuple(scoped_path)
    return TargetVersionDependency(
        source_statute_id=binding.cited_statute_id,
        target=LegalAddress(path=dependency_path),
        rule_id=rule_id,
        source_span=binding.source_span,
    )


def _target_version_binding_pass_is_stable(
    ops: Sequence[AmendmentOp],
    binding_product: _TargetVersionBindingProduct,
) -> bool:
    """Prove that the incumbent selector pass would be an observational no-op.

    This is deliberately a proof, not a speculative fast path.  Any product
    finding/rejection, rejected target, ambiguous evidence, missing carrier,
    stale dependency, or stale provenance falls back to the incumbent binder
    so its receipts and strict-mode behaviour remain authoritative.
    """

    if binding_product.findings or binding_product.reject_all:
        return False
    # This is the incumbent binder's own immediate no-op branch.  Preserve it
    # as an O(1) proof instead of walking every op when the product is empty.
    if not binding_product.evidence_by_label:
        return True
    rejected_target_labels = binding_product.rejected_target_labels
    for op in ops:
        target_view = _frontend_target_view(op.target_selector)
        if (
            target_view.target_unit_kind != "section"
            or not target_view.target_section
        ):
            continue
        target_norm = _norm_num_token(target_view.target_section)
        if target_norm in rejected_target_labels:
            return False
        binding_evidence = binding_product.evidence_for_operation(
            target_norm,
            (
                str(target_view.target_paragraph)
                if target_view.target_paragraph is not None
                else None
            ),
        )
        if not binding_evidence:
            continue
        if len(binding_evidence) != 1 or op.lo is None:
            return False
        binding = binding_evidence[0]
        if op.target_version_statute_id != binding.cited_statute_id:
            return False
        dependency = _target_version_dependency_for_binding(
            op.lo,
            target_norm=target_norm,
            binding=binding,
        )
        if (
            op.lo.target_version_dependency != dependency
            or op.provenance != op._derive_provenance_from_markers()
        ):
            return False
    return True


def _is_target_version_recovery_deferred_candidate(
    op: AmendmentOp,
    binding_evidence: Sequence[_TargetVersionBindingEvidence],
) -> bool:
    """Recognize the typed supplement family owned by body recovery.

    A no-LO operation is normally a strict selector error. The mixed-explicit
    supplement is the one named producer whose section body is independently
    recovered later; defer only when its parser-owned selector is unique and
    generic. This keeps the ordinary no-carrier rejection contract intact.
    """

    return (
        op.lo is None
        and op.op_type in {OpType.REPLACE, OpType.INSERT}
        and _frontend_target_view(op.target_selector).target_unit_kind == "section"
        and has_recognizer(
            op.provenance,
            RecognizerId.MIXED_EXPLICIT_TARGET_SUPPLEMENT,
        )
        and len(binding_evidence) == 1
        and binding_evidence[0].construction is TargetVersionConstruction.GENERIC
    )


def _attach_target_version_selectors(
    ops: list[AmendmentOp],
    *,
    parse_result: ClauseParseResult | None,
    amendment_id: str,
    source_language_witness: SourceExpressionLanguageWitness | None,
    binding_product: _TargetVersionBindingProduct | None = None,
) -> tuple[list[AmendmentOp], list[Finding]]:
    """Attach explicit cited-version selectors from the parsed johtolause to ops.

    Finland clauses like ``23 § laissa 195/2015 sekä 24 c, 30 b ja 34 a § laissa
    575/2018`` carry per-target cited-version ownership. Preserve that ownership
    on the emitted section ops before supplements/fallbacks can blur it.
    """
    binding_product = binding_product or _build_target_version_binding_product(
        parse_result=parse_result,
        amendment_id=amendment_id,
        source_language_witness=source_language_witness,
    )
    if (
        not binding_product.evidence_by_label
        and not binding_product.findings
        and not binding_product.reject_all
    ):
        return ops, []
    source_snippet = binding_product.source_snippet
    findings: list[Finding] = list(binding_product.findings)
    source_language = binding_product.source_language
    reject_all = binding_product.reject_all
    rejected_target_labels = set(binding_product.rejected_target_labels)

    if reject_all:
        return [], [
        *findings,
            *(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "An invalid cited-version selector carrier made "
                            "target ownership unresolvable; this operation was "
                            "withheld before lowering."
                        ),
                        "reason_code": (
                            "ELAB.TARGET_VERSION_SELECTOR_CARRIER_INVALID"
                        ),
                        "description": op.description(),
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
                for op in ops
            ),
        ]

    exact_whole_section_replace_count: dict[str, int] = {}
    for candidate in ops:
        candidate_target = _norm_num_token(
            _frontend_target_view(candidate.target_selector).target_section or ""
        )
        if (
            candidate_target
            and candidate.op_type == OpType.REPLACE
            and candidate.lo is not None
            and candidate.lo.action is StructuralAction.REPLACE
            and _is_exact_body_section_address(
                candidate.lo.target,
                section_label=candidate_target,
            )
            and not _frontend_target_view(candidate.target_selector).target_paragraph
            and not _frontend_target_view(candidate.target_selector).target_item
            and not _frontend_target_view(candidate.target_selector).target_subitem
            and not _frontend_target_view(candidate.target_selector).target_special
        ):
            exact_whole_section_replace_count[candidate_target] = (
                exact_whole_section_replace_count.get(
                    candidate_target,
                    0,
                )
                + 1
            )

    patched: list[AmendmentOp] = []
    for op in ops:
        target_view = _frontend_target_view(op.target_selector)
        if target_view.target_unit_kind != "section" or not target_view.target_section:
            patched.append(op)
            continue
        target_norm = _norm_num_token(target_view.target_section)
        if target_norm in rejected_target_labels:
            continue
        binding_evidence = list(
            binding_product.evidence_for_operation(
                target_norm,
                (
                    str(target_view.target_paragraph)
                    if target_view.target_paragraph is not None
                    else None
                ),
            )
        )
        if not binding_evidence:
            patched.append(op)
            continue
        selected_evidence = binding_evidence
        language_admission_proof: TargetVersionLanguageAdmissionProof | None = (
            None
        )
        language_failure_code = ""
        language_failure_message = ""
        explicitly_language_bound = tuple(
            item
            for item in binding_evidence
            if item.language is not TargetVersionLanguage.UNSPECIFIED
        )
        # Language may disambiguate only the exact family proved by 2020/904:
        # a whole-section op with competing singleton selectors for that same
        # section. Broad label sets or descendant/facet ops retain the existing
        # ambiguity because this section-only sidecar cannot prove their scope.
        exact_whole_section_language_subject = (
            op.op_type == OpType.REPLACE
            and op.lo is not None
            and op.lo.action is StructuralAction.REPLACE
            and _is_exact_body_section_address(
                op.lo.target,
                section_label=target_norm,
            )
            and not _frontend_target_view(op.target_selector).target_paragraph
            and not _frontend_target_view(op.target_selector).target_item
            and not _frontend_target_view(op.target_selector).target_subitem
            and not _frontend_target_view(op.target_selector).target_special
            and all(
                item.target_labels == (target_norm,)
                for item in binding_evidence
            )
            and exact_whole_section_replace_count.get(target_norm, 0) == 1
        )
        if (
            len(binding_evidence) > 1
            and explicitly_language_bound
            and exact_whole_section_language_subject
        ):
            has_unspecified = len(explicitly_language_bound) != len(
                binding_evidence
            )
            language_matches = tuple(
                item
                for item in explicitly_language_bound
                if item.language is source_language
            )
            if source_language is TargetVersionLanguage.UNSPECIFIED:
                selected_evidence = []
                language_failure_code = (
                    "ELAB.TARGET_VERSION_SELECTOR_SOURCE_LANGUAGE_UNRESOLVED"
                )
                language_failure_message = (
                    "Language-qualified cited-version selectors could not be "
                    "resolved because the source expression language was not "
                    "uniquely owned."
                )
            elif has_unspecified:
                selected_evidence = []
                language_failure_code = (
                    "ELAB.AMBIGUOUS_TARGET_VERSION_SELECTOR"
                )
                language_failure_message = (
                    "Language-qualified and unqualified cited-version "
                    "selectors both matched the same section target."
                )
            elif len(language_matches) == 1:
                selected_evidence = list(language_matches)
                if source_language_witness is None:
                    raise AssertionError(
                        "resolved source language requires its typed witness"
                    )
                language_admission_proof = TargetVersionLanguageAdmissionProof(
                    source_language_witness=source_language_witness,
                    candidates=tuple(
                        TargetVersionLanguageCandidate(
                            cited_statute_id=item.cited_statute_id,
                            language=item.language,
                            rule_id=item.rule_id,
                            source_span=item.source_span,
                        )
                        for item in binding_evidence
                    ),
                    selected_statute_id=language_matches[0].cited_statute_id,
                    subject=op.lo.target,
                )
            elif not language_matches:
                selected_evidence = []
                language_failure_code = (
                    "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_MISMATCH"
                )
                language_failure_message = (
                    "No cited-version selector matched the source expression "
                    "language."
                )
            else:
                selected_evidence = []
                language_failure_code = (
                    "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_MATCH_NONUNIQUE"
                )
                language_failure_message = (
                    "More than one cited-version selector matched the source "
                    "expression language."
                )
        descendant_provenance_only = (
            len(selected_evidence) > 1
            and not language_failure_code
            and source_language is not TargetVersionLanguage.UNSPECIFIED
            and op.lo is not None
            and _is_exact_body_descendant_address(
                op.lo.target,
                section_label=target_norm,
            )
            and all(
                target_norm in item.target_labels
                and item.language is not TargetVersionLanguage.UNSPECIFIED
                for item in selected_evidence
            )
            and len(
                {
                    (item.cited_statute_id, item.language)
                    for item in selected_evidence
                    if item.language is source_language
                }
            )
            == 1
        )
        if descendant_provenance_only:
            selected_language = next(
                item
                for item in selected_evidence
                if item.language is source_language
            )
            findings.append(
                Finding(
                    kind="ELAB.TARGET_VERSION_SELECTOR_DESCENDANT_PROVENANCE_ONLY",
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "Mixed-language cited-version evidence was retained "
                            "as provenance for an exact source-owned descendant; "
                            "the parser operation remains present without a "
                            "guessed target-version dependency."
                        ),
                        "rule_id": FI_DESCENDANT_TARGET_VERSION_PROVENANCE_ONLY_RULE_ID,
                        "description": op.description(),
                        "target_section": target_norm,
                        "subject_path": op.lo.target.path,
                        "source_language": source_language.value,
                        "selected_source_language_statute_id": (
                            selected_language.cited_statute_id
                        ),
                        "candidate_statute_ids": sorted(
                            item.cited_statute_id
                            for item in selected_evidence
                        ),
                        "candidate_languages": sorted(
                            item.language.value
                            for item in selected_evidence
                        ),
                        "source_snippet": source_snippet,
                        "source_spans": [
                            list(item.source_span)
                            for item in selected_evidence
                        ],
                        "replay_authorized": False,
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
            patched.append(op)
            continue
        explicit_languages = tuple(
            item.language
            for item in selected_evidence
            if item.language is not TargetVersionLanguage.UNSPECIFIED
        )
        heading_provenance_only = (
            len(selected_evidence) > 1
            and not language_failure_code
            and source_language is not TargetVersionLanguage.UNSPECIFIED
            and op.lo is not None
            and _is_exact_body_heading_address(
                op.lo.target,
                section_label=target_norm,
            )
            and all(target_norm in item.target_labels for item in selected_evidence)
            and len(explicit_languages) == 1
            and explicit_languages[0] is not source_language
            and any(
                item.language is TargetVersionLanguage.UNSPECIFIED
                for item in selected_evidence
            )
        )
        if heading_provenance_only:
            findings.append(
                Finding(
                    kind="ELAB.TARGET_VERSION_SELECTOR_HEADING_PROVENANCE_ONLY",
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "Mixed-language cited-version evidence was retained "
                            "as provenance for an exact source-owned heading; "
                            "the heading operation remains present without a "
                            "guessed target-version dependency."
                        ),
                        "rule_id": FI_HEADING_TARGET_VERSION_PROVENANCE_ONLY_RULE_ID,
                        "description": op.description(),
                        "target_section": target_norm,
                        "subject_path": op.lo.target.path,
                        "source_language": source_language.value,
                        "candidate_statute_ids": sorted(
                            item.cited_statute_id for item in selected_evidence
                        ),
                        "candidate_languages": sorted(
                            item.language.value for item in selected_evidence
                        ),
                        "source_snippet": source_snippet,
                        "source_spans": [
                            list(item.source_span) for item in selected_evidence
                        ],
                        "replay_authorized": False,
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
            patched.append(op)
            continue
        if len(selected_evidence) != 1:
            provenance_only_ambiguity = (
                len(selected_evidence) > 1
                and not language_failure_code
                and all(
                    item.language
                    is TargetVersionLanguage.UNSPECIFIED
                    for item in selected_evidence
                )
            )
            findings.append(
                Finding(
                    kind=(
                        "ELAB.REJECTED_OPERATION"
                        if provenance_only_ambiguity
                        else "ELAB.STRICT_REJECTED_OPERATION"
                    ),
                    role=(
                        "observation"
                        if provenance_only_ambiguity
                        else "obligation"
                    ),
                    stage="frontend_compile",
                    detail={
                        "message": (
                            language_failure_message
                            or (
                                "Multiple historical cited-version provenance "
                                "sources matched the same structural target; "
                                "provenance ownership remains unresolved but "
                                "does not withhold the source-owned operation."
                            )
                        ),
                        "reason_code": (
                            language_failure_code
                            or "ELAB.AMBIGUOUS_TARGET_VERSION_SELECTOR"
                        ),
                        "description": op.description(),
                        "target_section": _frontend_target_view(op.target_selector).target_section,
                        "candidate_statute_ids": sorted(
                            {
                                item.cited_statute_id
                                for item in binding_evidence
                            }
                        ),
                        "candidate_languages": sorted(
                            {
                                item.language.value
                                for item in binding_evidence
                            }
                        ),
                        "source_language": (
                            source_language.value
                            if source_language
                            is not TargetVersionLanguage.UNSPECIFIED
                            else ""
                        ),
                        "source_snippet": source_snippet,
                        "source_spans": [
                            list(item.source_span)
                            for item in binding_evidence
                        ],
                    },
                    source_statute=amendment_id,
                    blocking=not provenance_only_ambiguity,
                )
            )
            if provenance_only_ambiguity:
                patched.append(op)
            continue
        binding = selected_evidence[0]
        cited_id = binding.cited_statute_id
        source_span = binding.source_span
        if op.lo is None:
            if _is_target_version_recovery_deferred_candidate(
                op,
                binding_evidence,
            ):
                findings.append(
                    Finding(
                        kind="ELAB.TARGET_VERSION_SELECTOR_RECOVERY_DEFERRED",
                        role="observation",
                        stage="frontend_compile",
                        detail={
                            "message": (
                                "A unique generic cited-version selector matched "
                                "a typed mixed-explicit section candidate without "
                                "a canonical LegalOperation; the candidate was "
                                "deferred to uncovered-body recovery."
                            ),
                            "rule_id": FI_TARGET_VERSION_RECOVERY_DEFER_RULE_ID,
                            "description": op.description(),
                            "target_section": _frontend_target_view(op.target_selector).target_section,
                            "candidate_statute_id": cited_id,
                            "source_span": source_span,
                            "replay_authorized": False,
                        },
                        source_statute=amendment_id,
                        blocking=False,
                    )
                )
                continue
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "A cited-version selector matched an operation "
                            "without a canonical LegalOperation carrier; the "
                            "operation was withheld."
                        ),
                        "reason_code": (
                            "ELAB.TARGET_VERSION_SELECTOR_LEGAL_OP_MISSING"
                        ),
                        "description": op.description(),
                        "target_section": _frontend_target_view(op.target_selector).target_section,
                        "candidate_statute_id": cited_id,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            continue
        dependency = _target_version_dependency_for_binding(
            op.lo,
            target_norm=target_norm,
            binding=binding,
            language_admission_proof=language_admission_proof,
        )
        if language_admission_proof is not None:
            findings.append(
                Finding(
                    kind="ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED",
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "The exact source expression language selected one "
                            "of the fully accounted cited-version candidates "
                            "for an exact whole-section replacement."
                        ),
                        **language_admission_proof.to_detail(),
                        "source_snippet": source_snippet,
                    },
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
        bound_lo = _with_target_version_dependency_if_changed(
            op.lo,
            dependency,
        )
        patched.append(
            _with_target_version_binding_if_derived_state_unchanged(
                op,
                cited_id=cited_id,
                bound_lo=bound_lo,
            )
        )
    return patched, findings


def _with_target_version_dependency_if_changed(
    operation: LegalOperation,
    dependency: TargetVersionDependency | None,
) -> LegalOperation:
    """Reuse an already-equivalent frozen LO while preserving the op copy."""

    if operation.target_version_dependency == dependency:
        return operation
    return dc_replace(operation, target_version_dependency=dependency)


def _with_target_version_binding_if_derived_state_unchanged(
    operation: AmendmentOp,
    *,
    cited_id: str,
    bound_lo: LegalOperation,
) -> AmendmentOp:
    """Bind target-version fields without rebuilding a stable FI shell.

    The binder changes only ``target_version_statute_id`` and the typed
    target-version dependency carried by ``bound_lo``.  ``AmendmentOp`` still
    derives its selector, move facet, scope side channels, and durable
    provenance in the constructor, so every one of those inputs is guarded
    explicitly.  Stale provenance carriers deliberately take the constructor
    path so its repair remains authoritative.
    """

    original_lo = operation.lo
    if (
        original_lo is None
        or original_lo.target != bound_lo.target
        or original_lo.move_destination != bound_lo.move_destination
        or original_lo.scope_confidence != bound_lo.scope_confidence
        or tuple(original_lo.provenance_tags) != tuple(bound_lo.provenance_tags)
        or operation.provenance != operation._derive_provenance_from_markers()
    ):
        return dc_replace(
            operation,
            target_version_statute_id=cited_id,
            lo=bound_lo,
        )
    cloned = copy.copy(operation)
    cloned.target_version_statute_id = cited_id
    cloned.lo = bound_lo
    return cloned


def _with_retimed_lo_if_derived_state_unchanged(
    operation: AmendmentOp,
    retimed_lo: LegalOperation,
    *,
    appended_provenance_tag: str | None = None,
) -> AmendmentOp:
    """Carry a retimed LO without rebuilding an unchanged mutable shell.

    Retime changes are limited to the typed source/dependency carriers.  The
    ``AmendmentOp`` constructor derives its selector, move facet, and LO-backed
    scope side channels from ``target``, ``move_destination``,
    ``scope_confidence``, and the LO provenance tags.  Guard those exact
    derived inputs before using a shallow shell copy; any unexpected shape
    falls back to the constructor so it remains the authority.
    """

    original_lo = operation.lo
    if original_lo is None:
        return dc_replace(operation, lo=retimed_lo)
    expected_tags = (
        tuple(original_lo.provenance_tags)
        if appended_provenance_tag is None
        else tuple(original_lo.provenance_tags) + (appended_provenance_tag,)
    )
    if (
        original_lo.target != retimed_lo.target
        or original_lo.move_destination != retimed_lo.move_destination
        or original_lo.scope_confidence != retimed_lo.scope_confidence
        or tuple(retimed_lo.provenance_tags) != expected_tags
    ):
        return dc_replace(operation, lo=retimed_lo)
    cloned = copy.copy(operation)
    cloned.lo = retimed_lo
    return cloned


def _preserve_explicit_heading_replace(op: AmendmentOp) -> None:
    op.preserve_explicit_heading_facet = True
    if op.lo is not None and op.lo.action is not StructuralAction.REPLACE:
        op.lo = dc_replace(op.lo, action=StructuralAction.REPLACE)


def _restore_heading_facet_for_mixed_scope_section_replaces(
    ops: list[AmendmentOp],
    *,
    parse_result: ClauseParseResult | None,
    amendment_id: str,
) -> tuple[list[AmendmentOp], list[Finding]]:
    """Restore heading-scoped replaces when the clause explicitly narrows scope."""
    if parse_result is None:
        return ops, []

    verb_to_op_type = {
        "M": "REPLACE",
        "L": "INSERT",
        "K": "REPEAL",
        "N": "RENUMBER",
    }
    # Use (op_type, part, section) 3-tuples WITHOUT chapter. Parsed ops never
    # carry chapter context here, but compiled ops may have chapter from
    # carry-forward scope — the two would never match if chapter were included.
    heading_keys: set[tuple[str, str, str]] = set()
    descendant_keys: set[tuple[str, str, str]] = set()
    whole_section_keys: set[tuple[str, str, str]] = set()
    for parsed in parse_result.parsed_ops:
        section = str(parsed.number or "").strip()
        if not section or str(parsed.kind or "").strip() != "P":
            continue
        op_type = verb_to_op_type.get(str(parsed.verb or "").strip(), "")
        if not op_type:
            continue
        key = (
            op_type,
            str(parsed.part or "").strip(),
            section,
        )
        momentti = int(parsed.momentti or 0)
        item = str(parsed.item or "").strip()
        facet = parsed.facet
        if facet == FacetKind.HEADING:
            heading_keys.add(key)
        elif facet is not None or momentti > 0 or item:
            # An explicit non-heading facet (currently the section intro)
            # narrows the same section; it is not a whole-section operation.
            # Treating ``johd`` as an un-faceted section here made the
            # heading-vs-body candidate set empty for clauses such as
            # ``otsikko, johdantokappale ja 5 kohta`` and silently lost the
            # typed heading-facet preservation proof.
            descendant_keys.add(key)
        else:
            whole_section_keys.add(key)

    candidate_keys = heading_keys - whole_section_keys
    if not candidate_keys:
        return ops, []

    for op in ops:
        key = (
            str(op.op_type or "").strip(),
            str(_frontend_target_view(op.target_selector).target_part or "").strip(),
            str(_frontend_target_view(op.target_selector).target_section or "").strip(),
        )
        # Allow explicit heading ops (target_special == "otsikko") as well as
        # plain section replaces to receive the preserve flag when the typed
        # clause parse explicitly targets the section heading and no whole
        # section target for the same key was parsed. An explicit "otsikko" op
        # must stay on the heading facet even when malformed source XML carries
        # subsection children that are not authored targets.
        is_explicit_heading_op = _frontend_target_view(op.target_selector).target_special == "otsikko"
        if (
            key not in candidate_keys
            or _frontend_target_view(op.target_selector).target_unit_kind != "section"
            or op.op_type != OpType.REPLACE
            or _frontend_target_view(op.target_selector).target_paragraph is not None
            or bool(_frontend_target_view(op.target_selector).target_item)
            or (_frontend_target_view(op.target_selector).target_special is not None and not is_explicit_heading_op)
        ):
            continue
        _preserve_explicit_heading_replace(op)
    return ops, []


_CITED_SCOPE_CACHE_MAX = 4096
_CITED_EFFECTIVE_DATE_CACHE_MAX = 4096
FI_CITED_SCOPE_SOURCE_DIGEST_CACHE_RULE_ID = (
    "perf.fi.cited_scope.source_digest_wrapper_index.v1"
)
_CITED_SCOPE_COMPILATION_DEPTH: contextvars.ContextVar[int] = contextvars.ContextVar(
    "lawvm_cited_scope_compilation_depth",
    default=0,
)
_CITED_SCOPE_REFERENCE_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "lawvm_cited_scope_reference_only",
    default=False,
)
_CITED_SCOPE_QUERY_PRODUCTS: contextvars.ContextVar[
    list[CitedScopeQueryProduct] | None
] = contextvars.ContextVar(
    "lawvm_cited_scope_query_products",
    default=None,
)
_CITED_SCOPE_STATE_READ_ACCOUNTS: contextvars.ContextVar[
    list[CitedScopeStateReadAccount] | None
] = contextvars.ContextVar(
    "lawvm_cited_scope_state_read_accounts",
    default=None,
)
_CITED_SCOPE_QUERY_PRODUCT_CACHE: contextvars.ContextVar[
    "CitedScopeQueryProductCache | None"
] = contextvars.ContextVar(
    "lawvm_cited_scope_query_product_cache",
    default=None,
)


@contextmanager
def cited_scope_reference_only() -> Generator[None]:
    """Run cited-scope compilation on the incumbent reference lane only.

    This is an observation/shadow seam, not a production mode.  It suppresses
    the detached/direct/destination projections and all cited-scope cache reads
    and writes while retaining the typed parser and ordinary recursive
    compiler.  The default path is unchanged; callers must compare the result
    against a normal run before considering any candidate promotion.
    """

    token = _CITED_SCOPE_REFERENCE_ONLY.set(True)
    try:
        yield
    finally:
        _CITED_SCOPE_REFERENCE_ONLY.reset(token)


@contextmanager
def cited_scope_query_product_capture(
    products_out: list[CitedScopeQueryProduct],
) -> Generator[None]:
    """Capture root-free cited-scope query products from the real lane.

    This is an observation-only shadow seam.  It captures the exact detached
    artifact, live-topology projection, and subject receipt produced by the
    incumbent caller; it never changes admission, replay, or cache behavior.
    The caller owns the list and must keep it bounded for long corpus runs.
    """

    if type(products_out) is not list:
        raise TypeError("cited scope query product capture requires an exact list")
    token = _CITED_SCOPE_QUERY_PRODUCTS.set(products_out)
    try:
        yield
    finally:
        _CITED_SCOPE_QUERY_PRODUCTS.reset(token)


@contextmanager
def cited_scope_state_read_account_capture(
    accounts_out: list[CitedScopeStateReadAccount],
) -> Generator[None]:
    """Capture incumbent recursive cited-scope dependency observations.

    The account is a detached observation only.  It is intentionally separate
    from the query-product cache and cannot authorize a projection or replay
    transition.  Callers must compare the captured account with a complete
    incumbent dossier before considering any incremental admission.
    """

    if type(accounts_out) is not list:
        raise TypeError("cited scope state account capture requires an exact list")
    token = _CITED_SCOPE_STATE_READ_ACCOUNTS.set(accounts_out)
    try:
        yield
    finally:
        _CITED_SCOPE_STATE_READ_ACCOUNTS.reset(token)


@contextmanager
def cited_scope_query_product_cache_scope(
    cache: "CitedScopeQueryProductCache",
) -> Generator[None]:
    """Enable the explicit, root-free cited-scope product cache lane.

    The cache is deliberately opt-in.  A hit is admitted only by the
    phase-local validator in ``_admit_cited_scope_query_product``; the
    incumbent parser/compiler remains the fallback for every miss, stale
    topology, incomplete source account, or receipt mismatch.  The cache
    stores detached products only and therefore never retains an IR/XML root.
    """

    if type(cache) is not CitedScopeQueryProductCache:
        raise TypeError(
            "cited scope query product cache scope requires an exact cache"
        )
    token = _CITED_SCOPE_QUERY_PRODUCT_CACHE.set(cache)
    try:
        yield
    finally:
        _CITED_SCOPE_QUERY_PRODUCT_CACHE.reset(token)


def _cited_scope_source_account(
    *,
    source_bytes: bytes,
    parse_result: "ClauseParseResult",
    legal_ops: Sequence[LegalOperation],
) -> CitedScopeSourceAccount | None:
    """Build the detached parser/lowering account for the opt-in shadow lane.

    The account is intentionally constructed only while a caller has enabled
    query-product capture.  It hashes the already-owned typed products and
    report projections; it never reparses ``source_bytes`` and never retains a
    source root.  Unsupported projection shapes decline account retention so
    the incumbent query and replay paths remain byte-for-byte unchanged.
    """

    if type(parse_result) is not ClauseParseResult:
        return None
    if type(source_bytes) is not bytes:
        raise TypeError("cited scope source account requires source bytes")
    if type(legal_ops) is not tuple or any(
        type(operation) is not LegalOperation for operation in legal_ops
    ):
        raise TypeError("cited scope source account requires typed legal operations")

    # The closed core projection owns every core LegalOperation field.  A FI
    # scope-confidence rider is projected through the existing FI composite
    # adapter; neither route re-derives semantics from raw clause text.
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_legal_operation_projection,
    )

    operation_rows: list[Mapping[str, object]] = []
    for operation in legal_ops:
        if operation.scope_confidence is None:
            projection = closed_legal_operation_projection(operation)
        else:
            from lawvm.finland.execution_subject_adapter import (
                fi_composite_operation_projection,
            )

            projection = fi_composite_operation_projection(operation).projection
        operation_rows.append(projection)

    finding_rows: list[dict[str, object]] = []
    for finding in parse_result.findings:
        finding_rows.append(
            {
                "kind": finding.kind,
                "role": finding.role,
                "stage": finding.stage,
                "source_statute": finding.source_statute,
                "blocking": finding.blocking,
                "detail": finding.detail,
            }
        )

    residual_kinds: list[str] = []
    for index, residual in enumerate(parse_result.residuals):
        if type(residual) is not dict:
            raise TypeError(
                "cited scope source account residuals must be dictionaries "
                f"(index={index})"
            )
        kind = residual.get("kind")
        if type(kind) is not str or not kind:
            raise ValueError(
                "cited scope source account residual kind is missing "
                f"(index={index})"
            )
        residual_kinds.append(kind)

    lowering_rows: list[dict[str, object]] = []
    for diagnostic in parse_result.lowering_diagnostics:
        if type(diagnostic) is not ClauseAstLoweringDiagnostic:
            raise TypeError(
                "cited scope source account lowering diagnostics are not typed"
            )
        lowering_rows.append(
            {
                "kind": diagnostic.kind,
                "rule_id": diagnostic.rule_id,
                "phase": diagnostic.phase,
                "family": diagnostic.family,
                "reason_code": diagnostic.reason_code,
                "strict_disposition": diagnostic.strict_disposition,
                "quirks_disposition": diagnostic.quirks_disposition,
                "detail": diagnostic.detail,
            }
        )

    totality_coverage = parse_result.parse_totality_coverage
    totality_residuals = parse_result.parse_totality_residuals
    coverage_projection: dict[str, object] | None = None
    if totality_coverage is not None:
        coverage_projection = {
            "coverage": totality_coverage.to_detail(),
            "residuals": [row.to_detail() for row in totality_residuals],
        }
    phase_surface_projection = (
        parse_result.phase_surface.to_dict()
        if parse_result.phase_surface is not None
        else None
    )
    totality_status = (
        totality_coverage.coverage_status.value
        if totality_coverage is not None
        else "unavailable"
    )
    complete = (
        parse_result.parse_error is None
        and parse_result.parser_lane == "grammar_owned"
        and not parse_result.residuals
        and not parse_result.lowering_diagnostics
        and not totality_residuals
        and not any(finding.blocking for finding in parse_result.findings)
    )
    return CitedScopeSourceAccount.from_projections(
        source_bytes=source_bytes,
        parser_lane=parse_result.parser_lane,
        parse_error=parse_result.parse_error,
        operation_projections=operation_rows,
        finding_projections=finding_rows,
        residual_kinds=residual_kinds,
        lowering_projections=lowering_rows,
        coverage_projection=coverage_projection,
        phase_surface_projection=phase_surface_projection,
        totality_status=totality_status,
        complete=complete,
    )

_FP = ParamSpec("_FP")
_FR = TypeVar("_FR")
_CitedScopeMap = dict[str, tuple[str | None, str | None]]
_ProvisionTopology = tuple[
    bool,
    tuple[
        tuple[
            tuple[str, str],
            tuple[tuple[tuple[str, str], ...], ...],
        ],
        ...,
    ],
]


@dataclass(frozen=True, slots=True)
class _CitedSourceBodyChapterFact:
    """One detached, source-only unique chapter/part fact for a body section.

    The fact is deliberately smaller than ``AmendmentSourceModel``: it carries
    no XML element, parsed root, operation, or target authority.  A cited
    whole-section insert may consume it only through
    ``CitedVersionScopeArtifact.from_legal_operations``, which still records
    the source-body dependence and validates the exact live topology before a
    scope map is returned.
    """

    section: str
    chapter: str
    # The nearest source wrapper may also own a unique part.  Keep it as an
    # optional detached discriminator so scope queries for renumber
    # destinations can validate the complete source-body path without
    # retaining the XML root or source model.
    part: str | None = None


@dataclass(frozen=True, slots=True)
class _CitedSourceBodyChapterCacheKey:
    """Content identity for one detached cited-source body projection."""

    cited_id: str
    source_sha256: str


_cited_source_body_chapter_cache: OrderedDict[
    _CitedSourceBodyChapterCacheKey,
    tuple[_CitedSourceBodyChapterFact, ...],
] = OrderedDict()


@dataclass(frozen=True, slots=True)
class _CitedScopeTopologyCacheKey:
    parent_id: str
    cited_id: str
    topology: _ProvisionTopology
    parse_totality_policy_key: str
    required_sections: tuple[str, ...] | None = None


@dataclass(slots=True)
class _CitedScopeTopologyCache:
    entries: OrderedDict[_CitedScopeTopologyCacheKey, _CitedScopeMap]
    # The 1961/395 replay has 642 distinct state-sensitive topologies.  Keep
    # one complete replay's working set so repeated cited-version lookups do
    # not evict one another, while still bounding memory and clearing it at
    # the replay boundary.
    max_entries: int = 1024
    _topology_ir: IRNode | None = field(default=None, repr=False)
    _topology: _ProvisionTopology | None = field(default=None, repr=False)
    _topology_digest: CitedScopeTopologyDigest | None = field(
        default=None, repr=False
    )

    def topology_for(self, master: "ReplayState") -> _ProvisionTopology:
        """Return the topology for one immutable state, building it once.

        Cited-scope queries commonly ask several section questions against the
        same replay snapshot.  The topology is a pure function of that exact
        ``IRNode``; retain only the current snapshot reference so a later
        state transition replaces it rather than accumulating historical
        trees in the replay-local cache.
        """
        if self._topology_ir is not master.ir:
            self._topology_ir = master.ir
            self._topology = _master_provision_topology(master)
            self._topology_digest = None
        topology = self._topology
        if topology is None:
            raise RuntimeError("cited-scope topology cache failed to build")
        return topology

    def topology_digest_for(self, master: "ReplayState") -> CitedScopeTopologyDigest:
        """Return the exact cached digest for one immutable replay state.

        ``_master_provision_topology`` and the cited-scope artifact digest
        share the same canonical key/path entry representation.  Compute the
        evidence root once per state, while ``project_cited_scope_artifact``
        continues to resolve every subject through the live index itself.
        """

        topology = self.topology_for(master)
        if self._topology_digest is None:
            self._topology_digest = CitedScopeTopologyDigest.from_entries(
                topology[1], provision_index=master.provision_index
            )
        return self._topology_digest

    def get(self, key: _CitedScopeTopologyCacheKey) -> _CitedScopeMap | None:
        cached = self.entries.get(key)
        if cached is not None:
            self.entries.move_to_end(key)
        return cached

    def put(self, key: _CitedScopeTopologyCacheKey, value: _CitedScopeMap) -> None:
        self.entries[key] = value
        self.entries.move_to_end(key)
        while len(self.entries) > self.max_entries:
            self.entries.popitem(last=False)


_CITED_SCOPE_TOPOLOGY_SCOPE: contextvars.ContextVar[
    _CitedScopeTopologyCache | None
] = contextvars.ContextVar(
    "lawvm_cited_scope_topology_cache",
    default=None,
)


@dataclass(frozen=True, slots=True)
class _FlatBodyScopeInferenceCacheKey:
    """Identity-local key for one immutable bracketing-scope query."""

    amendment_tree_identity: int
    master_tree_identity: int
    op_type: str
    target_unit_kind: str
    target_part: str | None
    target_chapter: str | None
    target_section: str | None
    target_paragraph: int | None
    target_item: str | None
    target_special: str | None


@dataclass(frozen=True, slots=True)
class _DuplicateHeadingScopeCacheKey:
    """Identity-local key for one duplicate-heading scope query."""

    source_model_identity: int
    master_tree_identity: int
    op_type: str
    target_unit_kind: str
    target_section: str
    target_part: str | None


@dataclass(frozen=True, slots=True)
class _PartScopeCompletionCacheKey:
    """Identity-local key for one typed source-body scope completion query."""

    amendment_tree_identity: int
    source_model_identity: int | None
    master_tree_identity: int | None
    op_type: str
    target_unit_kind: str
    target_section: str | None
    target_chapter: str | None
    target_part: str | None


@dataclass(slots=True)
class _FlatBodyScopeInferenceCache:
    """Bounded memo for repeated reads during one normalization call.

    The key carries both parsed-tree identities and every operation field that
    the inference predicate reads.  The cache is installed only around one
    ``normalize_and_compile_ops`` call and is discarded on return, so it never
    retains an XML source root or crosses a replay-state transition.
    """

    entries: OrderedDict[
        _FlatBodyScopeInferenceCacheKey,
        tuple[str | None, str] | None,
    ]
    duplicate_heading_scope_entries: OrderedDict[
        _DuplicateHeadingScopeCacheKey,
        tuple[str | None, str] | None,
    ] = field(default_factory=OrderedDict)
    body_scope_entries: OrderedDict[
        tuple[int, str, str | None],
        tuple[str | None, str | None] | None,
    ] = field(default_factory=OrderedDict)
    # Root-free typed results for repeated source-body part/chapter completion
    # queries.  The enclosing normalization call owns the cache lifetime; no
    # lxml root, source model, or replay state is retained in the value.
    part_scope_completion_entries: OrderedDict[
        _PartScopeCompletionCacheKey,
        _PartScopeCompletion | None,
    ] = field(default_factory=OrderedDict)
    # Call-local, root-free source-body facts used by the historical
    # top-level-``kohta`` predicates.  The integer key is valid only while the
    # enclosing normalization call keeps the source tree alive.
    source_body_label_indexes: dict[int, _SourceBodyLabelIndex] = field(default_factory=dict)
    # Compact, call-local projection of the live section topology used by the
    # bracketing witness below.  It stores only normalized labels and
    # (part, chapter) scopes; the IR root itself never crosses this cache
    # boundary and therefore cannot be retained after normalization returns.
    bracketing_master_tree_identity: int | None = field(default=None, repr=False)
    bracketing_sections_by_part_number: dict[
        str | None,
        dict[int, tuple[tuple[tuple[int, int], tuple[str | None, str]], ...]],
    ] | None = field(default=None, repr=False)
    bracketing_query_count: int = field(default=0, repr=False)
    max_entries: int = 512

    def lookup(
        self,
        key: _FlatBodyScopeInferenceCacheKey,
    ) -> tuple[bool, tuple[str | None, str] | None]:
        if key not in self.entries:
            return False, None
        self.entries.move_to_end(key)
        return True, self.entries[key]

    def put(
        self,
        key: _FlatBodyScopeInferenceCacheKey,
        value: tuple[str | None, str] | None,
    ) -> None:
        self.entries[key] = value
        self.entries.move_to_end(key)
        while len(self.entries) > self.max_entries:
            self.entries.popitem(last=False)

    def lookup_duplicate_heading_scope(
        self,
        key: _DuplicateHeadingScopeCacheKey,
    ) -> tuple[bool, tuple[str | None, str] | None]:
        if key not in self.duplicate_heading_scope_entries:
            return False, None
        self.duplicate_heading_scope_entries.move_to_end(key)
        return True, self.duplicate_heading_scope_entries[key]

    def put_duplicate_heading_scope(
        self,
        key: _DuplicateHeadingScopeCacheKey,
        value: tuple[str | None, str] | None,
    ) -> None:
        self.duplicate_heading_scope_entries[key] = value
        self.duplicate_heading_scope_entries.move_to_end(key)
        while len(self.duplicate_heading_scope_entries) > self.max_entries:
            self.duplicate_heading_scope_entries.popitem(last=False)

    def lookup_part_scope_completion(
        self,
        key: _PartScopeCompletionCacheKey,
    ) -> tuple[bool, _PartScopeCompletion | None]:
        if key not in self.part_scope_completion_entries:
            return False, None
        self.part_scope_completion_entries.move_to_end(key)
        return True, self.part_scope_completion_entries[key]

    def put_part_scope_completion(
        self,
        key: _PartScopeCompletionCacheKey,
        value: _PartScopeCompletion | None,
    ) -> None:
        self.part_scope_completion_entries[key] = value
        self.part_scope_completion_entries.move_to_end(key)
        while len(self.part_scope_completion_entries) > self.max_entries:
            self.part_scope_completion_entries.popitem(last=False)


_FLAT_BODY_SCOPE_INFERENCE_SCOPE: contextvars.ContextVar[
    _FlatBodyScopeInferenceCache | None
] = contextvars.ContextVar(
    "lawvm_flat_body_scope_inference_cache",
    default=None,
)


def with_flat_body_scope_inference_cache(
    function: Callable[_FP, _FR],
) -> Callable[_FP, _FR]:
    """Give one normalization call a bounded, source-root-free memo."""

    @wraps(function)
    def wrapped(*args: _FP.args, **kwargs: _FP.kwargs) -> _FR:
        token = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.set(
            _FlatBodyScopeInferenceCache(entries=OrderedDict())
        )
        try:
            return function(*args, **kwargs)
        finally:
            _FLAT_BODY_SCOPE_INFERENCE_SCOPE.reset(token)

    return wrapped


def _memoize_flat_body_scope_inference(
    function: Callable[..., tuple[str | None, str] | None],
) -> Callable[..., tuple[str | None, str] | None]:
    """Memoize the pure bracketing predicate when its call-local cache exists."""

    @wraps(function)
    def _wrapped(
        *args: object,
        **kwargs: object,
    ) -> tuple[str | None, str] | None:
        cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
        if cache is None:
            return function(*args, **kwargs)
        op = cast("AmendmentOp", kwargs["op"])
        target = _frontend_target_view(op.target_selector)
        master = cast("ReplayState", kwargs["master"])
        key = _FlatBodyScopeInferenceCacheKey(
            amendment_tree_identity=id(kwargs["muutos_tree"]),
            master_tree_identity=id(master.ir),
            op_type=str(op.op_type),
            target_unit_kind=str(target.target_unit_kind),
            target_part=target.target_part,
            target_chapter=target.target_chapter,
            target_section=target.target_section,
            target_paragraph=target.target_paragraph,
            target_item=target.target_item,
            target_special=target.target_special,
        )
        found, cached = cache.lookup(key)
        if found:
            return cached
        result = function(*args, **kwargs)
        cache.put(key, result)
        return result

    return _wrapped


def _master_provision_topology(master: "ReplayState") -> _ProvisionTopology:
    """Return the exact label/path topology used by scope inference.

    Cited-scope compilation reads the master only through provision labels,
    paths, duplicate section labels, and the presence of a chapter.  Keeping
    this topology (rather than an IR root) makes the replay-local cache bounded
    without retaining source trees, while still distinguishing every state
    that can affect those decisions.
    """

    index = master.provision_index
    entries = tuple(
        sorted(
            (
                key,
                tuple(sorted(tuple(path) for path in paths)),
            )
            for key, paths in index.items()
        )
    )
    has_chapter = False
    stack = [master.ir]
    while stack:
        node = stack.pop()
        if node.kind is IRNodeKind.CHAPTER:
            has_chapter = True
            break
        stack.extend(reversed(node.children))
    return has_chapter, entries


@contextmanager
def cited_scope_topology_cache_scope() -> Generator[None]:
    """Enable the bounded replay-local cited-scope topology cache."""

    existing = _CITED_SCOPE_TOPOLOGY_SCOPE.get()
    if existing is not None:
        yield
        return
    token = _CITED_SCOPE_TOPOLOGY_SCOPE.set(
        _CitedScopeTopologyCache(entries=OrderedDict())
    )
    try:
        yield
    finally:
        _CITED_SCOPE_TOPOLOGY_SCOPE.reset(token)


def with_cited_scope_topology_cache(
    function: Callable[_FP, _FR],
) -> Callable[_FP, _FR]:
    """Decorate a replay boundary with the bounded cited-scope cache."""

    @wraps(function)
    def wrapped(*args: _FP.args, **kwargs: _FP.kwargs) -> _FR:
        with cited_scope_topology_cache_scope():
            return function(*args, **kwargs)

    return wrapped


@dataclass(frozen=True, slots=True)
class _CitedScopeCacheKey:
    parent_id: str
    cited_id: str
    master_identity: int
    parse_totality_policy_key: str
    required_sections: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class CitedScopeQueryProductCacheKey:
    """Exact detached identity for one cited-scope query product.

    The key contains source content, parser policy, the exact requested
    subjects, and the complete topology dependency digest.  It intentionally
    contains no live tree or positional identity.  ``None`` means the
    product was built for the complete projection subject set; it is not a
    wildcard for a narrower query.
    """

    parent_id: str
    cited_id: str
    source_sha256: str
    topology_digest: str
    parse_totality_policy_key: str
    required_sections: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if type(self.parent_id) is not str or not self.parent_id:
            raise ValueError("cited scope query cache key requires parent_id")
        if type(self.cited_id) is not str or not self.cited_id:
            raise ValueError("cited scope query cache key requires cited_id")
        if (
            type(self.source_sha256) is not str
            or not self.source_sha256.startswith("sha256:")
            or len(self.source_sha256.removeprefix("sha256:")) != 64
        ):
            raise ValueError("cited scope query cache key source digest is malformed")
        if type(self.topology_digest) is not str or len(self.topology_digest) != 64:
            raise ValueError("cited scope query cache key topology digest is malformed")
        try:
            int(self.topology_digest, 16)
            int(self.source_sha256.removeprefix("sha256:"), 16)
        except ValueError as exc:
            raise ValueError("cited scope query cache key digest is malformed") from exc
        if (
            type(self.parse_totality_policy_key) is not str
            or not self.parse_totality_policy_key
        ):
            raise ValueError(
                "cited scope query cache key parse policy must be non-empty"
            )
        if self.required_sections is not None:
            if type(self.required_sections) is not tuple or not self.required_sections:
                raise ValueError(
                    "cited scope query cache key required sections must be non-empty"
                )
            normalized = tuple(_norm_num_token(section) for section in self.required_sections)
            if any(not section for section in normalized):
                raise ValueError(
                    "cited scope query cache key contains an empty section"
                )
            if normalized != tuple(sorted(set(normalized))):
                raise ValueError(
                    "cited scope query cache key required sections must be sorted"
                )
            object.__setattr__(self, "required_sections", normalized)


@dataclass(slots=True)
class CitedScopeQueryProductCache:
    """Bounded root-free cache for explicitly qualified cited-scope products.

    ``put`` accepts only a complete source account and a complete query
    receipt.  A cache entry is therefore a performance observation with a
    conservative admission envelope, not an alternate parser or replay
    authority.  Callers must still use the context manager above so serving is
    an explicit mode at the phase boundary.
    """

    entries: OrderedDict[
        CitedScopeQueryProductCacheKey,
        CitedScopeQueryProduct,
    ] = field(default_factory=OrderedDict)
    max_entries: int = 1024

    def __post_init__(self) -> None:
        if type(self.entries) is not OrderedDict:
            raise TypeError("cited scope query product cache entries must be OrderedDict")
        if type(self.max_entries) is not int or self.max_entries <= 0:
            raise ValueError("cited scope query product cache max_entries must be positive")
        if len(self.entries) > self.max_entries:
            raise ValueError("cited scope query product cache starts over capacity")
        for key, product in self.entries.items():
            if type(key) is not CitedScopeQueryProductCacheKey:
                raise TypeError("cited scope query product cache key is untyped")
            if type(product) is not CitedScopeQueryProduct:
                raise TypeError("cited scope query product cache value is untyped")

    def get(
        self,
        *,
        parent_id: str,
        cited_id: str,
        source_sha256: str,
        topology_digest: str,
        parse_totality_policy_key: str,
        required_sections: tuple[str, ...] | None,
    ) -> CitedScopeQueryProduct | None:
        key = CitedScopeQueryProductCacheKey(
            parent_id=parent_id,
            cited_id=cited_id,
            source_sha256=source_sha256,
            topology_digest=topology_digest,
            parse_totality_policy_key=parse_totality_policy_key,
            required_sections=required_sections,
        )
        product = self.entries.get(key)
        if product is not None:
            self.entries.move_to_end(key)
        return product

    def put(
        self,
        *,
        parent_id: str,
        parse_totality_policy_key: str,
        required_sections: tuple[str, ...] | None,
        product: CitedScopeQueryProduct,
    ) -> None:
        if type(product) is not CitedScopeQueryProduct:
            raise TypeError("cited scope query product cache accepts exact products")
        if product.source_account is None or not product.source_account.complete:
            raise ValueError(
                "cited scope query product cache requires a complete source account"
            )
        if product.source_account_residual is not None:
            raise ValueError(
                "cited scope query product cache rejects source-account residuals"
            )
        projection = product.projection
        if projection.status != "complete" or projection.topology_digest is None:
            raise ValueError(
                "cited scope query product cache requires a complete topology projection"
            )
        query_batch = product.query_batch
        if not query_batch.all_resolved:
            raise ValueError(
                "cited scope query product cache requires an all-resolved receipt"
            )
        if required_sections is not None:
            requested = tuple(row.section for row in query_batch.rows)
            normalized = tuple(_norm_num_token(section) for section in required_sections)
            if requested != normalized:
                raise ValueError(
                    "cited scope query product cache subjects disagree with receipt"
                )
        key = CitedScopeQueryProductCacheKey(
            parent_id=parent_id,
            cited_id=product.artifact.cited_id,
            source_sha256=product.artifact.source_sha256,
            topology_digest=projection.topology_digest,
            parse_totality_policy_key=parse_totality_policy_key,
            required_sections=required_sections,
        )
        self.entries[key] = product
        self.entries.move_to_end(key)
        while len(self.entries) > self.max_entries:
            self.entries.popitem(last=False)

    def clear(self) -> None:
        self.entries.clear()


FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND = (
    "FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND"
)


class FiOriginalOperationCaptureDenominatorHashUnbound(Exception):
    """Capture refused an unbound SourceExpressionDenominatorAccount hash.

    Process continuation may conserve this as refusal custody only when
    receiving has already typed ACCOUNT_CHECK. Direct / recapture callers
    stay loud. This exception is not a public wire schema and grants no
    replay authority. Fields are set once at construction (frozen payload
    contract without a frozen dataclass Exception, which cannot receive
    traceback assignment).
    """

    __slots__ = (
        "parser_input_hash",
        "account_source_hash",
        "account_root",
        "clause_text",
        "corrective_action",
        "operations",
        "lowering_diagnostics",
    )

    def __init__(
        self,
        *,
        parser_input_hash: str,
        account_source_hash: str,
        account_root: str,
        clause_text: str,
        corrective_action: str,
        operations: tuple[LegalOperation, ...],
        lowering_diagnostics: tuple[ClauseAstLoweringDiagnostic, ...],
    ) -> None:
        self.parser_input_hash = parser_input_hash
        self.account_source_hash = account_source_hash
        self.account_root = account_root
        self.clause_text = clause_text
        self.corrective_action = corrective_action
        self.operations = operations
        self.lowering_diagnostics = lowering_diagnostics
        super().__init__(
            f"{FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND}: "
            "SourceExpressionDenominatorAccount source_hash is not bound "
            "to exact parser input"
        )


@dataclass(frozen=True, slots=True)
class FiOriginalOperationCaptureRefusalCustody:
    """Returned refusal account for original-operation capture under ACCOUNT_CHECK.

    Conserves the exact first-lowering population and receiving/capture
    receipts without minting FrontendNormalizationResult or a bound product.
    refused_compile_temporal_events is refusal accounting only — never an
    executable amendment temporal stream.
    """

    parse_result: ClauseParseResult
    operations: tuple[LegalOperation, ...]
    lowering_diagnostics: tuple[ClauseAstLoweringDiagnostic, ...]
    parser_input_hash: str
    account_source_hash: str
    account_root: str
    clause_text: str
    corrective_action: str
    capture_finding: Finding
    receiving_result: "FinlandParserDenominatorReceivingDisagreement"
    refused_compile_temporal_events: tuple[TemporalEvent, ...] = ()

    def __post_init__(self) -> None:
        from lawvm.finland.parser_denominator_receiving_check import (
            FinlandParserDenominatorReceivingDisagreement,
        )

        if type(self.parse_result) is not ClauseParseResult:
            raise TypeError("refusal custody requires exact ClauseParseResult")
        if type(self.operations) is not tuple or not all(
            isinstance(operation, LegalOperation) for operation in self.operations
        ):
            raise TypeError("refusal custody operations must be a LegalOperation tuple")
        if type(self.lowering_diagnostics) is not tuple or not all(
            isinstance(diagnostic, ClauseAstLoweringDiagnostic)
            for diagnostic in self.lowering_diagnostics
        ):
            raise TypeError("refusal custody diagnostics must be a lowering-diagnostic tuple")
        if type(self.capture_finding) is not Finding:
            raise TypeError("refusal custody requires exact capture Finding")
        if (
            self.capture_finding.kind
            != FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        ):
            raise ValueError("refusal custody capture Finding kind mismatch")
        if type(self.receiving_result) is not FinlandParserDenominatorReceivingDisagreement:
            raise TypeError(
                "refusal custody requires FinlandParserDenominatorReceivingDisagreement"
            )
        if type(self.refused_compile_temporal_events) is not tuple or not all(
            type(event) is TemporalEvent for event in self.refused_compile_temporal_events
        ):
            raise TypeError(
                "refusal custody refused_compile_temporal_events must be a TemporalEvent tuple"
            )


@dataclass(frozen=True, slots=True)
class _LegalOperationProduct:
    """Parser-owned legal operations plus their lowering receipts.

    A cited-scope query and the incumbent recursive compiler consume the same
    parse result.  Keep the operation tuple and its typed lowering diagnostics
    together so the query can inspect it once and the full compiler can reuse
    it without losing the diagnostics that normally accompany extraction.
    This is an internal, source-stage carrier; it never grants replay
    authority.
    """

    operations: tuple[LegalOperation, ...]
    lowering_diagnostics: tuple[ClauseAstLoweringDiagnostic, ...] = ()
    parser_input_hash: str | None = None
    denominator_source_hash: str | None = None
    denominator_account_root: str | None = None
    operation_value_roots: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if type(self.operations) is not tuple or not all(
            isinstance(operation, LegalOperation) for operation in self.operations
        ):
            raise TypeError("legal operation product operations must be a tuple")
        if type(self.lowering_diagnostics) is not tuple or not all(
            isinstance(diagnostic, ClauseAstLoweringDiagnostic)
            for diagnostic in self.lowering_diagnostics
        ):
            raise TypeError("legal operation product diagnostics must be a tuple")
        if (self.denominator_source_hash is None) != (self.denominator_account_root is None):
            raise ValueError("legal operation product denominator hash and root must be present together")
        if (self.parser_input_hash is None) != (self.operation_value_roots is None):
            raise ValueError("legal operation product parser hash and value roots must be present together")
        if self.denominator_source_hash is not None and self.denominator_source_hash != self.parser_input_hash:
            raise ValueError("legal operation product denominator source hash differs from parser input hash")
        for field_name, value in (
            ("parser_input_hash", self.parser_input_hash),
            ("denominator_source_hash", self.denominator_source_hash),
        ):
            if value is not None and (
                type(value) is not str or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise ValueError(f"legal operation product {field_name} must be 64 lowercase hex characters")
        if self.denominator_account_root is not None and (
            type(self.denominator_account_root) is not str
            or len(self.denominator_account_root) != 71
            or not self.denominator_account_root.startswith("sha256:")
            or any(char not in "0123456789abcdef" for char in self.denominator_account_root[7:])
        ):
            raise ValueError("legal operation product denominator root must be sha256:<64 lowercase hex>")
        if self.operation_value_roots is not None:
            if type(self.operation_value_roots) is not tuple or len(self.operation_value_roots) != len(self.operations):
                raise TypeError("legal operation product value roots must preserve operation tuple length")
            if any(
                type(root) is not str or len(root) != 71 or not root.startswith("sha256:")
                or any(char not in "0123456789abcdef" for char in root[7:])
                for root in self.operation_value_roots
            ):
                raise ValueError("legal operation product value roots must be sha256:<64 lowercase hex>")


def _legal_operation_value_root(operation: LegalOperation) -> str:
    """Commit one original typed operation, retaining the complete payload view."""
    if type(operation) is not LegalOperation:
        raise TypeError("original legal operation commitment requires exact LegalOperation")
    from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_address_projection,
        closed_legal_operation_projection,
    )
    from lawvm.core.ir import OperationOccurrenceDerivation

    if operation.scope_confidence is None:
        projection = closed_legal_operation_projection(operation)
    else:
        from lawvm.finland.execution_subject_adapter import fi_composite_operation_projection

        projection = fi_composite_operation_projection(operation).projection
    derivation = operation.producer_occurrence_derivation
    if derivation is not None:
        if type(derivation) is not OperationOccurrenceDerivation:
            raise TypeError("original operation derivation must have its exact typed species")
        OperationOccurrenceDerivation(
            rule_id=derivation.rule_id,
            parent_effect_id=derivation.parent_effect_id,
            parent_action=derivation.parent_action,
            parent_target=derivation.parent_target,
        )
    return canonical_json_hash(
        {
            "domain": "lawvm.fi.original_legal_operation_value.v1",
            "operation": projection,
            # The composite projection strips source-positional attrs. This
            # additional exact payload witness must detect their later mutation.
            "original_payload": (
                cast(JsonValue, operation.payload.to_jsonable_dict())
                if operation.payload is not None else None
            ),
            # Occurrence evidence is deliberately excluded from execution
            # semantics, but its captured value must remain conserved here.
            "original_occurrence_derivation": (
                {
                    "rule_id": derivation.rule_id,
                    "parent_effect_id": derivation.parent_effect_id,
                    "parent_action": derivation.parent_action.value,
                    "parent_target": closed_address_projection(derivation.parent_target),
                }
                if derivation is not None else None
            ),
        }
    )


def _amendment_op_value_root(operation: AmendmentOp) -> str:
    """Capture the closed normalized value, excluding selector memo caches.

    This local JSON projection checks custody only. Ordinary owners continue
    to decide whether the captured operation may execute.
    """
    from lawvm.core.parse_witness import parse_witness_to_dict
    from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
    from lawvm.core.target_selector import AddressSegment
    from lawvm.finland.op_provenance import (
        ConfidenceTier, Parsed, Recovered, RecognitionCoverage, RecoverySurface,
    )
    from lawvm.finland.ops import PostRepealItemShiftEffect, SectionPathResolutionReason

    if type(operation) is not AmendmentOp:
        raise TypeError("normalized value capture requires exact AmendmentOp")

    def optional_text(value: str | None, name: str) -> str | None:
        if value is not None and type(value) is not str:
            raise TypeError(f"normalized value {name} must be exact str or None")
        return value

    def text_tuple(value: tuple[str, ...], name: str) -> list[str]:
        if type(value) is not tuple or any(type(member) is not str for member in value):
            raise TypeError(f"normalized value {name} must be exact tuple[str, ...]")
        return list(value)

    def segments(value: tuple[AddressSegment, ...], name: str) -> list[dict[str, JsonValue]]:
        if type(value) is not tuple:
            raise TypeError(f"normalized value {name} must be exact tuple")
        rows: list[dict[str, JsonValue]] = []
        for segment in value:
            if type(segment) is not AddressSegment or type(segment.kind) is not str or type(segment.label) is not str:
                raise TypeError(f"normalized value {name} requires exact AddressSegment[str, str]")
            rows.append({"kind": segment.kind, "label": segment.label})
        return rows

    selector = operation.target_selector
    if type(selector) is not TargetSelector or type(selector.scope) is not TargetScope:
        raise TypeError("normalized target selector requires exact TargetSelector and TargetScope")
    scope = selector.scope
    if type(scope.scope_status) is not ScopeStatus:
        raise TypeError("normalized target scope requires exact ScopeStatus")
    if selector.special is not None and type(selector.special) is not FacetKind:
        raise TypeError("normalized target special requires exact FacetKind or None")
    scope_confidence = operation.scope_confidence
    scope_projection: JsonValue = None
    if scope_confidence is not None:
        if (
            type(scope_confidence) is not ScopeConfidence
            or type(scope_confidence.tag) is not str
            or type(scope_confidence.source) is not ScopeResolutionSource
            or type(scope_confidence.confidence) is not ScopeResolutionConfidence
            or (
                scope_confidence.fallback_reason is not None
                and type(scope_confidence.fallback_reason) is not SectionPathResolutionReason
            )
        ):
            raise TypeError("normalized scope confidence has unsupported exact species")
        scope_projection = {
            "tag": scope_confidence.tag,
            "source": scope_confidence.source.value,
            "confidence": scope_confidence.confidence.value,
            "resolved_chapter": optional_text(scope_confidence.resolved_chapter, "scope.resolved_chapter"),
            "fallback_reason": scope_confidence.fallback_reason.value if scope_confidence.fallback_reason is not None else None,
        }

    def spans(value: tuple[tuple[int, int], ...], name: str) -> list[list[int]]:
        if type(value) is not tuple:
            raise TypeError(f"normalized value {name} must be exact tuple")
        rows: list[list[int]] = []
        for span in value:
            if type(span) is not tuple or len(span) != 2 or any(type(point) is not int for point in span):
                raise TypeError(f"normalized value {name} requires exact (int, int) spans")
            rows.append([span[0], span[1]])
        return rows

    shift = operation.post_repeal_item_shift_effect
    shift_projection: JsonValue = None
    if shift is not None:
        if (
            type(shift) is not PostRepealItemShiftEffect
            or type(shift.source_clause) is not str
            or type(shift.parse_witness) is not ParseWitness
            or type(shift.rule_id) is not str
        ):
            raise TypeError("normalized item-shift effect has unsupported exact species")
        shift_projection = {
            "source_items": text_tuple(shift.source_items, "shift.source_items"),
            "target_items": text_tuple(shift.target_items, "shift.target_items"),
            "source_clause": shift.source_clause,
            "source_span": spans((shift.source_span,), "shift.source_span")[0],
            "parse_witness": cast(JsonValue, parse_witness_to_dict(shift.parse_witness)),
            "rule_id": shift.rule_id,
        }

    activation = operation.temporal_activation
    activation_projection: JsonValue = None
    if activation is not None:
        if (
            type(activation) is not ActivationRule
            or type(activation.kind) is not str
            or activation.kind not in {"immediate", "fixed_date", "pending_decree", "pending_condition"}
            or type(activation.effective_date) is not str
            or type(activation.condition_ref) is not str
            or type(activation.raw_text) is not str
        ):
            raise TypeError("normalized activation has unsupported exact shape")
        activation_projection = {
            "kind": activation.kind,
            "effective_date": activation.effective_date,
            "condition_ref": activation.condition_ref,
            "raw_text": activation.raw_text,
        }

    if type(operation.op_type) is not OpType:
        raise TypeError("normalized operation requires exact OpType")
    if operation.move_clause_target_unit_kind is not None and (
        type(operation.move_clause_target_unit_kind) is not str
        or operation.move_clause_target_unit_kind not in {"section", "chapter", "part"}
    ):
        raise TypeError("normalized move target kind is outside its closed vocabulary")
    if operation.source_issue_date is not None and type(operation.source_issue_date) is not date:
        raise TypeError("normalized source issue date requires exact date or None")
    for name, value in (
        ("voimaantulo_repeal", operation.voimaantulo_repeal),
        ("is_temporary", operation.is_temporary),
        ("has_exact_bound_payload", operation.has_exact_bound_payload),
        ("preserve_explicit_heading_facet", operation.preserve_explicit_heading_facet),
        ("_from_fallback", operation._from_fallback),
    ):
        if type(value) is not bool:
            raise TypeError(f"normalized value {name} requires exact bool")
    for name, value in (("op_id", operation.op_id), ("source_statute", operation.source_statute), ("source_title", operation.source_title)):
        if type(value) is not str:
            raise TypeError(f"normalized value {name} requires exact str")
    if operation.lo is not None and type(operation.lo) is not LegalOperation:
        raise TypeError("normalized LO requires exact LegalOperation or None")

    provenance = operation._provenance
    provenance_projection: JsonValue = None
    if type(provenance) is Parsed:
        if type(provenance.grammar_rule_id) is not str:
            raise TypeError("normalized Parsed provenance requires exact rule text")
        provenance_projection = {"kind": "parsed", "grammar_rule_id": provenance.grammar_rule_id}
    elif type(provenance) is Recovered:
        if (
            type(provenance.surface) is not RecoverySurface
            or type(provenance.recognizer_ids) is not frozenset
            or any(type(member) is not RecognizerId for member in provenance.recognizer_ids)
            or type(provenance.tier) is not ConfidenceTier
            or type(provenance.coverage) is not RecognitionCoverage
            or type(provenance.from_fallback_provenance) is not bool
        ):
            raise TypeError("normalized Recovered provenance has unsupported exact shape")
        provenance_projection = {
            "kind": "recovered",
            "surface": provenance.surface.value,
            "recognizer_ids": sorted(member.value for member in provenance.recognizer_ids),
            "tier": provenance.tier.value,
            "coverage": {
                "recognized_spans": spans(provenance.coverage.recognized_spans, "coverage.recognized_spans"),
                "skipped_spans": spans(provenance.coverage.skipped_spans, "coverage.skipped_spans"),
            },
            "from_fallback_provenance": provenance.from_fallback_provenance,
        }
    elif provenance is not None:
        raise TypeError("normalized provenance requires exact Parsed, Recovered or None")
    stamped = operation._stamped_recognizers
    if type(stamped) is not frozenset or any(type(member) is not RecognizerId for member in stamped):
        raise TypeError("normalized recognizer stamps require exact frozenset[RecognizerId]")

    projection: dict[str, JsonValue] = {
        "op_id": operation.op_id,
        "op_type": operation.op_type.value,
        "target_selector": {
            "relative_path": segments(selector.relative_path, "selector.relative_path"),
            "scope": {
                "scope_status": scope.scope_status.value,
                "path": segments(scope.path, "scope.path"),
                "rule_id": optional_text(scope.rule_id, "scope.rule_id"),
            },
            "special": selector.special.value if selector.special is not None else None,
            "source_rule_id": optional_text(selector.source_rule_id, "selector.source_rule_id"),
            "special_raw": optional_text(selector.special_raw, "selector.special_raw"),
        },
        "named_row_targets": text_tuple(operation.named_row_targets, "named_row_targets"),
        "numbered_table_targets": text_tuple(operation.numbered_table_targets, "numbered_table_targets"),
        "move_clause_target_unit_kind": operation.move_clause_target_unit_kind,
        "voimaantulo_repeal": operation.voimaantulo_repeal,
        "extraction_provenance_tags": text_tuple(operation.extraction_provenance_tags, "extraction_provenance_tags"),
        "target_guessing_provenance_tags": text_tuple(operation.target_guessing_provenance_tags, "target_guessing_provenance_tags"),
        "scope_provenance_tags": text_tuple(operation.scope_provenance_tags, "scope_provenance_tags"),
        "scope_confidence": scope_projection,
        "source_statute": operation.source_statute,
        "source_issue_date": operation.source_issue_date.isoformat() if operation.source_issue_date is not None else None,
        "source_title": operation.source_title,
        "target_version_statute_id": optional_text(operation.target_version_statute_id, "target_version_statute_id"),
        "post_repeal_item_shift_label": optional_text(operation.post_repeal_item_shift_label, "post_repeal_item_shift_label"),
        "post_repeal_item_shift_effect": shift_projection,
        "body_chapter_move_from": optional_text(operation.body_chapter_move_from, "body_chapter_move_from"),
        "lo": _legal_operation_value_root(operation.lo) if operation.lo is not None else None,
        "is_temporary": operation.is_temporary,
        "has_exact_bound_payload": operation.has_exact_bound_payload,
        "temporal_activation": activation_projection,
        "preserve_explicit_heading_facet": operation.preserve_explicit_heading_facet,
        "witness_rule_id": optional_text(operation.witness_rule_id, "witness_rule_id"),
        "_provenance": provenance_projection,
        "_stamped_recognizers": sorted(member.value for member in stamped),
        "_from_fallback": operation._from_fallback,
    }
    # Both omitted fields cache the selector's compatibility projection and
    # are invalidated/keyed by the selector; they own no independent meaning.
    _amendment_op_normalized_value_field_census = frozenset(
        {
            "op_id",
            "op_type",
            "target_selector",
            "named_row_targets",
            "numbered_table_targets",
            "move_clause_target_unit_kind",
            "voimaantulo_repeal",
            "extraction_provenance_tags",
            "target_guessing_provenance_tags",
            "scope_provenance_tags",
            "scope_confidence",
            "source_statute",
            "source_issue_date",
            "source_title",
            "target_version_statute_id",
            "post_repeal_item_shift_label",
            "post_repeal_item_shift_effect",
            "body_chapter_move_from",
            "lo",
            "is_temporary",
            "has_exact_bound_payload",
            "temporal_activation",
            "preserve_explicit_heading_facet",
            "witness_rule_id",
            "_provenance",
            "_stamped_recognizers",
            "_from_fallback",
        }
    )
    if set(projection) != _amendment_op_normalized_value_field_census:
        raise TypeError("FI_NORMALIZED_OPERATION_VALUE_FIELD_CENSUS: update the closed capture for AmendmentOp fields")
    return canonical_json_hash({"domain": "lawvm.fi.normalized_amendment_op_value.v1", "amendment_op": projection})


def _capture_legal_operation_product(
    *,
    parse_result: ClauseParseResult,
    operations: tuple[LegalOperation, ...],
    lowering_diagnostics: tuple[ClauseAstLoweringDiagnostic, ...],
) -> _LegalOperationProduct:
    """Snapshot first-lowering custody without re-entering the parser/lowerer."""
    if type(parse_result) is not ClauseParseResult:
        raise TypeError("original operation capture requires exact ClauseParseResult")
    if type(parse_result.parser_input_text) is not str:
        raise TypeError("ClauseParseResult.parser_input_text must be an exact string")
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAbsence, SourceExpressionDenominatorAccount,
    )

    parser_input_hash = hashlib.sha256(parse_result.parser_input_text.encode("utf-8")).hexdigest()
    denominator = parse_result.source_expression_denominator
    if type(denominator) is SourceExpressionDenominatorAccount:
        if denominator.source_hash != parser_input_hash:
            raise FiOriginalOperationCaptureDenominatorHashUnbound(
                parser_input_hash=parser_input_hash,
                account_source_hash=denominator.source_hash,
                account_root=denominator.account_root,
                clause_text=parse_result.parser_input_text[:400],
                corrective_action=(
                    "restore SourceExpressionDenominatorAccount bound to the "
                    "exact parser input, or keep the receiving ACCOUNT_CHECK "
                    "disagreement without claiming a bound original-operation "
                    "product denominator"
                ),
                operations=operations,
                lowering_diagnostics=lowering_diagnostics,
            )
        denominator_source_hash = denominator.source_hash
        denominator_account_root = denominator.account_root
    elif denominator is SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE:
        denominator_source_hash = None
        denominator_account_root = None
    else:
        raise TypeError("ClauseParseResult carries an unknown denominator state")
    return _LegalOperationProduct(
        operations=operations,
        lowering_diagnostics=lowering_diagnostics,
        parser_input_hash=parser_input_hash,
        denominator_source_hash=denominator_source_hash,
        denominator_account_root=denominator_account_root,
        operation_value_roots=tuple(_legal_operation_value_root(operation) for operation in operations),
    )


@dataclass(frozen=True, slots=True)
class _CitedScopeNormalizedOperationProduct:
    """Preflight-owned LO normalization for one exact cited compile call.

    The carrier is valid only for the immutable master/source-tree pair that
    produced it.  It contains parser-owned legal operations after the same
    scope normalization chain used by the full compiler; it contains no XML
    root, source model, callback, or replay authority.
    """

    operations: tuple[LegalOperation, ...]
    master_identity: int
    source_tree_identity: int
    source_model_identity: int | None = None

    def __post_init__(self) -> None:
        if type(self.operations) is not tuple or not all(
            isinstance(operation, LegalOperation) for operation in self.operations
        ):
            raise TypeError(
                "cited scope normalized operation product operations must be a tuple"
            )
        if type(self.master_identity) is not int or self.master_identity <= 0:
            raise ValueError("cited scope normalized operation product needs a master identity")
        if type(self.source_tree_identity) is not int or self.source_tree_identity <= 0:
            raise ValueError(
                "cited scope normalized operation product needs a source-tree identity"
            )
        if self.source_model_identity is not None and (
            type(self.source_model_identity) is not int
            or self.source_model_identity <= 0
        ):
            raise ValueError(
                "cited scope normalized operation product source-model identity is invalid"
            )


_cited_scope_cache: OrderedDict[_CitedScopeCacheKey, _CitedScopeMap] = OrderedDict()


@dataclass(frozen=True, slots=True)
class _CitedScopeSourceArtifactCacheKey:
    """Source-only identity for one detached cited-scope artifact."""

    parent_id: str
    cited_id: str
    source_sha256: str
    parse_totality_policy_key: str


_cited_scope_source_artifact_cache: OrderedDict[
    _CitedScopeSourceArtifactCacheKey,
    CitedVersionScopeArtifact,
] = OrderedDict()
_cited_effective_date_cache: OrderedDict[str, str | None] = OrderedDict()
_REINSTATEMENT_SECTION_LIST_FRAGMENT = (
    r"\d{1,4}(?:\s*[a-zäöå])?"
    r"(?:\s*(?:,|ja|sekä)\s*\d{1,4}(?:\s*[a-zäöå])?){0,60}"
)
_REINSTATEMENT_SECTION_LABEL_RE = re.compile(
    r"\A\d{1,4}(?:\s*[a-zäöå])?\Z",
    flags=re.I,
)
_REINSTATEMENT_SECTION_LIST_SEPARATOR_RE = compile_classifier_regex(
    r"\s*(?:,|\bja\b|\bsekä\b)\s*",
    flags=re.I,
    classifier_id="fi.frontend_compile.reinstatement_section_list_separator",
    enable_prefilter=False,
)
_REPEALED_SECTION_REPLACEMENT_LIST_RE = re.compile(
    rf"kumot[a-zäöå]{{0,20}}\s+(?P<old>{_REINSTATEMENT_SECTION_LIST_FRAGMENT})"
    rf"\s*§\s*:\s*n\s+tilalle\s+uusi\s+(?P<new>{_REINSTATEMENT_SECTION_LIST_FRAGMENT})\s*§",
    flags=re.I,
)
_LOCAL_CHAPTER_INSERT_SCOPE_BEFORE_REINSTATEMENT_RE = re.compile(
    r"(?:\A|[,;]|\bsekä\b|\bja\b)\s*"
    r"(?:lisätään\s+)?"
    r"(?:\d{1,4}(?:\s*[a-zäöå])?\s+)?lukuun\b[^,;]{0,160}\Z",
    flags=re.I,
)
_CITED_REPEALED_SECTION_REPLACEMENT_RE = re.compile(
    rf"(?:mainitulla\s+\w+\s+|(?:siitä\s+)?lailla\s+)"
    rf"(?P<num>\d{{1,5}})/(?P<year>\d{{4}})\s+"
    rf"kumot[a-zäöå]{{0,20}}\s+(?P<old>{_REINSTATEMENT_SECTION_LIST_FRAGMENT})"
    rf"\s*§\s*:\s*n\s+tilalle\s+uusi\s+(?P<new>{_REINSTATEMENT_SECTION_LIST_FRAGMENT})\s*§",
    flags=re.I,
)


def _normalized_reinstatement_section_list(text: str) -> tuple[str, ...]:
    labels: list[str] = []
    for part in _REINSTATEMENT_SECTION_LIST_SEPARATOR_RE.split(text or ""):
        if not part or _REINSTATEMENT_SECTION_LABEL_RE.fullmatch(part) is None:
            return ()
        labels.append(_norm_num_token(part))
    return tuple(labels)


def _matching_reinstatement_lists(old_text: str, new_text: str) -> tuple[str, ...]:
    old_labels = _normalized_reinstatement_section_list(old_text)
    new_labels = _normalized_reinstatement_section_list(new_text)
    if not old_labels or old_labels != new_labels:
        return ()
    return old_labels


def _reinstatement_match_has_local_chapter_insert_scope(
    normalized_johto: str,
    match_start: int,
) -> bool:
    prefix = normalized_johto[max(0, match_start - 180) : match_start]
    # lawvm-regex: prefilter bounded local-chapter-insert scope disambiguation on owned normalized johto prefix; mints no legal state
    return _LOCAL_CHAPTER_INSERT_SCOPE_BEFORE_REINSTATEMENT_RE.search(prefix) is not None


@lru_cache(maxsize=512)
def _cached_cited_parse_result(
    cited_id: str,
    parse_statute_id: str,
    normalized_johto: str,
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
) -> "ClauseParseResult":
    """Return a bounded parse result for cited-statute scope compilation.

    The replay-dependent scope lift still recompiles ops against the current
    master tree; this cache only avoids re-tokenizing/re-parsing the same cited
    johtolause text with the same diagnostic statute id.
    """
    return _parse_clause_for_frontend_compile(
        normalized_johto,
        statute_id=parse_statute_id,
        parse_totality_policy=parse_totality_policy,
    )


def _cited_scope_preflight_has_candidate(
    *,
    cited_parse_result: "ClauseParseResult",
    cited_johto: str,
    cited_tree: "etree._Element",
    master: "ReplayState",
    legal_ops: Sequence[LegalOperation] | None = None,
    source_model: "AmendmentSourceModel | None" = None,
    normalized_legal_operations_out: list[
        _CitedScopeNormalizedOperationProduct
    ] | None = None,
) -> bool:
    """Prove that the cited-scope compiler has a typed scope candidate.

    ``_compiled_cited_section_scopes`` exists only to recover a chapter/part
    scope for the parent operation.  Its expensive recursive compiler used to
    run even when the cited clause's already-typed section operations had no
    scope and the amendment body supplied no unique chapter scope.  Re-run the
    same initial typed scope chain used by ``normalize_and_compile_ops`` and
    retain the full compiler only when that chain, or its existing typed body
    inference, has a candidate.  This is a pruning proof, not a replacement
    parser: fallback/partial parses and non-section output stay conservative.
    """

    if cited_parse_result.parse_error or cited_parse_result.used_legacy_fallback:
        return True
    if cited_parse_result.residuals:
        return True
    parsed_ops = cited_parse_result.parsed_ops
    if not parsed_ops:
        return True
    typed_legal_ops = (
        tuple(legal_ops)
        if legal_ops is not None
        else tuple(extract_johtolause_legal_ops_from_parse_result(cited_parse_result))
    )
    if not typed_legal_ops:
        return True
    normalized_legal_ops = _strip_unjustified_chapter_scope_from_unique_sections(
        list(typed_legal_ops),
        cited_johto,
        master,
        source_model=source_model,
    )
    normalized_legal_ops = _assign_chapter_scope_from_johtolause(
        normalized_legal_ops,
        cited_johto,
        master,
    )
    normalized_legal_ops = _assign_scope_from_renumber_destinations(
        normalized_legal_ops
    )
    if normalized_legal_operations_out is not None:
        normalized_legal_operations_out.append(
            _CitedScopeNormalizedOperationProduct(
                operations=tuple(normalized_legal_ops),
                master_identity=id(master.ir),
                source_tree_identity=id(cited_tree),
                source_model_identity=(id(source_model) if source_model is not None else None),
            )
        )

    # A parser-owned chapter/part is already a positive scope witness.  The
    # full compiler still owns the final scope map and all later enrichments,
    # but it can now consume the exact normalized LO product above.
    if any(
        parsed_op.chapter or parsed_op.part
        for parsed_op in parsed_ops
    ):
        return True
    ops: list[AmendmentOp] = []
    for index, legal_op in enumerate(normalized_legal_ops):
        ops.extend(AmendmentOp.from_lo(legal_op, index))
    if not ops or any(_frontend_target_view(op.target_selector).target_unit_kind != "section" for op in ops):
        return True
    if any(
        _frontend_target_view(op.target_selector).target_chapter or _frontend_target_view(op.target_selector).target_part
        for op in ops
    ):
        return True
    return any(
        _body_chapter_scope_for_section_op(
            op=op,
            muutos_tree=cited_tree,
            master=master,
            johto=cited_johto,
            source_model=source_model,
        )
        is not None
        for op in ops
    )


def _direct_cited_section_scopes_from_parse_result(
    parse_result: "ClauseParseResult",
    *,
    legal_ops: Sequence[LegalOperation] | None = None,
    master: "ReplayState | None" = None,
    required_sections: Sequence[str] | None = None,
) -> dict[str, tuple[str | None, str | None]] | None:
    """Project an unambiguous explicit section scope without recursive replay.

    A cited amendment whose typed ClauseAST consists solely of explicitly
    chapter/part-scoped section operations already owns the exact scope fact
    needed by the parent selector.  Re-running the whole FI compiler for that
    fact only repeats source-model enrichment and cited-version recursion.  The
    fast path is deliberately narrow.  A legacy/fallback parse or residual
    parse may use this lane only for an exact caller-supplied subject set, and
    only when every requested label has one explicit typed scope.  Unrelated
    section operations may be skipped; a broad operation or any operation that
    touches a requested label declines the projection.  The ordinary compiler
    remains the authority for every incomplete or ambiguous envelope.
    """

    if parse_result.parse_error is not None:
        return None
    required = (
        None
        if required_sections is None
        else {
            _norm_num_token(section)
            for section in required_sections
            if _norm_num_token(section)
        }
    )
    if required is not None and not required:
        return None
    if (
        (parse_result.used_legacy_fallback or parse_result.residuals)
        and required is None
    ):
        return None
    typed_legal_ops = (
        tuple(legal_ops)
        if legal_ops is not None
        else tuple(extract_johtolause_legal_ops_from_parse_result(parse_result))
    )
    if not typed_legal_ops:
        return None
    supported_actions = {
        StructuralAction.REPLACE,
        StructuralAction.REPEAL,
        StructuralAction.INSERT,
        StructuralAction.RENUMBER,
        StructuralAction.HEADING_REPLACE,
        StructuralAction.META,
        StructuralAction.TEXT_PATCH,
    }
    section_scopes: dict[str, tuple[str | None, str | None]] = {}
    for legal_op in typed_legal_ops:
        # Preserve the conversion boundary's fail-loud repeal-payload check
        # even though this read-only scope query no longer constructs an
        # AmendmentOp shell.  Unknown actions decline to the incumbent
        # conversion path, where the exhaustive action map remains authoritative.
        if legal_op.action not in supported_actions:
            if required is not None:
                unsupported_sections = {
                    _norm_num_token(section)
                    for kind, label in legal_op.target.path
                    if kind == "section"
                    for section in _expand_section_range(label)
                    if _norm_num_token(section)
                }
                if unsupported_sections and unsupported_sections.isdisjoint(required):
                    continue
            return None
        validate_fi_repeal_payload(legal_op)
        if classify_legal_operation_conversion_skip(legal_op) is not None:
            continue
        by_kind: dict[str, list[str]] = {}
        for kind, label in legal_op.target.path:
            by_kind.setdefault(kind, []).append(label)
        sections = tuple(by_kind["section"] if "section" in by_kind else ())
        expanded_sections = {
            _norm_num_token(section)
            for section in sections
            for section in _expand_section_range(section)
            if _norm_num_token(section)
        }
        if required is not None and (
            not sections
            or expanded_sections.isdisjoint(required)
        ):
            if (
                not sections
                and legal_op.action is StructuralAction.HEADING_REPLACE
            ):
                # A chapter-heading edit carries no section-scope fact.  It
                # cannot change the explicit subject's chapter/part binding;
                # keep it in the parser's enclosing evidence ledger while
                # allowing this read-only exact-subject projection.
                continue
            # An unrelated section operation cannot change the chapter/part
            # scope of an exact requested subject.  Keep it out of this
            # read-only projection; the source parser's residual/operation
            # accounting remains attached to the enclosing compile result.
            if sections:
                continue
            # A chapter/part/container operation has an unknown envelope and
            # may affect any requested section.  Never guess around it.
            return None
        if (
            len(sections) != 1
            or not sections[0]
            or any(len(values) > 1 for values in by_kind.values())
            or not (by_kind.get("chapter") or by_kind.get("part"))
        ):
            if required is not None and expanded_sections.isdisjoint(required):
                continue
            return None
        path_kinds = tuple(kind for kind, _label in legal_op.target.path)
        section_index = path_kinds.index("section")
        if path_kinds[:section_index] not in {
            (),
            ("part",),
            ("chapter",),
            ("part", "chapter"),
        }:
            return None
        if path_kinds[section_index + 1 :] not in {
            (),
            ("subsection",),
            ("subsection", "item"),
            ("subsection", "item", "subitem"),
        }:
            return None
        part = by_kind.get("part", [None])[0]
        chapter = by_kind.get("chapter", [None])[0]
        scope = (
            _norm_num_token(part) if part else None,
            _norm_num_token(chapter) if chapter else None,
        )
        for section in _expand_section_range(sections[0]):
            section_norm = _norm_num_token(section)
            if not section_norm:
                return None
            if required is not None and section_norm not in required:
                continue
            previous = section_scopes.get(section_norm)
            if previous is not None and previous != scope:
                return None
            section_scopes[section_norm] = scope
    if not section_scopes or (required is not None and not required.issubset(section_scopes)):
        return None
    if master is not None:
        # The source-owned direct scope is only a candidate until the exact
        # live path agrees.  This rejects numeric/roman part aliases and
        # missing chapter facets instead of silently inventing a canonical
        # address or letting the direct lane outrun the incumbent resolver.
        sections_to_validate = (
            required if required is not None else set(section_scopes)
        )
        for section in sections_to_validate:
            source_part, source_chapter = section_scopes[section]
            live_paths = section_paths_for_label(
                master.provision_index,
                section,
                target_part=source_part,
            )
            if len(live_paths) != 1:
                return None
            live_path = live_paths[0]
            live_parts = tuple(label for kind, label in live_path if kind == "part")
            live_chapters = tuple(
                label for kind, label in live_path if kind == "chapter"
            )
            if len(live_parts) > 1 or len(live_chapters) != 1:
                return None
            live_scope = (
                live_parts[0] if live_parts else None,
                live_chapters[0],
            )
            if (source_part, source_chapter) != live_scope:
                return None
    if required is not None:
        return {section: section_scopes[section] for section in sorted(required)}
    return section_scopes


def _cached_cited_source_body_chapter_facts(
    *,
    cited_id: str,
    source_bytes: bytes,
) -> tuple[_CitedSourceBodyChapterFact, ...]:
    """Return detached unique body-chapter facts for one cited source.

    Whole-section inserts are the one cited-scope shape that needs source-body
    wrapper ancestry.  The old path rebuilt an XML tree and source model for
    every exact-state query even when the cited bytes were unchanged.  Cache
    only the resulting typed facts by content digest; no XML root or source
    model crosses the cache boundary.  The caller still treats these facts as
    evidence and routes them through the existing typed artifact and live
    topology projection.
    """

    if type(source_bytes) is not bytes:
        raise TypeError("cited source body facts require source bytes")
    key = _CitedSourceBodyChapterCacheKey(
        cited_id=cited_id,
        source_sha256=hashlib.sha256(source_bytes).hexdigest(),
    )
    cached = _cited_source_body_chapter_cache.get(key)
    if cached is not None:
        _cited_source_body_chapter_cache.move_to_end(key)
        return cached

    from lawvm.finland.source_model import AmendmentSourceModel

    cited_tree = parse_corpus_xml(source_bytes)
    cited_source_model = AmendmentSourceModel.from_tree(
        cited_tree,
        source_ref=cited_id,
        source_bytes=source_bytes,
    )
    # This query needs only wrapper ancestry.  Route it through the explicit
    # text-free structure waist so section prose is not materialized merely to
    # recover a chapter fact; ordinary cited compilation retains the full
    # source-model inventory separately.
    wrapper_index = cited_source_model.body_structure_wrapper_index()
    facts_list: list[_CitedSourceBodyChapterFact] = []
    for section, chapters in sorted(wrapper_index.section_chapters_by_label.items()):
        if len(chapters) != 1:
            continue
        section_norm = _norm_num_token(section)
        if not section_norm:
            continue
        chapter = _norm_num_token(next(iter(chapters)))
        if not chapter:
            continue
        scopes = wrapper_index.section_scopes_by_label[section] if section in wrapper_index.section_scopes_by_label else frozenset()
        part: str | None = None
        if len(scopes) == 1:
            candidate_part, candidate_chapter = next(iter(scopes))
            if (
                candidate_chapter is not None
                and _norm_num_token(candidate_chapter) == chapter
            ):
                part = _norm_num_token(candidate_part) if candidate_part else None
        facts_list.append(
            _CitedSourceBodyChapterFact(
                section=section_norm,
                chapter=chapter,
                part=part,
            )
        )
    facts = tuple(facts_list)
    _cited_source_body_chapter_cache[key] = facts
    _cited_source_body_chapter_cache.move_to_end(key)
    while len(_cited_source_body_chapter_cache) > _CITED_SCOPE_CACHE_MAX:
        _cited_source_body_chapter_cache.popitem(last=False)
    return facts


def _renumber_destination_cited_section_scopes(
    *,
    cited_id: str,
    source_bytes: bytes,
    legal_ops: Sequence[LegalOperation],
    master: "ReplayState",
    required_sections: Sequence[str] | None,
) -> dict[str, tuple[str | None, str | None]] | None:
    """Project exact section-renumber destinations from detached body facts.

    A cited amendment may contain a broad container migration that makes the
    complete cited compiler expensive, while a parent query asks only for a
    section label introduced by one typed ``RENUMBER`` destination.  When the
    destination is a bare section, the source target owns one complete
    part/chapter parent, the detached amendment body independently places the
    destination under one unique part/chapter, and the current live topology
    confirms that exact path, the scope question is closed without replaying
    every sibling operation.  This is a projection/evidence lane only: it
    returns no executable operation and never changes the cited replay.

    Any malformed, duplicate, part-only, or topology-ambiguous shape declines
    to the incumbent compiler.  The source-body fact is detached and bounded
    by ``_cached_cited_source_body_chapter_facts``; it carries no XML root,
    source model, or live-state authority.
    """

    if not required_sections:
        return None
    required = {_norm_num_token(section) for section in required_sections}
    if not required or any(not section for section in required):
        return None

    destination_parents: dict[str, tuple[str, str]] = {}
    destination_sources: dict[str, tuple[str, str, str]] = {}
    blocked: set[str] = set()
    for operation in legal_ops:
        if operation.action is not StructuralAction.RENUMBER or operation.destination is None:
            continue
        target_kinds = tuple(kind for kind, _label in operation.target.path)
        destination_kinds = tuple(kind for kind, _label in operation.destination.path)
        if destination_kinds != ("section",):
            continue
        destination_section = _norm_num_token(operation.destination.path[0][1])
        if destination_section not in required:
            continue
        if target_kinds != ("part", "chapter", "section"):
            blocked.add(destination_section)
            continue
        target_by_kind = {kind: label for kind, label in operation.target.path}
        part = _norm_num_token(target_by_kind.get("part"))
        chapter = _norm_num_token(target_by_kind.get("chapter"))
        source_section = _norm_num_token(target_by_kind.get("section"))
        if not part or not chapter or not source_section or source_section == destination_section:
            blocked.add(destination_section)
            continue
        scope = (part, chapter)
        previous = destination_parents.get(destination_section)
        if previous is not None and previous != scope:
            blocked.add(destination_section)
            continue
        source_previous = destination_sources.get(destination_section)
        source_claim = (part, chapter, source_section)
        if source_previous is not None and source_previous != source_claim:
            blocked.add(destination_section)
            continue
        destination_parents[destination_section] = scope
        destination_sources[destination_section] = source_claim

    if not destination_parents:
        return None
    body_facts = {
        fact.section: fact
        for fact in _cached_cited_source_body_chapter_facts(
            cited_id=cited_id,
            source_bytes=source_bytes,
        )
    }

    def _has_parent_migration_witness(
        *,
        target_part: str,
        target_chapter: str,
        body_part: str,
        body_chapter: str,
    ) -> bool:
        if target_part == body_part and target_chapter == body_chapter:
            return True
        part_witness = target_part == body_part
        chapter_witness = target_chapter == body_chapter
        for operation in legal_ops:
            if operation.action is not StructuralAction.RENUMBER or operation.destination is None:
                continue
            target_kinds = tuple(kind for kind, _label in operation.target.path)
            destination_kinds = tuple(kind for kind, _label in operation.destination.path)
            target_values = {kind: _norm_num_token(label) for kind, label in operation.target.path}
            destination_values = {
                kind: _norm_num_token(label)
                for kind, label in operation.destination.path
            }
            if target_kinds == ("part",) and destination_kinds == ("part",):
                part_witness = part_witness or (
                    target_values.get("part") == target_part
                    and destination_values.get("part") == body_part
                )
            elif target_kinds == ("part", "chapter") and destination_kinds in {
                ("chapter",),
                ("part", "chapter"),
            }:
                chapter_witness = chapter_witness or (
                    target_values.get("part") == target_part
                    and target_values.get("chapter") == target_chapter
                    and destination_values.get("chapter") == body_chapter
                    and (
                        destination_values.get("part") in {None, body_part}
                    )
                )
        return part_witness and chapter_witness

    projected: dict[str, tuple[str | None, str | None]] = {}
    for section in sorted(destination_parents):
        if section in blocked:
            continue
        fact = body_facts.get(section)
        if fact is None or fact.part is None or not fact.chapter:
            continue
        target_part, target_chapter = destination_parents[section]
        source_part, source_chapter, source_section = destination_sources[section]
        # A detached body fact can describe where a destination would appear,
        # but it cannot prove that the renumber source exists in this live
        # pre-state.  Require one exact source path under the typed target
        # parent before allowing this projection to answer a query.  In
        # particular, do not let a broad source-body scan manufacture a
        # destination for a section that the incumbent replay would reject or
        # place elsewhere; decline and preserve the recursive compiler's
        # witness path instead.
        source_paths = section_paths_for_label(
            master.provision_index,
            source_section,
            target_part=source_part,
        )
        source_paths = tuple(
            path
            for path in source_paths
            if sum(1 for kind, _label in path if kind == "part") == 1
            and sum(1 for kind, _label in path if kind == "chapter") == 1
            and any(
                kind == "part" and _norm_num_token(label) == source_part
                for kind, label in path
            )
            and any(
                kind == "chapter" and _norm_num_token(label) == source_chapter
                for kind, label in path
            )
        )
        if len(source_paths) != 1:
            continue
        if not _has_parent_migration_witness(
            target_part=target_part,
            target_chapter=target_chapter,
            body_part=fact.part,
            body_chapter=fact.chapter,
        ):
            continue
        paths = section_paths_for_label(
            master.provision_index,
            section,
            target_part=fact.part,
        )
        paths = tuple(
            path
            for path in paths
            if sum(1 for kind, _label in path if kind == "chapter") == 1
            and any(
                kind == "chapter" and _norm_num_token(label) == fact.chapter
                for kind, label in path
            )
        )
        if len(paths) != 1:
            continue
        projected[section] = (fact.part, fact.chapter)
    # Preserve the exact-subject receipt contract: a partial destination map
    # may not masquerade as a complete answer for a larger parent request.
    # Any missing requested label stays on the incumbent recursive compiler.
    if set(projected) != required:
        return None
    return projected


def _cited_scope_artifact_projection(
    *,
    cited_id: str,
    source_bytes: bytes,
    parse_result: "ClauseParseResult",
    master: "ReplayState",
    legal_ops: Sequence[LegalOperation] | None = None,
    parent_id: str = "",
    parse_totality_policy_key: str = "off",
    required_sections: Sequence[str] | None = None,
    topology_digest: CitedScopeTopologyDigest | None = None,
) -> dict[str, tuple[str | None, str | None]] | None:
    """Project the narrow cited-scope artifact against one live topology.

    This is intentionally separate from the direct explicit-scope projection:
    the artifact records every typed section operation, then the exact current
    provision index validates that all of them have one chapter path.  For a
    fallback/residual parse it is admitted only for an exact requested subject
    set; an open query still declines before building the artifact.  It declines
    shapes whose scope depends on container insertion, sibling ordering, or
    another full-compiler recovery rule.  The caller retains the incumbent
    recursive compiler on every decline.
    """

    if parse_result.parse_error is not None:
        return None
    if (
        (parse_result.used_legacy_fallback or parse_result.residuals)
        and required_sections is None
    ):
        # The exact-subject lane below is a typed, state-validated projection;
        # an open query may not turn a fallback/residual parse into a complete
        # cited-scope map.
        return None
    typed_legal_ops = (
        tuple(legal_ops)
        if legal_ops is not None
        else tuple(extract_johtolause_legal_ops_from_parse_result(parse_result))
    )
    body_chapter_scopes: dict[tuple[str, str | None], str] | None = None
    if any(
        _is_unscoped_whole_section_insert_legal_operation(legal_op)
        for legal_op in typed_legal_ops
    ):
        # Only compact unique chapter facts cross into the detached artifact;
        # the XML root and source model are never retained by the cache.
        body_chapter_facts = _cached_cited_source_body_chapter_facts(
            cited_id=cited_id,
            source_bytes=source_bytes,
        )
        body_chapters_by_section = {
            fact.section: fact.chapter for fact in body_chapter_facts
        }
        body_chapter_scopes = {}
        for legal_op in typed_legal_ops:
            if not _is_unscoped_whole_section_insert_legal_operation(legal_op):
                continue
            section_labels = tuple(
                label for kind, label in legal_op.target.path if kind == "section"
            )
            if len(section_labels) != 1:
                continue
            for section in _expand_section_range(section_labels[0]):
                section_norm = _norm_num_token(section)
                body_chapter = body_chapters_by_section.get(section_norm)
                if body_chapter is not None:
                    body_chapter_scopes[(section_norm, None)] = _norm_num_token(
                        body_chapter
                    )
    if body_chapter_scopes is not None:
        artifact = CitedVersionScopeArtifact.from_legal_operations(
            cited_id=cited_id,
            source_bytes=source_bytes,
            operations=typed_legal_ops,
            body_chapter_scopes=body_chapter_scopes,
        )
    else:
        artifact = _cached_cited_scope_source_artifact(
            cited_id=cited_id,
            source_bytes=source_bytes,
            operations=typed_legal_ops,
            parent_id=parent_id,
            parse_totality_policy_key=parse_totality_policy_key,
        )
    source_account: CitedScopeSourceAccount | None = None
    source_account_residual: CitedScopeSourceAccountResidual | None = None
    if (
        _CITED_SCOPE_QUERY_PRODUCTS.get() is not None
        or _CITED_SCOPE_QUERY_PRODUCT_CACHE.get() is not None
    ):
        # Account construction is a qualification aid only.  A malformed or
        # not-yet-projectable diagnostic shape declines the detached account;
        # it must never change the incumbent scope result or replay path.
        try:
            source_account = _cited_scope_source_account(
                source_bytes=source_bytes,
                parse_result=parse_result,
                legal_ops=typed_legal_ops,
            )
        except (TypeError, ValueError) as error:
            source_account_residual = CitedScopeSourceAccountResidual.from_error(
                source_bytes=source_bytes,
                reason_code="FI_CITED_SCOPE_SOURCE_ACCOUNT_PROJECTION_DECLINED",
                error=error,
            )
    projection = project_cited_scope_artifact(
        artifact,
        provision_index=master.provision_index,
        topology_digest=topology_digest,
    )

    def _capture_query_product(
        query_batch: CitedScopeQueryBatch,
    ) -> None:
        products_out = _CITED_SCOPE_QUERY_PRODUCTS.get()
        product_cache = _CITED_SCOPE_QUERY_PRODUCT_CACHE.get()
        if products_out is None and product_cache is None:
            return
        product = CitedScopeQueryProduct(
            artifact=artifact,
            projection=projection,
            query_batch=query_batch,
            source_account=source_account,
            source_account_residual=source_account_residual,
        )
        if products_out is not None:
            products_out.append(product)
        cache_eligible = (
            product_cache is not None
            and source_account is not None
            and source_account.complete
            and projection.status == "complete"
            and query_batch.all_resolved
        )
        if cache_eligible and required_sections is not None:
            # ``put`` is intentionally fail-closed for incomplete source
            # accounts/residuals.  Do not turn a qualification-only product
            # into a serving entry; the capture list above still preserves it
            # for the evidence lane.
            product_cache.put(
                parent_id=parent_id,
                parse_totality_policy_key=parse_totality_policy_key,
                required_sections=tuple(
                    _norm_num_token(section) for section in required_sections
                ),
                product=product,
            )
        elif cache_eligible:
            product_cache.put(
                parent_id=parent_id,
                parse_totality_policy_key=parse_totality_policy_key,
                required_sections=None,
                product=product,
            )

    if projection.status == "declined":
        # A declined projection normally has no admission path.  The opt-in
        # shadow still gets a complete subject receipt when the caller supplied
        # exact subjects (or the artifact itself retained facts/residuals), so
        # the residual lane is not invisible merely because no map was returned.
        products_out = _CITED_SCOPE_QUERY_PRODUCTS.get()
        if products_out is not None:
            requested_for_capture = (
                tuple(required_sections)
                if required_sections is not None
                else tuple(
                    sorted(
                        {
                            fact.section
                            for fact in artifact.facts
                        }.union(projection.unresolved_sections)
                    )
                )
            )
            if requested_for_capture:
                _capture_query_product(
                    CitedScopeQueryBatch.from_projection(
                        artifact,
                        projection,
                        requested_for_capture,
                    )
                )
        return None
    # Rule id: perf.fi.cited_scope.complete_query_receipt.v1.  A complete
    # source artifact is not automatically a proof for every subject a
    # caller asks about: a complete artifact may simply have no fact for one
    # requested section.  Build the typed coverage receipt for exact-query
    # callers before admitting either complete or partial projections.  Any
    # missing/blocked subject stays on the incumbent recursive compiler.
    if projection.status == "complete":
        if required_sections is None:
            complete_batch = CitedScopeQueryBatch.from_projection(
                artifact,
                projection,
                tuple(sorted(projection.scope_map)),
            )
            _capture_query_product(complete_batch)
            if not complete_batch.all_resolved:
                return None
            return projection.scope_map
        complete_query_batch = CitedScopeQueryBatch.from_projection(
            artifact,
            projection,
            required_sections,
        )
        _capture_query_product(complete_query_batch)
        if not complete_query_batch.all_resolved:
            return None
        return projection.scope_map
    # A partial artifact is useful only when every exact subject requested by
    # the caller is proven and none is in the residual lane.  Callers that do
    # not identify their subjects remain on the incumbent recursive compiler;
    # this prevents an incomplete map from silently becoming a negative fact.
    if required_sections is None:
        return None
    # Rule id: perf.fi.cited_scope.partial_topology_homogeneous.v1.  A topology
    # residual on a source-complete artifact is admissible only
    # when every fact has one dependence class.  Mixed source-body and
    # state-bound facts can carry a second normalization (for example, a
    # parent part inferred by the recursive compiler) even when each surviving
    # section has one live path.  Keep that mixed envelope on the reference
    # compiler; this named proof boundary is deliberately conservative.
    if artifact.complete and len({fact.dependence for fact in artifact.facts}) > 1:
        return None
    query_batch = CitedScopeQueryBatch.from_projection(
        artifact,
        projection,
        required_sections,
    )
    _capture_query_product(query_batch)
    if not query_batch.all_resolved:
        return None
    return projection.scope_map


def _cited_scope_query_topology_digest(
    *,
    master: "ReplayState",
    topology_cache: _CitedScopeTopologyCache | None,
) -> CitedScopeTopologyDigest:
    """Build the current topology proof used by query-product admission."""

    if topology_cache is not None:
        return topology_cache.topology_digest_for(master)
    return CitedScopeTopologyDigest(
        digest=cited_scope_topology_digest(master.provision_index),
        provision_index_identity=id(master.provision_index),
    )


def _admit_cited_scope_query_product(
    *,
    product: CitedScopeQueryProduct,
    cited_id: str,
    master: "ReplayState",
    topology_digest: CitedScopeTopologyDigest,
    required_sections: tuple[str, ...] | None,
) -> _CitedScopeMap | None:
    """Revalidate one cached product against the exact current live index.

    The product is evidence, not authority.  Admission re-runs the typed
    artifact projection and rebuilds the exact subject receipt; any mismatch
    declines to the incumbent recursive compiler.  Only complete, all-
    resolved products with a complete source account are eligible, so serving
    cannot hide parser/lowering residuals from a prior qualification run.
    """

    if type(product) is not CitedScopeQueryProduct:
        raise TypeError("cited scope query admission requires an exact product")
    if product.artifact.cited_id != cited_id:
        return None
    if product.source_account is None or not product.source_account.complete:
        return None
    if product.source_account_residual is not None:
        return None
    if product.projection.status != "complete":
        return None
    certificate = product.query_batch.dependency_certificate
    if certificate is None or certificate.topology_digest != topology_digest.digest:
        return None
    requested = tuple(row.section for row in product.query_batch.rows)
    if required_sections is not None and requested != required_sections:
        return None
    try:
        projection = project_cited_scope_artifact(
            product.artifact,
            provision_index=master.provision_index,
            topology_digest=topology_digest,
        )
        query_batch = CitedScopeQueryBatch.from_projection(
            product.artifact,
            projection,
            requested,
        )
    except (TypeError, ValueError):
        return None
    if projection != product.projection or query_batch != product.query_batch:
        return None
    if not query_batch.all_resolved:
        return None
    return query_batch.scope_map


def _cached_cited_scope_source_artifact(
    *,
    cited_id: str,
    source_bytes: bytes,
    operations: Sequence[LegalOperation],
    parent_id: str,
    parse_totality_policy_key: str,
) -> CitedVersionScopeArtifact:
    """Reuse only the detached source-explicit product across live states.

    The key contains source content and parser/evidence context, never a live
    IR root.  The returned artifact carries typed facts only; every caller
    still runs ``project_cited_scope_artifact`` against its exact current
    topology before any scope map is used.
    """

    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    key = _CitedScopeSourceArtifactCacheKey(
        parent_id=parent_id,
        cited_id=cited_id,
        source_sha256=source_sha256,
        parse_totality_policy_key=parse_totality_policy_key,
    )
    cached = _cited_scope_source_artifact_cache.get(key)
    if cached is not None:
        _cited_scope_source_artifact_cache.move_to_end(key)
        return cached
    artifact = CitedVersionScopeArtifact.from_legal_operations(
        cited_id=cited_id,
        source_bytes=source_bytes,
        operations=operations,
    )
    _cited_scope_source_artifact_cache[key] = artifact
    _cited_scope_source_artifact_cache.move_to_end(key)
    while len(_cited_scope_source_artifact_cache) > _CITED_SCOPE_CACHE_MAX:
        _cited_scope_source_artifact_cache.popitem(last=False)
    return artifact


def _is_unscoped_whole_section_insert_legal_operation(
    operation: LegalOperation,
) -> bool:
    """Recognize the exact typed shape eligible for source-body scope facts.

    This is a structural prefilter over parser-owned addresses.  It does not
    authorize a scope; :class:`CitedVersionScopeArtifact` validates the body
    witness and the live topology before returning a projection.
    """

    if (
        operation.action is not StructuralAction.INSERT
        or operation.target.special is not None
    ):
        return False
    by_kind: dict[str, list[str]] = {}
    for kind, label in operation.target.path:
        by_kind.setdefault(kind, []).append(label)
    return (
        len(by_kind["section"] if "section" in by_kind else ()) == 1
        and not by_kind.get("chapter")
        and not by_kind.get("part")
        and not set(by_kind).difference({"section"})
    )


_CITED_VERSION_SCOPE_TAG = "chapter_scope_from_cited_version_binding"
_CITED_VERSION_PART_ROOT_SCOPE_TAG = "chapter_scope_from_cited_version_part_root"


def _cited_scope_proves_part_root(
    *,
    source_model: "AmendmentSourceModel | None",
    section_norm: str,
    target_part: str | None,
) -> bool:
    """Return True only when the cited source body directly roots the section."""
    if source_model is None or not target_part:
        return False
    scope = source_model.body_section_wrapper_scope(
        section_norm,
        target_part=target_part,
        target_chapter=None,
    )
    if scope is None or scope[1] is not None or not scope[0]:
        return False
    return _norm_num_token(scope[0]) == _norm_num_token(target_part)


def _record_cited_section_scope(
    section_scopes: dict[str, tuple[str | None, str | None]],
    section_norm: str,
    scope: tuple[str | None, str | None],
) -> bool:
    """Record one cited scope, refusing conflicting observations."""
    previous = section_scopes.get(section_norm)
    if previous is not None and previous != scope:
        return False
    section_scopes[section_norm] = scope
    return True


def _compiled_cited_section_scopes(
    *,
    cited_id: str,
    amendment_id: str,
    parent_id: str,
    master: "ReplayState",
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
    required_sections: Sequence[str] | None = None,
) -> dict[str, tuple[str | None, str | None]]:
    reference_only = _CITED_SCOPE_REFERENCE_ONLY.get()
    if not cited_id or cited_id == amendment_id:
        return {}
    required_sections_key = (
        None
        if required_sections is None
        else tuple(sorted({_norm_num_token(section) for section in required_sections}))
    )
    cache_key = _CitedScopeCacheKey(
        parent_id=parent_id,
        cited_id=cited_id,
        master_identity=id(master.ir),
        parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
        required_sections=required_sections_key,
    )
    if not reference_only:
        cached = _cited_scope_cache.get(cache_key)
        if cached is not None:
            _cited_scope_cache.move_to_end(cache_key)
            return cached

    # The recursive compiler's result is independent of ``required_sections``:
    # that argument only gates the partial source-artifact projection above.
    # A replay wave can ask for different exact subjects from the same cited
    # amendment and immutable master snapshot; without this second lookup each
    # request repeats the full state-sensitive compiler even though the final
    # section-scope map is identical.  Keep the full result under a distinct
    # key so a subject-scoped partial artifact can never masquerade as a
    # complete recursive result.  This remains a bounded, amendment-local
    # acceleration fact and carries no replay authority.
    recursive_cache_key = _CitedScopeCacheKey(
        parent_id=parent_id,
        cited_id=cited_id,
        master_identity=id(master.ir),
        parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
        required_sections=None,
    )
    if not reference_only and required_sections_key is not None:
        cached = _cited_scope_cache.get(recursive_cache_key)
        if cached is not None:
            _cited_scope_cache.move_to_end(recursive_cache_key)
            _store_cited_scope_cache(cache_key, cached)
            return cached
    topology_cache = None if reference_only else _CITED_SCOPE_TOPOLOGY_SCOPE.get()
    topology_key: _CitedScopeTopologyCacheKey | None = None

    cs = get_corpus()
    xml_bytes = cs.read_source(cited_id)
    if xml_bytes is None:
        if not reference_only:
            _store_cited_scope_cache(cache_key, {})
        return {}

    # Explicit incremental qualification lane: a detached query product may
    # skip source parsing only after the current source digest and complete
    # live-topology digest identify the exact cached entry.  Admission still
    # re-projects the artifact and reconstructs its conservation receipt; a
    # miss or any typed mismatch falls through to the incumbent compiler.
    query_product_cache = (
        None if reference_only else _CITED_SCOPE_QUERY_PRODUCT_CACHE.get()
    )
    if query_product_cache is not None and query_product_cache.entries:
        current_topology_digest = _cited_scope_query_topology_digest(
            master=master,
            topology_cache=topology_cache,
        )
        cached_product = query_product_cache.get(
            parent_id=parent_id,
            cited_id=cited_id,
            source_sha256=f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}",
            topology_digest=current_topology_digest.digest,
            parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
            required_sections=required_sections_key,
        )
        if cached_product is not None:
            admitted_scopes = _admit_cited_scope_query_product(
                product=cached_product,
                cited_id=cited_id,
                master=master,
                topology_digest=current_topology_digest,
                required_sections=required_sections_key,
            )
            if admitted_scopes is not None:
                _store_cited_scope_cache(cache_key, admitted_scopes)
                return admitted_scopes

    cited_johto = _normalize_fi_parse_text(get_johtolause(xml_bytes))
    cited_parse_result = _cached_cited_parse_result(
        cited_id,
        parent_id or cited_id,
        cited_johto,
        parse_totality_policy,
    )
    typed_legal_product: _LegalOperationProduct | None = None
    if (
        cited_parse_result.parse_error is None
        and not cited_parse_result.used_legacy_fallback
        and not cited_parse_result.residuals
    ):
        lowering_diagnostics: list[ClauseAstLoweringDiagnostic] = []
        typed_legal_product = _LegalOperationProduct(
            operations=tuple(
                extract_johtolause_legal_ops_from_parse_result(
                    cited_parse_result,
                    diagnostics_out=lowering_diagnostics,
                )
            ),
            lowering_diagnostics=tuple(lowering_diagnostics),
        )
    if not reference_only:
        direct_scopes = _direct_cited_section_scopes_from_parse_result(
            cited_parse_result,
            legal_ops=(
                typed_legal_product.operations
                if typed_legal_product is not None
                else None
            ),
            master=master,
            required_sections=required_sections,
        )
        if direct_scopes is not None:
            _store_cited_scope_cache(cache_key, direct_scopes)
            return direct_scopes
        artifact_topology_digest = (
            topology_cache.topology_digest_for(master)
            if topology_cache is not None
            else None
        )
        artifact_scopes = _cited_scope_artifact_projection(
            cited_id=cited_id,
            source_bytes=xml_bytes,
            parse_result=cited_parse_result,
            master=master,
            legal_ops=(
                typed_legal_product.operations
                if typed_legal_product is not None
                else None
            ),
            parent_id=parent_id,
            parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
            required_sections=required_sections,
            topology_digest=artifact_topology_digest,
        )
        if artifact_scopes is not None:
            _store_cited_scope_cache(cache_key, artifact_scopes)
            return artifact_scopes

    # Rule id: perf.fi.cited_scope.renumber_destination_body_projection.v1.
    # A broad cited amendment can make the recursive compiler costly even
    # when the parent asks only for a destination label whose typed renumber
    # and detached source-body path already prove the chapter/part.  Keep this
    # projection after the existing artifact lane so every unsupported or
    # ambiguous shape still reaches the incumbent compiler unchanged.
    if not reference_only:
        destination_scopes = _renumber_destination_cited_section_scopes(
            cited_id=cited_id,
            source_bytes=xml_bytes,
            legal_ops=(
                typed_legal_product.operations
                if typed_legal_product is not None
                else ()
            ),
            master=master,
            required_sections=required_sections,
        )
        if destination_scopes is not None:
            _store_cited_scope_cache(cache_key, destination_scopes)
            return destination_scopes

    # Direct and detached-artifact projections above either own the answer or
    # decline without consulting the live topology cache.  Only the recursive
    # fallback needs the exact topology key; deferring this construction avoids
    # walking every cited query that exits through those cheaper typed lanes.
    if topology_cache is not None:
        topology_key = _CitedScopeTopologyCacheKey(
            parent_id=parent_id,
            cited_id=cited_id,
            topology=topology_cache.topology_for(master),
            parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
            required_sections=required_sections_key,
        )
        cached = topology_cache.get(topology_key)
        if cached is not None:
            _store_cited_scope_cache(cache_key, cached)
            return cached
    cited_tree = parse_corpus_xml(xml_bytes)
    cited_title = _tree_title(cited_tree)
    # Build the call-local source-model waist before preflight so any typed
    # normalization product it emits is bound to the exact model consumed by
    # the recursive compiler below.  The model is never retained by a cache.
    from lawvm.finland.source_model import AmendmentSourceModel

    # Rule id: FI_CITED_SCOPE_SOURCE_DIGEST_CACHE_RULE_ID. The model is
    # call-local, but the exact corpus bytes are already in hand.
    # Bind them so its detached wrapper projection can use the bounded
    # content-addressed cache.  The bytes are the source witness for this
    # parsed tree, never a semantic fallback or replay authority.
    cited_source_model = AmendmentSourceModel.from_tree(
        cited_tree,
        source_bytes=xml_bytes,
    )
    normalized_legal_operations: list[_CitedScopeNormalizedOperationProduct] = []
    preflight_candidate = True
    if not reference_only:
        preflight_candidate = _cited_scope_preflight_has_candidate(
            cited_parse_result=cited_parse_result,
            cited_johto=cited_johto,
            cited_tree=cited_tree,
            master=master,
            legal_ops=(
                typed_legal_product.operations
                if typed_legal_product is not None
                else None
            ),
            source_model=cited_source_model,
            normalized_legal_operations_out=normalized_legal_operations,
        )
    if not preflight_candidate:
        if not reference_only:
            _store_cited_scope_cache(cache_key, {})
        if topology_cache is not None and topology_key is not None:
            topology_cache.put(topology_key, {})
        return {}
    # The cited operation is compiled through the ordinary FI frontend.  Give
    # it the exact read-only source-model and normalized-operation waists from
    # preflight; both are call-local and never retained by either cited-scope
    # cache.
    depth_token = _CITED_SCOPE_COMPILATION_DEPTH.set(
        _CITED_SCOPE_COMPILATION_DEPTH.get() + 1
    )
    try:
        cited_phase = normalize_and_compile_ops(
            johto=cited_johto,
            muutos_tree=cited_tree,
            master=master,
            base_ir=None,
            amendment_id=cited_id,
            source_title=cited_title,
            used_preamble_body_fallback=False,
            parent_id=parent_id,
            strict_profile=None,
            parse_result=cited_parse_result,
            parse_totality_policy=parse_totality_policy,
            source_model=cited_source_model,
            precomputed_normalized_legal_operations=(
                normalized_legal_operations[0]
                if normalized_legal_operations
                else None
            ),
            precomputed_legal_operation_product=typed_legal_product,
        )
    finally:
        _CITED_SCOPE_COMPILATION_DEPTH.reset(depth_token)
    section_scopes: dict[str, tuple[str | None, str | None]] = {}
    for cited_op in cited_phase.output:
        cited_target = _frontend_target_view(cited_op.target_selector)
        if cited_target.target_unit_kind != "section" or not cited_target.target_section:
            continue
        if not cited_target.target_chapter and not cited_target.target_part:
            continue
        section_norm = _norm_num_token(cited_target.target_section)
        if cited_target.target_chapter is None and not _cited_scope_proves_part_root(
            source_model=cited_source_model,
            section_norm=section_norm,
            target_part=cited_target.target_part,
        ):
            continue
        if not _record_cited_section_scope(
            section_scopes,
            section_norm,
            (cited_target.target_part, cited_target.target_chapter),
        ):
            return {}

    # A cited amendment may introduce a whole chapter as one typed container
    # operation.  Its nested section payload is therefore not itself an
    # AmendmentOp, but the source-body inventory still owns the exact
    # section→chapter witness.  Preserve only uniquely observed body scopes;
    # do not let a mixed/duplicated wrapper manufacture a cited-version target.
    # The container must itself be an INSERT op: ordinary source-body wrappers
    # are context, not authority for every section they happen to contain.
    # This is comparison/lowering evidence attached to the existing cited
    # TargetVersionDependency, never a raw-text late fallback.
    inserted_chapter_scopes = {
        (
            _norm_num_token(_frontend_target_view(cited_op.target_selector).target_part)
            if _frontend_target_view(cited_op.target_selector).target_part
            else None,
            _norm_num_token(_frontend_target_view(cited_op.target_selector).target_section),
        )
        for cited_op in cited_phase.output
        if (
            cited_op.op_type is OpType.INSERT
            and _frontend_target_view(cited_op.target_selector).target_unit_kind == "chapter"
            and _frontend_target_view(cited_op.target_selector).target_section
        )
    }
    if inserted_chapter_scopes:
        body_scopes: dict[str, set[tuple[str | None, str | None]]] = {}
        for body_unit in cited_source_model.observed_body_inventory():
            if body_unit.kind != "section" or not body_unit.chapter_label:
                continue
            section_norm = _norm_num_token(body_unit.label)
            chapter_norm = _norm_num_token(body_unit.chapter_label)
            if not section_norm or not chapter_norm:
                continue
            part_norm = _norm_num_token(body_unit.part_label) if body_unit.part_label else None
            if (part_norm, chapter_norm) not in inserted_chapter_scopes:
                continue
            body_scopes.setdefault(section_norm, set()).add((part_norm, chapter_norm))
        for section_norm, candidates in body_scopes.items():
            if len(candidates) == 1:
                if not _record_cited_section_scope(
                    section_scopes,
                    section_norm,
                    next(iter(candidates)),
                ):
                    return {}

    # Observation-only compiler restructure seam.  The recursive result is
    # still the incumbent authority; this detached account records exactly
    # which source/state/policy/request/operation inputs fed it.  A missing
    # operation id remains visible as ``operation_identity_status=incomplete``
    # rather than being replaced by a positional identity.
    state_read_accounts = _CITED_SCOPE_STATE_READ_ACCOUNTS.get()
    if state_read_accounts is not None:
        operation_pairs = tuple(
            (cited_op.op_id, cited_op.op_type.value)
            for cited_op in cited_phase.output
            if cited_op.op_id
        )
        parser_lane = cited_parse_result.parser_lane
        fallback_family: FallbackFamily
        if cited_parse_result.parse_error is not None:
            fallback_family = "parse_error"
        elif cited_parse_result.used_legacy_fallback:
            fallback_family = "legacy_parser"
        elif cited_parse_result.residuals:
            fallback_family = "parse_residual"
        else:
            fallback_family = "typed_recursive_compiler"
        if topology_cache is not None:
            topology_root = topology_cache.topology_digest_for(master).digest
        else:
            topology_root = cited_scope_topology_digest(master.provision_index)
        state_read_accounts.append(
            CitedScopeStateReadAccount.from_observation(
                parent_id=parent_id,
                cited_id=cited_id,
                source_bytes=xml_bytes,
                state_root=f"sha256:{structural_subtree_hash(master.ir)}",
                topology_root=f"sha256:{topology_root}",
                parse_totality_policy_key=parse_totality_policy.cache_key_fragment(),
                requested_sections=required_sections_key,
                resolved_sections=tuple(
                    sorted(
                        set(section_scopes)
                        if required_sections_key is None
                        else set(section_scopes).intersection(required_sections_key)
                    )
                ),
                operation_count=len(cited_phase.output),
                operation_ids=tuple(pair[0] for pair in operation_pairs),
                operation_actions=tuple(pair[1] for pair in operation_pairs),
                parser_lane=parser_lane,
                fallback_family=fallback_family,
                read_domains=(
                    "live_topology",
                    "recursive_compiler",
                    "source_bytes",
                    "source_model",
                    "source_parser",
                    "typed_operations",
                ),
                result_scope_map=section_scopes,
            )
        )
    # Store the complete recursive map under its subject-independent key first;
    # callers with a narrower requested set receive a bounded alias below.
    if not reference_only:
        _store_cited_scope_cache(recursive_cache_key, section_scopes)
        if cache_key != recursive_cache_key:
            _store_cited_scope_cache(cache_key, section_scopes)
    if topology_cache is not None and topology_key is not None:
        topology_cache.put(
            _CitedScopeTopologyCacheKey(
                parent_id=topology_key.parent_id,
                cited_id=topology_key.cited_id,
                topology=topology_key.topology,
                parse_totality_policy_key=topology_key.parse_totality_policy_key,
                required_sections=None,
            ),
            section_scopes,
        )
        if topology_key.required_sections is not None:
            topology_cache.put(topology_key, section_scopes)
    return section_scopes


def _store_cited_scope_cache(
    cache_key: _CitedScopeCacheKey,
    section_scopes: _CitedScopeMap,
) -> None:
    """Store one cited-scope map without unbounded process-lifetime growth."""

    _cited_scope_cache[cache_key] = section_scopes
    _cited_scope_cache.move_to_end(cache_key)
    while len(_cited_scope_cache) > _CITED_SCOPE_CACHE_MAX:
        _cited_scope_cache.popitem(last=False)


def clear_cited_scope_caches() -> None:
    """Release maps tied to the current live replay snapshot.

    The key contains ``id(master.ir)`` because a cited amendment's inferred
    scope is valid only for that snapshot.  The value is small and does not
    retain the tree, but a process-wide cache with an object-id key can still
    return a stale map after object-id reuse and accumulates one entry per
    amended snapshot.  Keep the reusable cited effective-date and parse
    caches separate; this one is cleared at the amendment boundary.
    """

    _cited_scope_cache.clear()


def _cited_repealed_section_scope_for_replacement(
    *,
    johto: str,
    section_norm: str,
    amendment_id: str,
    parent_id: str,
    master: "ReplayState",
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
) -> tuple[str | None, str | None] | None:
    normalized = _normalize_fi_parse_text(johto)
    if not normalized or "kumot" not in normalized or "tilalle" not in normalized:
        return None
    # lawvm-regex: owning_parser substring-guarded (kumot/tilalle) single-pass reinstatement recognizer over the FI-owned normalized johto; not a cross-plane raw_text read
    for match in _CITED_REPEALED_SECTION_REPLACEMENT_RE.finditer(normalized):
        if _reinstatement_match_has_local_chapter_insert_scope(normalized, match.start()):
            continue
        reinstated_sections = _matching_reinstatement_lists(
            match.group("old"),
            match.group("new"),
        )
        if section_norm not in reinstated_sections:
            continue
        cited_id = f"{match.group('year')}/{int(match.group('num'))}"
        scoped_target = _compiled_cited_section_scopes(
            cited_id=cited_id,
            amendment_id=amendment_id,
            parent_id=parent_id,
            master=master,
            parse_totality_policy=parse_totality_policy,
            required_sections=(section_norm,),
        ).get(section_norm)
        if scoped_target is not None and scoped_target[1] is not None:
            return scoped_target
    return None


def _lift_explicit_scopes_from_cited_version_ops(
    ops: list[AmendmentOp],
    *,
    master: "ReplayState",
    amendment_id: str,
    parent_id: str,
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
) -> list[AmendmentOp]:
    """Lift explicit chapter/part scope from cited amendment-owned section ops.

    This is the narrow Finland-local bridge for clauses like
    ``30 b § laissa 575/2018``: if the cited amendment itself compiles a unique
    explicit chapter/part scope for that section, carry the same scope onto the
    current root-only op instead of resolving against the stale root lineage.
    """
    # A cited-scope compilation is already an observation of one exact
    # historical master.  Recursing the same scope lift through a cited
    # version's own selectors adds no direct section-scope facts at the parent
    # waist, but repeats the full state-sensitive compiler for every nested
    # citation.  Preserve the outer (depth 1) lift and stop only at depth 2+;
    # this is output-neutral on the real 1961/395, 2017/320, and 1734/4-000
    # witnesses (tree hashes, findings, and receipts are byte-identical).
    if _CITED_SCOPE_COMPILATION_DEPTH.get() >= 2:
        return ops

    def _may_replace_existing_scope(op: AmendmentOp) -> bool:
        """Return whether the cited-version witness may replace this scope.

        The cited amendment is an explicit source witness, but it must not
        overwrite a scope that the current clause already owns explicitly.
        A live/base-unique chapter is only an inferred recovery and remains
        replaceable: the cited version is the stronger exact-subject binding
        for clauses such as ``8 § sellaisena kuin ... 1156/2017``.
        """
        current = projection_scope_confidence_for_op(op)
        if current is None:
            # A populated chapter/part without a typed witness is not safe to
            # reinterpret here.  A part-only selector is still incomplete,
            # though: the cited version may be the first typed evidence that
            # supplies its enclosing chapter.
            return _frontend_target_view(op.target_selector).target_chapter is None
        return current.confidence is ScopeResolutionConfidence.INFERRED

    required_sections_by_cited_id: dict[str, set[str]] = {}
    for op in ops:
        if (
            op.target_version_statute_id
            and _frontend_target_view(op.target_selector).target_unit_kind == "section"
            and _frontend_target_view(op.target_selector).target_section
            and _may_replace_existing_scope(op)
        ):
            required_sections_by_cited_id.setdefault(
                str(op.target_version_statute_id),
                set(),
            ).add(_norm_num_token(_frontend_target_view(op.target_selector).target_section))
    relevant_cited_ids = sorted(required_sections_by_cited_id)
    if not relevant_cited_ids:
        return ops

    cited_scope_map: dict[str, dict[str, tuple[str | None, str | None]]] = {}
    for cited_id in relevant_cited_ids:
        cited_scopes = _compiled_cited_section_scopes(
            cited_id=cited_id,
            amendment_id=amendment_id,
            parent_id=parent_id,
            master=master,
            parse_totality_policy=parse_totality_policy,
            required_sections=tuple(sorted(required_sections_by_cited_id[cited_id])),
        )
        if cited_scopes:
            cited_scope_map[cited_id] = cited_scopes

    if not cited_scope_map:
        return ops

    patched: list[AmendmentOp] = []
    for op in ops:
        cited_id = str(op.target_version_statute_id or "")
        target_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
        scoped_target = (cited_scope_map[cited_id] if cited_id in cited_scope_map else {}).get(target_norm)
        if (
            not cited_id
            or not target_norm
            or _frontend_target_view(op.target_selector).target_unit_kind != "section"
            or not _may_replace_existing_scope(op)
            or scoped_target is None
        ):
            patched.append(op)
            continue
        target_part, target_chapter = scoped_target
        if target_chapter is not None and master.find_section_path(
            target_norm,
            target_chapter,
            target_part,
        ) is None and master.find_section_path(target_norm, None, _frontend_target_view(op.target_selector).target_part) is not None:
            patched.append(op)
            continue
        # If the cited body confirms the same chapter, do not widen or
        # re-key an existing inferred target merely because its source-body
        # carrier also carries a part label.  The cited-version lift is for a
        # stronger cross-chapter binding; same-chapter transport remains
        # owned by the current target resolver.
        if (
            target_chapter is not None
            and _frontend_target_view(op.target_selector).target_chapter is not None
            and _norm_num_token(target_chapter)
            == _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)
        ):
            patched.append(op)
            continue
        scope_tag = (
            _CITED_VERSION_PART_ROOT_SCOPE_TAG
            if target_chapter is None
            else _CITED_VERSION_SCOPE_TAG
        )
        cited_scope = ScopeConfidence(
            tag=scope_tag,
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter=target_chapter,
        )
        patched.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_part=target_part,
                    target_chapter=target_chapter,
                ),
                scope_confidence=cited_scope,
                scope_provenance_tags=tuple(
                    dict.fromkeys((*op.scope_provenance_tags, scope_tag))
                ),
                lo=(
                    lo_with_scope_confidence(
                        lo_with_added_scope_tag(
                            _lo_with_path_update(
                                op.lo,
                                part=target_part,
                                chapter=target_chapter,
                            ),
                            scope_tag,
                        ),
                        cited_scope,
                    )
                    if op.lo is not None
                    else op.lo
                ),
            )
        )
    return patched


def _retime_ops_from_cited_version_effective_dates(
    ops: list[AmendmentOp],
    *,
    findings_out: list[Finding] | None = None,
) -> list[AmendmentOp]:
    """Defer cited-version-targeted ops to the cited amendment's effective date.

    When a clause explicitly says a target is amended "sellaisena kuin ... laissa
    X/YYYY", the op belongs to that cited pending version family. If the cited
    amendment takes effect later than the current op's own effective date, defer
    the op to the cited amendment's effective date so the later version is not
    overwritten by an older phase ordering.
    """
    relevant_cited_ids = sorted(
        {str(op.target_version_statute_id or "") for op in ops if op.target_version_statute_id}
    )
    if not relevant_cited_ids:
        return ops

    cs = get_corpus()
    cited_effective_dates: dict[str, str] = {}
    for cited_id in relevant_cited_ids:
        if not cited_id:
            continue
        # Cache: avoid re-parsing cited amendment XML for effective dates
        cached_date = _cited_effective_date_cache.get(cited_id, "")
        if cached_date != "":
            _cited_effective_date_cache.move_to_end(cited_id)
            if cached_date is not None:
                cited_effective_dates[cited_id] = cached_date
            continue
        xml_bytes = cs.read_source(cited_id)
        if xml_bytes is None:
            _store_cited_effective_date_cache(cited_id, None)
            continue
        cited_tree = parse_corpus_xml(xml_bytes)
        cited_effective = _amendment_effective_date(cited_tree)
        if cited_effective is not None:
            cited_effective_dates[cited_id] = cited_effective.isoformat()
            _store_cited_effective_date_cache(cited_id, cited_effective.isoformat())
        else:
            _store_cited_effective_date_cache(cited_id, None)

    patched: list[AmendmentOp] = []
    for op in ops:
        cited_id = str(op.target_version_statute_id or "")
        lo = op.lo
        source = lo.source if (lo is not None and lo.source is not None) else None
        cited_effective_iso = cited_effective_dates.get(cited_id)
        if lo is None or source is None:
            patched.append(op)
            continue
        if (
            not cited_effective_iso
            or not source.effective
        ):
            dependency = lo.target_version_dependency
            if dependency is not None and findings_out is not None:
                findings_out.append(
                    Finding(
                        kind="ELAB.REJECTED_OPERATION",
                        role="observation",
                        stage="frontend_compile",
                        detail={
                            "message": (
                                "A cited-version selector's temporal relation "
                                "could not be proved. Its provenance is "
                                "preserved, but it was not promoted to a "
                                "same-moment execution dependency."
                            ),
                            "reason_code": (
                                "ELAB.TARGET_VERSION_SELECTOR_TEMPORAL_RELATION_UNRESOLVED"
                            ),
                            "candidate_statute_id": cited_id,
                            "description": op.description(),
                            "source_snippet": source.raw_text[:400],
                        },
                        source_statute=source.statute_id,
                        blocking=False,
                    )
                )
            if dependency is not None:
                patched.append(
                    _with_retimed_lo_if_derived_state_unchanged(
                        op,
                        dc_replace(lo, target_version_dependency=None),
                    )
                )
            else:
                patched.append(op)
            continue
        if cited_effective_iso > source.effective:
            temporal_tag = f"target_version_effective_from:{cited_id}"
            patched.append(
                _with_retimed_lo_if_derived_state_unchanged(
                    op,
                    dc_replace(
                        lo,
                        source=dc_replace(source, effective=cited_effective_iso),
                        provenance_tags=tuple(lo.provenance_tags) + (temporal_tag,),
                    ),
                    appended_provenance_tag=temporal_tag,
                ),
            )
            continue
        if cited_effective_iso < source.effective:
            patched.append(
                _with_retimed_lo_if_derived_state_unchanged(
                    op,
                    _with_target_version_dependency_if_changed(lo, None),
                )
            )
            continue
        patched.append(op)
    return patched


def _store_cited_effective_date_cache(cited_id: str, effective_date: str | None) -> None:
    """Store one cited effective date without unbounded run-level growth."""

    _cited_effective_date_cache[cited_id] = effective_date
    _cited_effective_date_cache.move_to_end(cited_id)
    while len(_cited_effective_date_cache) > _CITED_EFFECTIVE_DATE_CACHE_MAX:
        _cited_effective_date_cache.popitem(last=False)


def _body_chapter_scope_for_section_op(
    *,
    op: AmendmentOp,
    muutos_tree: "etree._Element",
    master: "ReplayState",
    johto: str = "",
    source_model: "AmendmentSourceModel | None" = None,
) -> str | None:
    """Infer a body chapter for a chapterless section op when the chapter already exists.

    This is the narrow compile-time bridge for amendments like 2013/393 where
    the amendment body places a new section inside an explicit chapter that is
    already part of the master statute. We only attach a chapter when the body
    chapter is unique for the section label and already exists in the master.
    """
    if _frontend_target_view(op.target_selector).target_unit_kind != "section" or not _frontend_target_view(op.target_selector).target_section:
        return None
    scope_witness = projection_scope_confidence(
        scope_confidence=op.scope_confidence,
        scope_provenance_tags=op.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
    )
    if _frontend_target_view(op.target_selector).target_chapter:
        if not (
            op.op_type == OpType.INSERT
            and _frontend_target_view(op.target_selector).target_paragraph is None
            and not _frontend_target_view(op.target_selector).target_item
            and not _frontend_target_view(op.target_selector).target_special
            and scope_witness is not None
            and scope_witness.source is ScopeResolutionSource.CARRY_FORWARD
        ):
            return None

    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    operation_scope_owned = False
    if source_model is not None:
        # In a paired expression the FI operation tree owns structural
        # containment.  A payload-language wrapper is only a prose lookup;
        # never let a Swedish chapter wrapper override an FI operation section
        # that is explicitly flat (or whose FI scope is ambiguous).
        operation_scope = source_model.operation_body_section_wrapper_scope(
            section_label,
            target_part=_frontend_target_view(op.target_selector).target_part,
        )
        if operation_scope is not None:
            operation_scope_owned = True
            chapter_label = operation_scope[1]
        else:
            chapter_label = source_model.unique_body_section_chapter(
                section_label,
                target_part=_frontend_target_view(op.target_selector).target_part,
            )
        if chapter_label is None:
            return None
    else:
        body = (
            muutos_tree
            if etree.QName(muutos_tree.tag).localname == "body"
            else muutos_tree.find(".//{*}body")
        )
        if body is None:
            return None

        def _part_label_for_element(el: etree._Element) -> str | None:
            parent = el.getparent()
            while parent is not None:
                if str(parent.tag).rsplit("}", 1)[-1] == "part":
                    part_num = parent.find("{*}num")
                    if part_num is None or not part_num.text:
                        return None
                    return _normalize_source_part_num(part_num.text) or None
                parent = parent.getparent()
            return None

        candidate_chapters: dict[str, etree._Element] = {}
        for sec in body.findall(".//{*}section"):
            num_el = sec.find("{*}num")
            if num_el is None or not num_el.text:
                continue
            sec_label = _normalize_source_section_num(num_el.text)
            if sec_label != section_label:
                continue
            if _frontend_target_view(op.target_selector).target_part:
                body_part = _part_label_for_element(sec)
                if body_part != _frontend_target_view(op.target_selector).target_part:
                    continue
            parent = sec.getparent()
            if parent is None or str(parent.tag).rsplit("}", 1)[-1] != "chapter":
                continue
            chapter_num = parent.find("{*}num")
            if chapter_num is None or not chapter_num.text:
                continue
            chapter_label = _norm_num_token(chapter_num.text).removesuffix("luku")
            if chapter_label:
                candidate_chapters.setdefault(chapter_label, parent)

        if len(candidate_chapters) != 1:
            return None

        chapter_label = next(iter(candidate_chapters))

    if _frontend_target_view(op.target_selector).target_chapter and chapter_label == _frontend_target_view(op.target_selector).target_chapter:
        return None
    if _body_chapter_scope_conflicts_with_unchaptered_live_target(
        op=op,
        master=master,
        source_model=source_model,
        chapter_label=chapter_label,
        johto=johto,
    ):
        return None
    if master.find_chapter(chapter_label) is None:
        # A uniquely scoped FI operation chapter is also the source witness
        # for a chapter shell that has not yet been materialized in the live
        # tree.  The apply precreate seam will place that shell through the
        # shared structural parent resolver before the section operation lands.
        if operation_scope_owned:
            return chapter_label
        if not (
            _frontend_target_view(op.target_selector).target_chapter
            and scope_witness is not None
            and scope_witness.source is ScopeResolutionSource.CARRY_FORWARD
            and _source_declares_chapter_heading_wave(muutos_tree=muutos_tree, johto=johto)
        ):
            return None

    return chapter_label


def _live_section_path_is_unchaptered(
    *,
    master: "ReplayState",
    section_norm: str,
    target_part: str | None,
) -> bool:
    live_path = master.find_section_path(section_norm, None, target_part)
    if live_path is None and target_part is not None:
        live_path = master.find_section_path(section_norm, None, None)
    if live_path is None or section_norm in master.duplicate_section_labels:
        return False
    return not any(kind == "chapter" for kind, _label in live_path)


def _body_chapter_scope_conflicts_with_unchaptered_live_target(
    *,
    op: AmendmentOp,
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None",
    chapter_label: str,
    johto: str,
) -> bool:
    """Reject stale source-body chapter wrappers over root-level live sections."""
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    if (
        _frontend_target_view(op.target_selector).target_paragraph is not None
        or _frontend_target_view(op.target_selector).target_item is not None
        or _frontend_target_view(op.target_selector).target_special is not None
        or _johtolause_explicitly_mentions_chaptered_section_target(
            johto,
            chapter_label,
            section_norm,
        )
    ):
        return False
    if (
        op.op_type in {OpType.REPLACE, OpType.REPEAL}
        and _live_section_path_is_unchaptered(
            master=master,
            section_norm=section_norm,
            target_part=_frontend_target_view(op.target_selector).target_part,
        )
    ):
        return True
    if source_model is None or not _is_whole_section_insert(op):
        return False
    suffix_match = _LETTER_SUFFIX_SECTION_RE.fullmatch(section_norm)
    if suffix_match is None:
        return False
    stem_norm = suffix_match.group("stem")
    if not _live_section_path_is_unchaptered(
        master=master,
        section_norm=stem_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        return False
    stem_body_scope = source_model.body_section_scope(stem_norm)
    if stem_body_scope is None:
        return False
    _stem_body_part, stem_body_chapter = stem_body_scope
    return stem_body_chapter == chapter_label


def _is_whole_section_insert(op: AmendmentOp) -> bool:
    return (
        op.op_type == OpType.INSERT
        and _frontend_target_view(op.target_selector).target_unit_kind == "section"
        and bool(_frontend_target_view(op.target_selector).target_section)
        and _frontend_target_view(op.target_selector).target_paragraph is None
        and _frontend_target_view(op.target_selector).target_item is None
        and _frontend_target_view(op.target_selector).target_special is None
    )


def _part_label_for_source_element(el: etree._Element) -> str | None:
    parent = el.getparent()
    while parent is not None:
        if str(parent.tag).rsplit("}", 1)[-1] == "part":
            part_num = parent.find("{*}num")
            if part_num is None or not part_num.text:
                return None
            return _normalize_source_part_num(part_num.text) or None
        parent = parent.getparent()
    return None


def _source_body_carries_whole_section(
    *,
    muutos_tree: etree._Element,
    section_norm: str,
    target_part: str | None,
    source_model: "AmendmentSourceModel | None" = None,
) -> bool:
    """True when the amendment body carries the whole section as new text.

    Unlike :func:`_source_body_has_flat_whole_section`, the section may sit
    under a chapter container (not only directly under body/hcontainer); the
    amendment supplies the full section payload either way.
    """
    if source_model is not None:
        return source_model.body_carries_whole_section(
            section_norm,
            target_part=target_part,
        )

    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return False
    for sec in body.findall(".//{*}section"):
        num_el = sec.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        if _normalize_source_section_num(num_el.text) != section_norm:
            continue
        if _part_label_for_source_element(sec) != target_part:
            continue
        return True
    return False


def _is_identity_whole_section_renumber(op: AmendmentOp) -> bool:
    """True when a whole-section RENUMBER renames a section to its own label.

    An identity renumber (destination leaf label == target leaf label, with no
    container relabel) is semantically a no-op rename. It arises when a move
    verb group (``... johon samalla siirretään ... §, sekä N-M §``) over-extends
    across a ``sekä`` coordination and sweeps trailing new-section targets into
    the SIIRTAA verb group. Such targets carry no real relabel — their true verb
    is the outer ``lisätään`` (insert).
    """
    if op.op_type != OpType.RENUMBER or _frontend_target_view(op.target_selector).target_unit_kind != "section":
        return False
    if not _frontend_target_view(op.target_selector).target_section:
        return False
    if _frontend_target_view(op.target_selector).target_paragraph is not None or _frontend_target_view(op.target_selector).target_item or _frontend_target_view(op.target_selector).target_special:
        return False
    lo = op.lo
    if lo is None or lo.target is None or lo.destination is None:
        return False
    target_leaf = lo.target.path[-1] if lo.target.path else None
    dest_leaf = lo.destination.path[-1] if lo.destination.path else None
    if target_leaf is None or dest_leaf is None:
        return False
    if target_leaf != dest_leaf:
        return False
    # A genuine container move encodes on the destination a chapter/part that
    # differs from the target's. The destination is frequently un-enriched
    # (carries no chapter/part) while the target picked up a body-inferred
    # chapter scope; that is still an identity rename, not a move. Reject only
    # when the destination explicitly names a container that conflicts with the
    # target's same-kind container.
    target_by_kind = {kind: label for kind, label in lo.target.path[:-1]}
    for kind, label in lo.destination.path[:-1]:
        if target_by_kind.get(kind, label) != label:
            return False
    return True


def _lo_to_whole_section_insert(lo: "LegalOperation") -> "LegalOperation":
    """Rewrite an identity-renumber LegalOperation into a whole-section INSERT.

    ``destination`` must be cleared because LegalOperation only permits it on
    RENUMBER actions.
    """
    return dc_replace(
        lo,
        action=StructuralAction.INSERT,
        destination=None,
        provenance_tags=tuple(lo.provenance_tags)
        + ("identity_renumber_absent_target_to_insert",),
    )


def _lo_to_declared_move_replace(lo: "LegalOperation") -> "LegalOperation":
    """Rewrite an identity-renumber residue into a source-declared move replace."""
    return dc_replace(
        lo,
        action=StructuralAction.REPLACE,
        destination=None,
        move_destination=move_destination_from_unit_kind(lo.target, "chapter"),
        provenance_tags=tuple(lo.provenance_tags)
        + ("identity_renumber_declared_move_to_replace",),
    )


def _source_body_has_flat_whole_section(
    *,
    muutos_tree: etree._Element,
    section_norm: str,
    target_part: str | None,
) -> bool:
    index = _source_body_label_index_for_tree(muutos_tree)
    if index is not None:
        return (
            _norm_num_token(section_norm),
            target_part,
        ) in index.flat_whole_section_keys

    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return False
    for sec in body.findall(".//{*}section"):
        num_el = sec.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        sec_label = _normalize_source_section_num(num_el.text)
        if sec_label != section_norm:
            continue
        if _part_label_for_source_element(sec) != target_part:
            continue
        parent = sec.getparent()
        if parent is None:
            continue
        if etree.QName(parent.tag).localname in {"body", "hcontainer"}:
            return True
    return False


def _flat_body_bracketing_section_index(
    *,
    master: "ReplayState",
    cache: _FlatBodyScopeInferenceCache,
) -> dict[
    str | None,
    dict[int, tuple[tuple[tuple[int, int], tuple[str | None, str]], ...]],
]:
    """Build the compact live-section index used by flat-body bracketing.

    The legacy predicate walked the complete IR for every source-body
    replacement.  Its decision depends only on section label order and the
    enclosing part/chapter, so a call-local index is an exact sufficient
    statistic.  The cache stores no node handles and is discarded with the
    normalization call; a new immutable replay root gets a fresh index.
    """

    master_identity = id(master.ir)
    if (
        cache.bracketing_master_tree_identity == master_identity
        and cache.bracketing_sections_by_part_number is not None
    ):
        return cache.bracketing_sections_by_part_number

    by_part_number: dict[
        str | None,
        dict[int, set[tuple[tuple[int, int], tuple[str | None, str]]]],
    ] = {}
    stack: list[tuple[IRNode, str | None, str | None]] = [
        (master.ir, None, None)
    ]
    while stack:
        node, current_part, current_chapter = stack.pop()
        next_part = current_part
        next_chapter = current_chapter
        if node.kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.CHAPTER:
            next_chapter = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.SECTION and node.label and next_chapter:
            section_norm = _norm_num_token(str(node.label))
            section_order = _section_label_order_key(section_norm)
            if section_order is not None:
                by_part_number.setdefault(next_part, {}).setdefault(
                    section_order[0],
                    set(),
                ).add((section_order, (next_part, next_chapter)))
            # The reference predicate treats a labeled, chaptered section as
            # a leaf for this witness and does not inspect nested section
            # descendants.  Preserve that boundary exactly.
            continue
        # Child order is immaterial to the set-valued witness.  Reversing
        # keeps traversal shape aligned with the old recursive walk while
        # avoiding recursion depth on large statutes.
        stack.extend(
            (child, next_part, next_chapter)
            for child in reversed(node.children)
        )

    compact = {
        part: {
            number: tuple(sorted(records))
            for number, records in numbers.items()
        }
        for part, numbers in by_part_number.items()
    }
    cache.bracketing_master_tree_identity = master_identity
    cache.bracketing_sections_by_part_number = compact
    return compact


def _flat_body_replace_scope_from_section_index(
    *,
    op: AmendmentOp,
    master: "ReplayState",
    cache: _FlatBodyScopeInferenceCache,
) -> tuple[str | None, str] | None:
    """Apply the exact two-sided bracketing proof using the compact index."""

    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    target_order = _section_label_order_key(section_norm)
    if target_order is None:
        return None
    target_num, target_suffix_rank = target_order
    target_part = (
        _norm_num_token(_frontend_target_view(op.target_selector).target_part)
        if _frontend_target_view(op.target_selector).target_part is not None
        else None
    )
    index = _flat_body_bracketing_section_index(master=master, cache=cache)
    part_indexes = (
        ((target_part, (index[target_part] if target_part in index else {})),)
        if target_part is not None
        else tuple(index.items())
    )
    lower_by_distance: dict[tuple[int, int], set[tuple[str | None, str]]] = {}
    upper_by_distance: dict[tuple[int, int], set[tuple[str | None, str]]] = {}
    for _part, numbers in part_indexes:
        for sibling_num in range(target_num - 2, target_num + 3):
            for sibling_order, scope in (numbers[sibling_num] if sibling_num in numbers else ()):
                if sibling_order == target_order:
                    continue
                numeric_distance = abs(sibling_num - target_num)
                if numeric_distance == 0 or numeric_distance > 2:
                    continue
                bucket = (
                    lower_by_distance
                    if sibling_order < target_order
                    else upper_by_distance
                )
                rank_distance = abs(sibling_order[1] - target_suffix_rank)
                bucket.setdefault((numeric_distance, rank_distance), set()).add(
                    scope
                )
    if not lower_by_distance or not upper_by_distance:
        return None
    lower_scopes = lower_by_distance[min(lower_by_distance)]
    upper_scopes = upper_by_distance[min(upper_by_distance)]
    if len(lower_scopes) != 1 or lower_scopes != upper_scopes:
        return None
    part, chapter = next(iter(lower_scopes))
    if master.find_section_path(section_norm, chapter, part) is None:
        return None
    return part, chapter


def _infer_flat_body_insert_chapter_from_bracketing_live_siblings(
    *,
    op: AmendmentOp,
    muutos_tree: etree._Element,
    master: "ReplayState",
) -> str | None:
    """Infer a flat source-body section insert's chapter from bracketing live siblings."""
    if not _is_whole_section_insert(op) or _frontend_target_view(op.target_selector).target_chapter is not None:
        return None
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    if _DIGITS_RE.fullmatch(section_norm) is None:
        return None
    if not _source_body_has_flat_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        return None

    target_num = int(section_norm)
    lower_by_distance: dict[int, set[tuple[str | None, str]]] = {}
    upper_by_distance: dict[int, set[tuple[str | None, str]]] = {}

    def _walk(node: IRNode, current_part: str | None, current_chapter: str | None) -> None:
        kind = node.kind
        label = node.label
        next_part = current_part
        next_chapter = current_chapter
        if kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(label or ""))
        elif kind is IRNodeKind.CHAPTER:
            next_chapter = _norm_num_token(str(label or ""))
        elif kind is IRNodeKind.SECTION and label and next_chapter:
            sibling_norm = _norm_num_token(str(label))
            if _DIGITS_RE.fullmatch(sibling_norm) is not None and (
                _frontend_target_view(op.target_selector).target_part is None or next_part == _frontend_target_view(op.target_selector).target_part
            ):
                sibling_num = int(sibling_norm)
                distance = abs(sibling_num - target_num)
                if 0 < distance <= 2:
                    bucket = lower_by_distance if sibling_num < target_num else upper_by_distance
                    bucket.setdefault(distance, set()).add((next_part, next_chapter))
        for child in node.children:
            _walk(child, next_part, next_chapter)

    _walk(master.ir, None, None)
    if not lower_by_distance or not upper_by_distance:
        return None
    lower_scopes = lower_by_distance[min(lower_by_distance)]
    upper_scopes = upper_by_distance[min(upper_by_distance)]
    if len(lower_scopes) != 1 or lower_scopes != upper_scopes:
        return None
    _part, chapter = next(iter(lower_scopes))
    return chapter


@_memoize_flat_body_scope_inference
def _infer_flat_body_replace_scope_from_bracketing_live_siblings(
    *,
    op: AmendmentOp,
    muutos_tree: etree._Element,
    master: "ReplayState",
) -> tuple[str | None, str] | None:
    """Infer scope for a flat source-body REPLACE from neighboring live sections.

    This covers source bodies that serialize a chapter-scoped run as flat
    sibling sections while the johtolause names one descendant target without
    repeating the chapter, e.g. ``78 §, 79 §:n 1 momentti, 80 §``.  The exact
    target label may be duplicated by temporary provisions, so the witness is
    the closest lower and upper source-neighbor labels that already agree on a
    live chapter.
    """
    if (
        op.op_type != OpType.REPLACE
        or _frontend_target_view(op.target_selector).target_unit_kind != "section"
        or not _frontend_target_view(op.target_selector).target_section
        or _frontend_target_view(op.target_selector).target_chapter is not None
        or _frontend_target_view(op.target_selector).target_special is not None
        or _frontend_target_view(op.target_selector).target_item
    ):
        return None
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    target_order = _section_label_order_key(section_norm)
    if target_order is None:
        return None
    if not _source_body_has_flat_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        return None

    # ``normalize_and_compile_ops`` installs a call-local cache.  Use its
    # compact topology projection so a large amendment with many flat
    # replacements pays for one IR walk, while standalone callers retain the
    # reference walk below.
    cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
    if cache is not None:
        cache.bracketing_query_count += 1
    # Building the compact index costs more than one legacy walk.  Delay it
    # until this call has several distinct bracketing queries; small
    # amendments therefore keep their existing constant profile, while the
    # large cited/replay groups that motivated the cache amortize one index
    # over the remaining queries.
    if cache is not None and cache.bracketing_query_count >= 4:
        return _flat_body_replace_scope_from_section_index(
            op=op,
            master=master,
            cache=cache,
        )

    target_num, target_suffix_rank = target_order
    lower_by_distance: dict[tuple[int, int], set[tuple[str | None, str]]] = {}
    upper_by_distance: dict[tuple[int, int], set[tuple[str | None, str]]] = {}

    def _walk(node: IRNode, current_part: str | None, current_chapter: str | None) -> None:
        next_part = current_part
        next_chapter = current_chapter
        if node.kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.CHAPTER:
            next_chapter = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.SECTION and node.label and next_chapter:
            sibling_norm = _norm_num_token(str(node.label))
            if sibling_norm == section_norm:
                return
            sibling_order = _section_label_order_key(sibling_norm)
            if sibling_order is not None and (_frontend_target_view(op.target_selector).target_part is None or next_part == _frontend_target_view(op.target_selector).target_part):
                sibling_num, sibling_suffix_rank = sibling_order
                numeric_distance = abs(sibling_num - target_num)
                if numeric_distance <= 2:
                    bucket = lower_by_distance if sibling_order < target_order else upper_by_distance
                    rank_distance = abs(sibling_suffix_rank - target_suffix_rank)
                    bucket.setdefault((numeric_distance, rank_distance), set()).add((next_part, next_chapter))
            return
        for child in node.children:
            _walk(child, next_part, next_chapter)

    _walk(master.ir, None, None)
    if not lower_by_distance or not upper_by_distance:
        return None
    lower_scopes = lower_by_distance[min(lower_by_distance)]
    upper_scopes = upper_by_distance[min(upper_by_distance)]
    if len(lower_scopes) != 1 or lower_scopes != upper_scopes:
        return None
    part, chapter = next(iter(lower_scopes))
    if master.find_section_path(section_norm, chapter, part) is None:
        return None
    return part, chapter


@lru_cache(maxsize=2048)
def _section_label_order_key(section_norm: str) -> tuple[int, int] | None:
    match = _SECTION_LABEL_ORDER_RE.fullmatch(section_norm)
    if match is None:
        return None
    suffix = match.group(2).lower()
    return int(match.group(1)), (ord(suffix) - ord("a") + 1) if suffix else 0


def _flat_source_body_section_nums(
    *,
    muutos_tree: etree._Element,
    target_part: str | None,
) -> set[int]:
    """Return integer section labels carried as flat whole sections in source body."""
    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return set()
    labels: set[int] = set()
    for sec in body.findall(".//{*}section"):
        parent = sec.getparent()
        if parent is None or etree.QName(parent.tag).localname not in {"body", "hcontainer"}:
            continue
        if _part_label_for_source_element(sec) != target_part:
            continue
        num_el = sec.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        sec_label = _normalize_source_section_num(num_el.text)
        if _DIGITS_RE.fullmatch(sec_label) is None:
            continue
        labels.add(int(sec_label))
    return labels


def _infer_flat_body_replace_chapter_from_live_section_gap(
    *,
    op: AmendmentOp,
    muutos_tree: etree._Element,
    master: "ReplayState",
) -> str | None:
    """Infer chapter scope for flat section REPLACE payloads missing from base XML.

    Some historical Finnish base XML omits sections that later amendments
    replace. The source body carries the full section payload, but the
    johtolause names only ``N §`` without a chapter. When the live chapter
    sequence itself proves a single gap, compile the op to that chapter rather
    than letting apply materialize a root-level section.

    Boundary gaps are intentionally conservative: a singleton gap between two
    chapters can belong to either side (for example 48 / 49 / 50), so it stays
    unresolved unless the target is the first section before chapter 1's first
    known section or part of a multi-section source-body tail prefix.
    """
    if (
        op.op_type != OpType.REPLACE
        or _frontend_target_view(op.target_selector).target_unit_kind != "section"
        or not _frontend_target_view(op.target_selector).target_section
        or _frontend_target_view(op.target_selector).target_chapter is not None
        or _frontend_target_view(op.target_selector).target_paragraph is not None
        or _frontend_target_view(op.target_selector).target_item
        or _frontend_target_view(op.target_selector).target_special
    ):
        return None
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    if _DIGITS_RE.fullmatch(section_norm) is None:
        return None
    if not _source_body_has_flat_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        return None
    if master.find_section_path(section_norm, None, _frontend_target_view(op.target_selector).target_part) is not None:
        return None

    target_num = int(section_norm)
    source_nums = _flat_source_body_section_nums(
        muutos_tree=muutos_tree,
        target_part=_frontend_target_view(op.target_selector).target_part,
    )
    chapters: list[tuple[str | None, str, tuple[int, ...]]] = []

    def _walk(node: IRNode, current_part: str | None) -> None:
        next_part = current_part
        if node.kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(node.label or "")) or None
        if node.kind is IRNodeKind.CHAPTER and node.label:
            chapter = _norm_num_token(str(node.label))
            nums: list[int] = []
            for child in node.children:
                if child.kind is not IRNodeKind.SECTION or not child.label:
                    continue
                child_norm = _norm_num_token(str(child.label))
                if _DIGITS_RE.fullmatch(child_norm) is not None:
                    nums.append(int(child_norm))
            if nums and (_frontend_target_view(op.target_selector).target_part is None or next_part == _frontend_target_view(op.target_selector).target_part):
                chapters.append((next_part, chapter, tuple(sorted(set(nums)))))
        for child in node.children:
            _walk(child, next_part)

    _walk(master.ir, None)

    candidates: set[str] = set()
    for idx, (_part, chapter, nums) in enumerate(chapters):
        chapter_min = nums[0]
        chapter_max = nums[-1]
        previous_max = chapters[idx - 1][2][-1] if idx > 0 and chapters[idx - 1][0] == _part else None
        next_min = chapters[idx + 1][2][0] if idx + 1 < len(chapters) and chapters[idx + 1][0] == _part else None

        if chapter_min < target_num < chapter_max and target_num not in nums:
            candidates.add(chapter)
            continue

        if previous_max is None and target_num == chapter_min - 1:
            candidates.add(chapter)
            continue

        if target_num > chapter_max and next_min is not None and target_num < next_min:
            gap = tuple(range(chapter_max + 1, next_min))
            source_gap = tuple(n for n in gap if n in source_nums)
            expected_prefix = tuple(range(chapter_max + 1, chapter_max + 1 + len(source_gap)))
            if len(source_gap) >= 2 and source_gap == expected_prefix and target_num in source_gap:
                candidates.add(chapter)

    if len(candidates) != 1:
        return None
    return next(iter(candidates))


def _johto_says_repealed_section_replaced_by_new_section(johto: str, section_norm: str) -> bool:
    """Narrow witness for ``kumotun N §:n tilalle uusi N §`` reinsertion clauses."""
    normalized = _normalize_fi_parse_text(johto)
    if not normalized or "kumot" not in normalized or "tilalle" not in normalized or "uusi" not in normalized:
        return False
    return any(
        section_norm
        in _matching_reinstatement_lists(
            match.group("old"),
            match.group("new"),
        )
        # lawvm-regex: owning_parser reinstatement-list recognizer over the FI-owned normalized johto; not a cross-plane raw_text read
        for match in _REPEALED_SECTION_REPLACEMENT_LIST_RE.finditer(normalized)
    )


def _johto_says_statute_level_repealed_section_replaced_by_new_section(
    johto: str,
    section_norm: str,
) -> bool:
    normalized = _normalize_fi_parse_text(johto)
    if not normalized or "kumot" not in normalized or "tilalle" not in normalized:
        return False
    # lawvm-regex: owning_parser reinstatement-list recognizer over the FI-owned normalized johto; not a cross-plane raw_text read
    for match in _REPEALED_SECTION_REPLACEMENT_LIST_RE.finditer(normalized):
        if _reinstatement_match_has_local_chapter_insert_scope(normalized, match.start()):
            continue
        if section_norm in _matching_reinstatement_lists(match.group("old"), match.group("new")):
            return True
    return False


def _base_section_scope_for_unique_section(
    *,
    base_ir: IRNode,
    section_norm: str,
) -> tuple[str | None, str | None] | None:
    """Return the unique original (part, chapter) scope for a section label."""
    scopes: set[tuple[str | None, str | None]] = set()

    def _walk(node: IRNode, current_part: str | None, current_chapter: str | None) -> None:
        next_part = current_part
        next_chapter = current_chapter
        if node.kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.CHAPTER:
            next_chapter = _norm_num_token(str(node.label or "")) or None
        elif node.kind is IRNodeKind.SECTION and _norm_num_token(str(node.label or "")) == section_norm:
            scopes.add((next_part, next_chapter))
        for child in node.children:
            _walk(child, next_part, next_chapter)

    _walk(base_ir, None, None)
    if len(scopes) != 1:
        return None
    return next(iter(scopes))


def _container_path_exists_in_master(
    *,
    master: "ReplayState",
    part: str | None,
    chapter: str | None,
) -> bool:
    if chapter is None:
        return part is None or master.find_part(part) is not None

    found = False

    def _walk(node: IRNode, current_part: str | None) -> None:
        nonlocal found
        if found:
            return
        kind = node.kind
        label = node.label
        next_part = current_part
        if kind is IRNodeKind.PART:
            next_part = _norm_num_token(str(label or "")) or None
        elif kind is IRNodeKind.CHAPTER and _norm_num_token(str(label or "")) == chapter:
            if part is None or next_part == part:
                found = True
                return
        for child in node.children:
            _walk(child, next_part)

    _walk(master.ir, None)
    return found


def _infer_flat_reinstated_section_scope_from_base(
    *,
    op: AmendmentOp,
    muutos_tree: etree._Element,
    master: "ReplayState",
    base_ir: IRNode | None,
    johto: str,
    amendment_id: str,
    parent_id: str,
    source_model: "AmendmentSourceModel | None" = None,
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
) -> tuple[str | None, str] | None:
    """Infer scope for source-body insertion of a new section replacing a repealed one.

    Finnish amendment XML sometimes serializes ``lisätään ... kumotun 114 §:n
    tilalle uusi 114 §`` as a flat body-level section even though the repealed
    section had an owned original chapter address, and sometimes leaves a later
    reinstatement list under a stale chapter wrapper.  The source phrase supplies
    the rebirth semantics; the base tree supplies the prior address.  This rule
    only fires when that prior address is unique and its container still exists.
    """
    if not _is_whole_section_insert(op):
        return None
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    scope_witness = projection_scope_confidence(
        scope_confidence=op.scope_confidence,
        scope_provenance_tags=op.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
    )
    unwitnessed_absent_statute_level_reinstatement = (
        _frontend_target_view(op.target_selector).target_chapter is not None
        and scope_witness is None
        and master.find_section_path(section_norm, _frontend_target_view(op.target_selector).target_chapter, _frontend_target_view(op.target_selector).target_part) is None
        and _johto_says_statute_level_repealed_section_replaced_by_new_section(
            johto,
            section_norm,
        )
    )
    explicit_absent_statute_level_reinstatement = (
        _frontend_target_view(op.target_selector).target_chapter is not None
        and scope_witness is not None
        and scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
        and master.find_section_path(section_norm, _frontend_target_view(op.target_selector).target_chapter, _frontend_target_view(op.target_selector).target_part) is None
        and _johto_says_statute_level_repealed_section_replaced_by_new_section(
            johto,
            section_norm,
        )
    )
    if _frontend_target_view(op.target_selector).target_chapter is not None and (
        scope_witness is None
        or scope_witness.source not in {ScopeResolutionSource.CARRY_FORWARD, ScopeResolutionSource.EXPLICIT_CHUNK}
    ):
        if not unwitnessed_absent_statute_level_reinstatement:
            return None
    if _frontend_target_view(op.target_selector).target_chapter is not None and master.find_section_path(
        section_norm,
        _frontend_target_view(op.target_selector).target_chapter,
        _frontend_target_view(op.target_selector).target_part,
    ) is not None:
        return None
    if not _source_body_carries_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
        source_model=source_model,
    ):
        return None
    if not _johto_says_repealed_section_replaced_by_new_section(johto, section_norm):
        return None
    cited_scope = _cited_repealed_section_scope_for_replacement(
        johto=johto,
        section_norm=section_norm,
        amendment_id=amendment_id,
        parent_id=parent_id,
        master=master,
        parse_totality_policy=parse_totality_policy,
    )
    if cited_scope is not None:
        cited_part, cited_chapter = cited_scope
        # A johtolause citation usually names the section/chapter but not the
        # enclosing part.  ``None`` therefore means "part not stated", not a
        # conflicting root-level scope.  Preserve the FI operation/source
        # part (or the unique base address below) when the citation leaves it
        # open; treating it as a mismatch strands a reborn section beside the
        # part and lets later chapter-precreation heuristics reparent it.
        if (
            _frontend_target_view(op.target_selector).target_part is not None
            and cited_part is not None
            and cited_part != _frontend_target_view(op.target_selector).target_part
        ):
            return None
        if cited_chapter is not None and _container_path_exists_in_master(
            master=master,
            part=cited_part,
            chapter=cited_chapter,
        ):
            source_chunk_target_absent = (
                _frontend_target_view(op.target_selector).target_chapter is not None
                and scope_witness is not None
                and scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
                and master.find_section_path(section_norm, _frontend_target_view(op.target_selector).target_chapter, _frontend_target_view(op.target_selector).target_part)
                is None
            )
            cited_repeal_target_present = (
                master.find_section_path(section_norm, cited_chapter, cited_part) is not None
            )
            if (
                _frontend_target_view(op.target_selector).target_chapter is None
                or cited_chapter == _frontend_target_view(op.target_selector).target_chapter
                or (
                    scope_witness is not None
                    and scope_witness.source is ScopeResolutionSource.CARRY_FORWARD
                )
                or (source_chunk_target_absent and cited_repeal_target_present)
            ):
                return (
                    cited_part
                    if cited_part is not None
                    else _frontend_target_view(op.target_selector).target_part,
                    cited_chapter,
                )
    if base_ir is None:
        return None
    base_scope = _base_section_scope_for_unique_section(base_ir=base_ir, section_norm=section_norm)
    if base_scope is None:
        return None
    base_part, base_chapter = base_scope
    if base_chapter is None:
        return None
    if base_chapter == _frontend_target_view(op.target_selector).target_chapter and base_part == _frontend_target_view(op.target_selector).target_part:
        return None
    if _frontend_target_view(op.target_selector).target_part is not None and base_part != _frontend_target_view(op.target_selector).target_part:
        return None
    if not _container_path_exists_in_master(master=master, part=base_part, chapter=base_chapter):
        return None
    if (
        unwitnessed_absent_statute_level_reinstatement
        or explicit_absent_statute_level_reinstatement
        or _frontend_target_view(op.target_selector).target_chapter is None
        or (scope_witness is not None and scope_witness.source is ScopeResolutionSource.CARRY_FORWARD)
    ):
        return (base_part, base_chapter)
    if not _source_body_has_flat_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        return None
    return (base_part, base_chapter)


def _is_letter_suffix_section_family_continuation(previous_label: str | None, current_label: str) -> bool:
    if not previous_label:
        return False
    previous_match = _LETTER_SUFFIX_CONTINUATION_PREVIOUS_RE.fullmatch(_norm_num_token(previous_label))
    current_match = _LETTER_SUFFIX_CONTINUATION_CURRENT_RE.fullmatch(_norm_num_token(current_label))
    if previous_match is None or current_match is None:
        return False
    previous_stem, previous_suffix = previous_match.groups()
    current_stem, current_suffix = current_match.groups()
    if previous_stem != current_stem:
        return False
    if not previous_suffix:
        return current_suffix.lower() == "a"
    return ord(current_suffix.lower()) == ord(previous_suffix.lower()) + 1


def _infer_unique_live_section_chapter_scope(
    *,
    op: AmendmentOp,
    master: "ReplayState",
) -> str | None:
    """Bind chapter scope when johto cites only §N and live tree has one host."""
    if _frontend_target_view(op.target_selector).target_unit_kind != "section" or not _frontend_target_view(op.target_selector).target_section:
        return None
    has_child_target = (
        _frontend_target_view(op.target_selector).target_paragraph is not None
        or bool(_frontend_target_view(op.target_selector).target_item)
        or bool(_frontend_target_view(op.target_selector).target_special)
    )
    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    if op.op_type in {OpType.REPLACE, OpType.REPEAL}:
        if _frontend_target_view(op.target_selector).target_chapter is not None or has_child_target:
            return None
    elif op.op_type == OpType.INSERT and has_child_target:
        if _frontend_target_view(op.target_selector).target_chapter is not None and master.find_section_path(
            section_label,
            _frontend_target_view(op.target_selector).target_chapter,
            _frontend_target_view(op.target_selector).target_part,
        ) is not None:
            return None
    else:
        return None
    unique_chapter = _unique_section_chapter(
        master,
        section_label,
        part_label=_frontend_target_view(op.target_selector).target_part,
    )
    if unique_chapter is not None and master.find_section_path(
        section_label,
        unique_chapter,
        _frontend_target_view(op.target_selector).target_part,
    ) is not None:
        return unique_chapter
    if op.op_type == OpType.INSERT and has_child_target:
        return None
    return infer_letter_suffix_section_chapter_from_stem_host(
        master,
        section_label,
        part_label=_frontend_target_view(op.target_selector).target_part,
    )


def _direct_heading_text(node: IRNode | None) -> str:
    if node is None:
        return ""
    for child in node.children:
        if child.kind is IRNodeKind.HEADING:
            return " ".join(irnode_to_text(child).split())
    return ""


def _infer_duplicate_section_scope_from_source_heading(
    *,
    op: AmendmentOp,
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None",
) -> tuple[str | None, str] | None:
    """Bind an unscoped duplicate section label by unique source/live heading fit."""
    if source_model is None:
        return None
    if (
        _frontend_target_view(op.target_selector).target_unit_kind != "section"
        or op.op_type not in {OpType.REPLACE, OpType.REPEAL}
        or not _frontend_target_view(op.target_selector).target_section
        or _frontend_target_view(op.target_selector).target_chapter is not None
        or _frontend_target_view(op.target_selector).target_paragraph is not None
        or _frontend_target_view(op.target_selector).target_item is not None
        or _frontend_target_view(op.target_selector).target_special is not None
    ):
        return None

    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    # This recovery owns only duplicate live labels.  A unique live section
    # cannot be disambiguated by heading similarity, so avoid touching the
    # source payload or running a SequenceMatcher for that shape.
    if section_norm not in master.duplicate_section_labels:
        return None
    cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
    cache_key = _DuplicateHeadingScopeCacheKey(
        source_model_identity=id(source_model),
        master_tree_identity=id(master.ir),
        op_type=str(op.op_type),
        target_unit_kind=str(_frontend_target_view(op.target_selector).target_unit_kind),
        target_section=section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    )
    if cache is not None:
        found, cached = cache.lookup_duplicate_heading_scope(cache_key)
        if found:
            return cached

    def remember(
        result: tuple[str | None, str] | None,
    ) -> tuple[str | None, str] | None:
        if cache is not None:
            cache.put_duplicate_heading_scope(cache_key, result)
        return result

    source_payload = source_model.lookup_payload_ir(
        "section",
        section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    )
    source_heading = _direct_heading_text(source_payload.payload_ir).casefold()
    if not source_heading:
        return remember(None)

    candidates: list[tuple[float, str | None, str]] = []
    for path in section_paths_for_label(
        master.provision_index,
        section_norm,
        target_part=_frontend_target_view(op.target_selector).target_part,
    ):
        node = master.resolve(path)
        if node is None:
            continue
        live_heading = _direct_heading_text(node).casefold()
        if not live_heading:
            continue
        chapter = next((label for kind, label in path if kind == "chapter"), None)
        if chapter is None:
            continue
        part = next((label for kind, label in path if kind == "part"), None)
        candidates.append(
            (SequenceMatcher(None, source_heading, live_heading).ratio(), part, chapter)
        )

    if len(candidates) < 2:
        return remember(None)
    ranked = sorted(candidates, key=lambda row: row[0], reverse=True)
    best_score, best_part, best_chapter = ranked[0]
    second_score = ranked[1][0]
    if best_score < 0.60 or best_score - second_score < 0.15:
        return remember(None)
    return remember((best_part, best_chapter))


def _renumbers_same_section_label_away(
    op: AmendmentOp,
    ops: list[AmendmentOp],
) -> bool:
    """Return True when this amendment explicitly vacates ``op``'s label."""
    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    if not section_label:
        return False
    for candidate in ops:
        if (
            candidate is op
            or candidate.op_type != "RENUMBER"
            or _frontend_target_view(candidate.target_selector).target_unit_kind != "section"
            or _norm_num_token(_frontend_target_view(candidate.target_selector).target_section or "") != section_label
            or candidate.lo is None
            or candidate.lo.destination is None
        ):
            continue
        destination_label = candidate.lo.destination.leaf_label()
        if _norm_num_token(destination_label) != section_label:
            return True
    return False


def _renumbered_section_labels_away(
    ops: Sequence[AmendmentOp],
) -> frozenset[str]:
    """Precompute section labels vacated by same-wave renumber operations.

    Recodification scope inference asks this fact once for each source
    operation.  Keep only normalized labels in this enrichment-local carrier;
    it carries no target authority and does not replace the incumbent scope
    checks that consume the result.
    """

    vacated: set[str] = set()
    for candidate in ops:
        if (
            candidate.op_type != "RENUMBER"
            or _frontend_target_view(candidate.target_selector).target_unit_kind != "section"
            or not _frontend_target_view(candidate.target_selector).target_section
            or candidate.lo is None
            or candidate.lo.destination is None
        ):
            continue
        section_label = _norm_num_token(_frontend_target_view(candidate.target_selector).target_section)
        destination_label = _norm_num_token(candidate.lo.destination.leaf_label())
        if section_label and destination_label != section_label:
            vacated.add(section_label)
    return frozenset(vacated)


def _infer_recodification_vacated_insert_scope(
    *,
    op: AmendmentOp,
    ops: list[AmendmentOp],
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None",
    renumbered_section_labels: frozenset[str] | None = None,
) -> tuple[str | None, str | None] | None:
    """Bind a same-wave new section insert to the label vacated by a relabel.

    Historical source XML can keep later provisions inside one overbroad
    chapter wrapper.  If the same amendment also renumbers the exact live
    section label away and then inserts a new whole section with that label, the
    live pre-wave address of the vacated section is the owned target scope for
    the insert.
    """
    if source_model is None or not _is_whole_section_insert(op):
        return None
    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    if renumbered_section_labels is None:
        if not _renumbers_same_section_label_away(op, ops):
            return None
    elif section_label not in renumbered_section_labels:
        return None
    body_scope = source_model.body_section_scope(section_label)
    if body_scope is None:
        return None
    _body_part, body_chapter = body_scope
    if not body_chapter:
        return None
    if not source_model.body_chapter_is_single_mixed_wrapper(body_chapter, master):
        return None
    live_path = master.find_section_path(section_label, None, _frontend_target_view(op.target_selector).target_part)
    if live_path is None:
        return None
    live_part = next((label for kind, label in live_path if kind == "part"), None)
    live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
    if not live_chapter or _norm_num_token(live_chapter) == _norm_num_token(body_chapter):
        return None
    return live_part, live_chapter


def _infer_letter_suffix_insert_chapter_from_stem_host(
    *,
    op: AmendmentOp,
    muutos_tree: etree._Element,
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None" = None,
) -> str | None:
    """Bind a new letter-suffix section insert to its live stem section host.

    Finnish source XML can over-wrap trailing new sections in a newly inserted
    chapter container while the johtolause also lists those sections as separate
    ``uusi N a §`` inserts. If a previous chapter scope was carried forward
    from an unrelated group, or mis-tagged as explicit while the amendment body
    places the section under a different not-yet-live container, the live stem
    section (``16`` for ``16a``) is stronger ownership evidence than the stale
    chapter.
    """
    if not _is_whole_section_insert(op):
        return None
    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    if _LETTER_SUFFIX_SECTION_RE.fullmatch(section_label) is None:
        return None
    scope_witness = projection_scope_confidence(
        scope_confidence=op.scope_confidence,
        scope_provenance_tags=op.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
    )
    body_scope = _body_scope_for_section_label(
        muutos_tree=muutos_tree,
        section_label=section_label,
        source_model=source_model,
    )
    if _frontend_target_view(op.target_selector).target_chapter is not None:
        if scope_witness is None:
            return None
        if scope_witness.source is ScopeResolutionSource.CARRY_FORWARD:
            pass
        elif scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK:
            if body_scope is None:
                return None
            body_part, body_chapter = body_scope
            if body_part != _frontend_target_view(op.target_selector).target_part:
                return None
        else:
            return None
    if not _source_body_carries_whole_section(
        muutos_tree=muutos_tree,
        section_norm=section_label,
        target_part=_frontend_target_view(op.target_selector).target_part,
        source_model=source_model,
    ):
        return None
    if body_scope is not None:
        body_part, body_chapter = body_scope
        if body_part == _frontend_target_view(op.target_selector).target_part and _container_path_exists_in_master(
            master=master,
            part=body_part,
            chapter=body_chapter,
        ):
            return None
    if _frontend_target_view(op.target_selector).target_chapter is not None and master.find_section_path(
        section_label,
        _frontend_target_view(op.target_selector).target_chapter,
        _frontend_target_view(op.target_selector).target_part,
    ) is not None:
        return None
    inferred_chapter = infer_letter_suffix_section_chapter_from_stem_host(
        master,
        section_label,
        part_label=_frontend_target_view(op.target_selector).target_part,
    )
    if inferred_chapter is None or inferred_chapter == _frontend_target_view(op.target_selector).target_chapter:
        return None
    return inferred_chapter


def _infer_corroborated_body_scope_for_live_stem_insert(
    *,
    op: AmendmentOp,
    ops: list[AmendmentOp],
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None",
) -> tuple[str | None, str] | None:
    """Prefer a witnessed source-body chapter over a live-stem guess.

    A bare ``130 a §`` insert can be initially scoped to the live host of
    ``130 §``.  When the amendment body itself places the new section under an
    existing chapter and the same amendment also edits existing sections in
    that chapter, the source-body chapter is stronger evidence than the stem.
    """
    if source_model is None or not _is_whole_section_insert(op):
        return None
    scope_witness = projection_scope_confidence(
        scope_confidence=op.scope_confidence,
        scope_provenance_tags=op.scope_provenance_tags,
        resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
    )
    if scope_witness is None or scope_witness.source is not ScopeResolutionSource.LIVE_STEM_HOST:
        return None
    section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    body_scope = source_model.body_section_scope(section_label)
    if body_scope is None:
        return None
    body_part, body_chapter = body_scope
    if not body_chapter or (body_part == _frontend_target_view(op.target_selector).target_part and body_chapter == _frontend_target_view(op.target_selector).target_chapter):
        return None
    if not source_model.body_has_section(
        section_label,
        target_chapter=body_chapter,
        target_part=body_part,
    ):
        return None
    if not _container_path_exists_in_master(
        master=master,
        part=body_part,
        chapter=body_chapter,
    ):
        return None

    def _section_stem(label: str) -> int | None:
        match = _SECTION_LABEL_ORDER_RE.fullmatch(_norm_num_token(label))
        if match is None:
            return None
        return int(match.group(1))

    def _payload_text_mentions_section(text: str, label: str) -> bool:
        if "§" not in text and "pykäl" not in text.lower():
            return False
        from lawvm.finland.references.freetext_addresses import scan_legal_addresses

        label_norm = _norm_num_token(label)
        return any(_norm_num_token(address.section) == label_norm for address in scan_legal_addresses(text))

    target_stem = _section_stem(section_label)
    if target_stem is None:
        return None
    target_match = _SECTION_LABEL_ORDER_RE.fullmatch(section_label)
    target_suffix = target_match.group(2).lower() if target_match is not None else ""

    def _is_whole_section_target(candidate: AmendmentOp) -> bool:
        return (
            _frontend_target_view(candidate.target_selector).target_unit_kind == "section"
            and bool(_frontend_target_view(candidate.target_selector).target_section)
            and _frontend_target_view(candidate.target_selector).target_paragraph is None
            and _frontend_target_view(candidate.target_selector).target_item is None
            and _frontend_target_view(candidate.target_selector).target_special is None
        )

    corroborating_labels: set[str] = set()
    same_body_existing_edit_labels: set[str] = set()
    same_body_whole_section_repeal = False
    for other in ops:
        if other is op or _frontend_target_view(other.target_selector).target_unit_kind != "section" or not _frontend_target_view(other.target_selector).target_section:
            continue
        if other.op_type == OpType.INSERT and _is_whole_section_insert(other):
            continue
        other_chapter = _norm_num_token(_frontend_target_view(other.target_selector).target_chapter or "")
        if other_chapter != _norm_num_token(body_chapter):
            continue
        other_part = _norm_num_token(_frontend_target_view(other.target_selector).target_part or "") if _frontend_target_view(other.target_selector).target_part else None
        body_part_norm = _norm_num_token(body_part or "") if body_part else None
        if other_part != body_part_norm:
            continue
        other_label = _norm_num_token(_frontend_target_view(other.target_selector).target_section)
        if other_label == section_label:
            continue
        if other.op_type == OpType.REPEAL and _is_whole_section_target(other):
            same_body_whole_section_repeal = True
        if source_model.body_has_section(
            other_label,
            target_chapter=body_chapter,
            target_part=body_part,
        ):
            same_body_existing_edit_labels.add(other_label)
            other_stem = _section_stem(other_label)
            if other_stem is not None and abs(other_stem - target_stem) <= 1:
                corroborating_labels.add(other_label)

    source_labels = [
        _norm_num_token(label)
        for label in source_model.body_real_chapter_section_labels(body_chapter)
    ]
    try:
        idx = source_labels.index(section_label)
    except ValueError:
        return None
    adjacent = {
        source_labels[pos]
        for pos in (idx - 1, idx + 1)
        if 0 <= pos < len(source_labels)
    }
    preceding_existing_edits = [
        label for label in source_labels[:idx] if label in same_body_existing_edit_labels
    ]
    following_existing_edits = [
        label for label in source_labels[idx + 1 :] if label in same_body_existing_edit_labels
    ]
    immediate_next_label = source_labels[idx + 1] if idx + 1 < len(source_labels) else None
    if (
        target_suffix == "a"
        and not same_body_whole_section_repeal
        and not preceding_existing_edits
        and immediate_next_label in same_body_existing_edit_labels
        and len(following_existing_edits) >= 2
    ):
        return body_part, body_chapter

    if not corroborating_labels:
        return None

    has_internal_reference_witness = False
    for other in ops:
        if other is op or _frontend_target_view(other.target_selector).target_unit_kind != "section" or not _frontend_target_view(other.target_selector).target_section:
            continue
        other_label = _norm_num_token(_frontend_target_view(other.target_selector).target_section)
        if other_label == section_label:
            continue
        if not source_model.body_has_section(
            other_label,
            target_chapter=body_chapter,
            target_part=body_part,
        ):
            continue
        payload_text = source_model.lookup_section_payload_text(
            other_label,
            target_chapter=body_chapter,
            target_part=body_part,
        ).text
        if payload_text and _payload_text_mentions_section(payload_text, section_label):
            has_internal_reference_witness = True
            break
    if not has_internal_reference_witness:
        return None

    if adjacent & corroborating_labels:
        return body_part, body_chapter
    return None


def _add_inferred_section_chapter_scope(
    op: AmendmentOp,
    *,
    part: str | None = None,
    chapter: str,
    rule_id: str,
    scope_tag: str = "chapter_scope_carry_forward",
    scope_source: ScopeResolutionSource = ScopeResolutionSource.CARRY_FORWARD,
    scope_confidence: ScopeResolutionConfidence = ScopeResolutionConfidence.INFERRED,
) -> AmendmentOp:
    tags = tuple(dict.fromkeys((*op.scope_provenance_tags, scope_tag)))
    scoped_lo = _lo_with_path_update(op.lo, part=part, chapter=chapter) if op.lo is not None else op.lo
    if scoped_lo is not None:
        scoped_lo = dc_replace(
            scoped_lo,
            provenance_tags=tuple(dict.fromkeys((*scoped_lo.provenance_tags, scope_tag))),
            witness_rule_id=rule_id,
        )
    return dc_replace(
        op,
        **replace_target(
            op,
            target_part=part if part is not None else _frontend_target_view(op.target_selector).target_part,
            target_chapter=chapter,
        ),
        scope_provenance_tags=tags,
        scope_confidence=ScopeConfidence(
            tag=scope_tag,
            source=scope_source,
            confidence=scope_confidence,
            resolved_chapter=chapter,
        ),
        lo=scoped_lo,
        witness_rule_id=rule_id,
    )


def _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
    ops: list[AmendmentOp],
    *,
    source_model: "AmendmentSourceModel | None",
    master: "ReplayState | None" = None,
) -> list[AmendmentOp]:
    if source_model is None:
        return ops

    stem_scopes: dict[str, tuple[str | None, str, ScopeConfidence]] = {}
    conflicted_stems: set[str] = set()
    for op in ops:
        target = _frontend_target_view(op.target_selector)
        # A descendant edit carries the host section label for addressing, but
        # its chapter is not a same-amendment stem owner.  Using e.g. ``5 §:n
        # 1 momentti`` as the owner for a new ``5 a §`` silently reroutes the
        # whole-section insert away from the chapter proved by its own source
        # clause.  Only a whole-section target can establish this narrow
        # same-stem scope witness; the payload/action family is otherwise
        # unchanged.
        if (
            target.target_unit_kind != "section"
            or not target.target_section
            or not target.target_chapter
            or target.target_paragraph is not None
            or target.target_item
            or target.target_special
        ):
            continue
        section_label = _norm_num_token(target.target_section)
        if not section_label.isdigit():
            continue
        witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=target.target_chapter,
        )
        if witness is None or witness.source in {
            ScopeResolutionSource.LIVE_STEM_HOST,
            ScopeResolutionSource.CARRY_FORWARD,
        }:
            continue
        if target.target_chapter is None:
            continue
        candidate = (target.target_part, target.target_chapter, witness)
        existing = stem_scopes.get(section_label)
        if existing is not None and existing[:2] != candidate[:2]:
            conflicted_stems.add(section_label)
            stem_scopes.pop(section_label, None)
            continue
        if section_label not in conflicted_stems:
            stem_scopes[section_label] = candidate

    if not stem_scopes:
        return ops

    retargeted: list[AmendmentOp] = []
    for op in ops:
        section_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
        match = _LETTER_SUFFIX_SECTION_RE.fullmatch(section_label)
        if (
            match is None
            or not _is_whole_section_insert(op)
            or not source_model.body_has_section(match.group("stem"))
            or not source_model.body_has_section(section_label)
        ):
            retargeted.append(op)
            continue
        stem_scope = stem_scopes.get(match.group("stem"))
        if stem_scope is None:
            retargeted.append(op)
            continue
        stem_part, stem_chapter, _stem_witness = stem_scope
        if master is not None:
            find_section_path = getattr(master, "find_section_path", None)
            stem_live_path = (
                find_section_path(match.group("stem"), None, stem_part)
                if callable(find_section_path)
                else None
            )
            if stem_live_path is None and stem_part is not None and callable(find_section_path):
                stem_live_path = find_section_path(match.group("stem"), None, None)
            stem_live_is_unchaptered = stem_live_path is not None and not any(
                kind == "chapter" for kind, _label in stem_live_path
            )
            if stem_live_is_unchaptered and stem_chapter is not None:
                retargeted.append(op)
                continue
        current_witness = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
        )
        if current_witness is None and _frontend_target_view(op.target_selector).target_chapter is not None:
            retargeted.append(op)
            continue
        if current_witness is not None and current_witness.source not in {
            ScopeResolutionSource.LIVE_STEM_HOST,
            ScopeResolutionSource.CARRY_FORWARD,
        }:
            retargeted.append(op)
            continue
        # The suffix's own source wrapper is a stronger witness than a
        # same-amendment stem fallback.  A single amendment may edit the same
        # numeric stem in several chapters (for example 1 § in chapters 7, 8,
        # and 16) while introducing 1 a § in exactly one of those wrappers.
        # After ordinary enrichment, the stem owners that survived as
        # ``EXPLICIT_SCOPE_REWRITE`` can otherwise make this late recovery
        # rehome an already-correct suffix target into the wrong chapter.  Keep
        # the typed suffix scope when the source model proves that exact
        # (part, chapter) pair; this is not a raw-text fallback and does not
        # broaden an unresolved target.
        source_body_scope = source_model.body_section_wrapper_scope(section_label)
        if (
            source_body_scope is not None
            and current_witness is not None
            and current_witness.source is ScopeResolutionSource.CARRY_FORWARD
        ):
            source_body_part, source_body_chapter = source_body_scope
            current_scope = (
                _norm_num_token(_frontend_target_view(op.target_selector).target_part)
                if _frontend_target_view(op.target_selector).target_part
                else None,
                _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)
                if _frontend_target_view(op.target_selector).target_chapter
                else None,
            )
            source_scope = (
                _norm_num_token(source_body_part) if source_body_part else None,
                _norm_num_token(source_body_chapter)
                if source_body_chapter
                else None,
            )
            if current_scope == source_scope:
                retargeted.append(op)
                continue

        # A carried chapter is still source-owned when the amendment body
        # places this exact suffix under the same part/chapter.  The stem
        # heuristic exists for stale wrappers and live-host guesses; it must
        # not overwrite a typed parser scope that the source body independently
        # corroborates.  This is the 2019/511 shape where ``lukuun uusi 1 a,
        # 5 a ja 10 §`` inherits chapter 8 after ``8 luvun 1 §``.  Descendant
        # edits on a same-numbered stem (for example ``1 luvun 5 §:n 1
        # momentti``) are not whole-section owners and must not hijack it.
        if (
            current_witness is not None
            and current_witness.source is ScopeResolutionSource.CARRY_FORWARD
        ):
            body_scope = source_model.body_section_scope(section_label)
            if body_scope is not None:
                body_part, body_chapter = body_scope
                if (
                    _norm_num_token(body_part or "")
                    == _norm_num_token(_frontend_target_view(op.target_selector).target_part or "")
                    and _norm_num_token(body_chapter or "")
                    == _norm_num_token(_frontend_target_view(op.target_selector).target_chapter or "")
                ):
                    retargeted.append(op)
                    continue
        if (
            _frontend_target_view(op.target_selector).target_part == stem_part
            and _frontend_target_view(op.target_selector).target_chapter == stem_chapter
            and (
                current_witness is None
                or current_witness.source is not ScopeResolutionSource.LIVE_STEM_HOST
            )
        ):
            retargeted.append(op)
            continue
        scoped_lo = _lo_with_path_update(op.lo, part=stem_part, chapter=stem_chapter) if op.lo is not None else op.lo
        if scoped_lo is not None:
            scoped_lo = dc_replace(
                scoped_lo,
                provenance_tags=tuple(
                    dict.fromkeys(
                        (
                            *scoped_lo.provenance_tags,
                            "chapter_scope_from_same_amendment_stem",
                        )
                    )
                ),
                witness_rule_id="fi_same_amendment_stem_scope_for_letter_suffix_insert",
            )
        tags = tuple(
            dict.fromkeys(
                (
                    *op.scope_provenance_tags,
                    "chapter_scope_from_same_amendment_stem",
                )
            )
        )
        retargeted.append(
            dc_replace(
                op,
                **replace_target(
                    op,
                    target_part=stem_part,
                    target_chapter=stem_chapter,
                ),
                scope_provenance_tags=tags,
                scope_confidence=ScopeConfidence(
                    tag="chapter_scope_from_same_amendment_stem",
                    source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
                    confidence=ScopeResolutionConfidence.INFERRED,
                    resolved_chapter=stem_chapter,
                ),
                lo=scoped_lo,
            )
        )
    return retargeted


def _body_scope_for_section_label(
    *,
    muutos_tree: "etree._Element",
    section_label: str,
    target_chapter: str | None = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> tuple[str | None, str | None] | None:
    """Return the unique body scope consistent with the typed chapter selector."""
    if source_model is not None:
        return source_model.body_section_wrapper_scope(
            section_label,
            target_chapter=target_chapter,
        )

    # The raw-tree fallback is pure for the lifetime of one normalization
    # call, but it is intentionally not a process-lifetime cache: the key is
    # an XML-root identity and the root must not be retained after its phase.
    # A large amendment group can ask this same question thousands of times
    # while applying several scope-recovery predicates.  Reuse only within
    # the call-local cache installed by ``normalize_and_compile_ops``; the
    # source-model path above remains the indexed owner when available.
    cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
    target_norm = _norm_num_token(section_label)
    target_chapter_norm = (
        _norm_num_token(target_chapter) if target_chapter is not None else None
    )
    body_cache_key = (id(muutos_tree), target_norm, target_chapter_norm)
    if cache is not None and body_cache_key in cache.body_scope_entries:
        cache.body_scope_entries.move_to_end(body_cache_key)
        return cache.body_scope_entries[body_cache_key]

    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return None

    def _part_label_for_element(el: etree._Element) -> str | None:
        parent = el.getparent()
        while parent is not None:
            if str(parent.tag).rsplit("}", 1)[-1] == "part":
                part_num = parent.find("{*}num")
                if part_num is None or not part_num.text:
                    return None
                return _normalize_source_part_num(part_num.text) or None
            parent = parent.getparent()
        return None

    def _chapter_label_for_element(el: etree._Element) -> str | None:
        parent = el.getparent()
        while parent is not None:
            if str(parent.tag).rsplit("}", 1)[-1] == "chapter":
                chapter_num = parent.find("{*}num")
                if chapter_num is None or not chapter_num.text:
                    return None
                return _norm_num_token(chapter_num.text).removesuffix("luku") or None
            parent = parent.getparent()
        return None

    scopes: set[tuple[str | None, str | None]] = set()
    for sec in body.findall(".//{*}section"):
        num_el = sec.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        sec_norm = _normalize_source_section_num(num_el.text)
        if sec_norm != target_norm:
            continue
        part_label = _part_label_for_element(sec)
        chapter_label = _chapter_label_for_element(sec)
        if (
            target_chapter_norm is not None
            and (
                chapter_label is None
                or _norm_num_token(chapter_label) != target_chapter_norm
            )
        ):
            continue
        scopes.add((part_label, chapter_label))
    result = next(iter(scopes)) if len(scopes) == 1 else None
    if cache is not None:
        cache.body_scope_entries[body_cache_key] = result
        cache.body_scope_entries.move_to_end(body_cache_key)
        while len(cache.body_scope_entries) > cache.max_entries:
            cache.body_scope_entries.popitem(last=False)
    return result


def _source_body_part_scope_completion(
    *,
    op: AmendmentOp,
    muutos_tree: "etree._Element",
    source_model: "AmendmentSourceModel | None" = None,
    master: "ReplayState | None" = None,
) -> _PartScopeCompletion | None:
    """Complete a missing part when source body and clause chapter agree.

    This does not broaden a target: the operation already names the chapter,
    and the typed source-body lookup must place that exact section in exactly
    one part/chapter wrapper whose chapter is canonically equal. Ambiguous or
    conflicting body placement remains unresolved.
    """
    if (
        _frontend_target_view(op.target_selector).target_unit_kind != "section"
        or not _frontend_target_view(op.target_selector).target_section
        or not _frontend_target_view(op.target_selector).target_chapter
        or _frontend_target_view(op.target_selector).target_part is not None
    ):
        return None

    cache = _FLAT_BODY_SCOPE_INFERENCE_SCOPE.get()
    cache_key: _PartScopeCompletionCacheKey | None = None
    if cache is not None:
        target = _frontend_target_view(op.target_selector)
        cache_key = _PartScopeCompletionCacheKey(
            amendment_tree_identity=id(muutos_tree),
            source_model_identity=id(source_model) if source_model is not None else None,
            master_tree_identity=id(master.ir) if master is not None else None,
            op_type=str(op.op_type),
            target_unit_kind=str(target.target_unit_kind),
            target_section=target.target_section,
            target_chapter=target.target_chapter,
            target_part=target.target_part,
        )
        found, cached = cache.lookup_part_scope_completion(cache_key)
        if found:
            return cached

    body_scope = _body_scope_for_section_label(
        muutos_tree=muutos_tree,
        section_label=_frontend_target_view(op.target_selector).target_section,
        target_chapter=_frontend_target_view(op.target_selector).target_chapter,
        source_model=source_model,
    )
    if body_scope is None:
        result = None
    else:
        body_part, body_chapter = body_scope
        if (
            not body_part
            or not body_chapter
            or _norm_num_token(body_chapter)
            != _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)
        ):
            result = None
        else:
            result = None
            # A whole-section INSERT into an already-live chapter cannot move
            # that chapter merely because the amendment XML left the section
            # inside an editorial part wrapper.  The live chapter path is the
            # typed structural owner; use it when it is unique and retain the
            # source wrapper only as evidence.  REPLACE keeps the historical
            # body-wrapper lane because its differing part can witness an
            # intentional cross-part relocation.
            if master is not None and op.op_type is OpType.INSERT:
                chapter_paths = tuple(
                    master.provision_index[("chapter", _norm_num_token(_frontend_target_view(op.target_selector).target_chapter))] if ("chapter", _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)) in master.provision_index else ()
                )
                if len(chapter_paths) == 1:
                    live_part = next(
                        (label for kind, label in chapter_paths[0] if kind == "part"),
                        None,
                    )
                    live_chapter = next(
                        (label for kind, label in chapter_paths[0] if kind == "chapter"),
                        None,
                    )
                    if live_part and live_chapter:
                        result = _PartScopeCompletion(
                            part=live_part,
                            chapter=live_chapter,
                            rule_id=FI_LIVE_CHAPTER_OWNER_PART_SCOPE_RULE_ID,
                        )
            if result is None:
                result = _PartScopeCompletion(
                    part=body_part,
                    chapter=body_chapter,
                    rule_id=FI_BODY_PART_SCOPE_FROM_SOURCE_BODY_RULE_ID,
                )
    if cache is not None and cache_key is not None:
        cache.put_part_scope_completion(cache_key, result)
    return result


def _unborn_source_chapter_labels(
    *,
    muutos_tree: etree._Element,
    master: "ReplayState",
) -> set[str]:
    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return set()
    labels: set[str] = set()
    for chapter in body.findall(".//{*}chapter"):
        num_el = chapter.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        chapter_label = _norm_num_token(num_el.text).removesuffix("luku")
        if chapter_label and master.find_chapter(chapter_label) is None:
            labels.add(chapter_label)
    return labels


def _source_chapter_direct_section_count(
    *,
    muutos_tree: etree._Element,
    chapter_label: str,
) -> int:
    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return 0
    for chapter in body.findall(".//{*}chapter"):
        num_el = chapter.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        label = _norm_num_token(num_el.text).removesuffix("luku")
        if label == chapter_label:
            return sum(1 for child in chapter if _direct_child_localname(child) == "section")
    return 0


def _source_body_direct_chapter_count(muutos_tree: etree._Element) -> int:
    body = (
        muutos_tree
        if etree.QName(muutos_tree.tag).localname == "body"
        else muutos_tree.find(".//{*}body")
    )
    if body is None:
        return 0
    return sum(1 for chapter in body.findall(".//{*}chapter") if chapter.find("{*}num") is not None)


def _source_declares_chapter_heading_wave(
    *,
    muutos_tree: etree._Element,
    johto: str,
) -> bool:
    if "luvun otsikko" not in johto or "edelle uusi" not in johto:
        return False
    return _source_body_direct_chapter_count(muutos_tree) >= 2


def _master_has_any_chapter(master: "ReplayState") -> bool:
    stack = [master.ir]
    while stack:
        node = stack.pop()
        if node.kind == IRNodeKind.CHAPTER:
            return True
        stack.extend(reversed(node.children))
    return False


def _rewrite_whole_section_insert_to_operation_part_scope(
    *,
    op: AmendmentOp,
    master: "ReplayState",
    johto: str,
    source_model: "AmendmentSourceModel | None",
) -> AmendmentOp | None:
    """Reconcile a stale chapter carry with an FI source part-only section.

    A Finnish operation body can carry a complete section directly under a
    ``part`` while the ClauseAST scope pass has accidentally carried the
    preceding chapter into that section.  The FI operation source is the
    structural witness here; the payload expression is never used to invent a
    hierarchy.  Restrict the rewrite to a complete section INSERT, require a
    unique source ``(part, no chapter)`` scope, and refuse a clause that really
    names the disputed chapter.  The returned op retains the original source
    target through a typed rewrite witness so strict callers can reject it.
    """
    target = _frontend_target_view(op.target_selector)
    if source_model is None or not _is_whole_section_insert(op):
        return None
    if not target.target_chapter or target.target_part:
        return None
    section_norm = _norm_num_token(target.target_section or "")
    operation_scope = source_model.operation_body_section_wrapper_scope(section_norm)
    if operation_scope is None:
        return None
    source_part, source_chapter = operation_scope
    if not source_part or source_chapter is not None:
        return None
    if _johtolause_explicitly_mentions_chaptered_section_target(
        johto,
        target.target_chapter,
        section_norm,
    ):
        return None

    # A paired payload that proves a conflicting container is a qualification
    # frontier, not permission to let the FI source silently win.  Missing
    # payload scope is acceptable: FI remains the sole structural witness.
    if source_model.payload_tree is not None:
        payload_scope = source_model.body_section_wrapper_scope(section_norm)
        if payload_scope is not None and payload_scope != operation_scope:
            return None

    retained_scope_tags = tuple(
        tag
        for tag in op.scope_provenance_tags
        if tag not in {"chapter_scope_carry_forward", "chapter_scope_from_explicit_chunk"}
    )
    scope_tags = tuple(
        dict.fromkeys((*retained_scope_tags, _OPERATION_SOURCE_PART_SCOPE_TAG))
    )
    rewritten_lo = op.lo
    if rewritten_lo is not None:
        rewritten_lo = _lo_with_path_update(
            rewritten_lo,
            part=source_part,
            chapter=None,
        )
        rewritten_lo = dc_replace(
            rewritten_lo,
            provenance_tags=tuple(
                dict.fromkeys(

                        tag
                        for tag in rewritten_lo.provenance_tags
                        if tag
                        not in {
                            "chapter_scope_carry_forward",
                            "chapter_scope_from_explicit_chunk",
                        }

                )
            )
            + (_OPERATION_SOURCE_PART_SCOPE_TAG,),
            witness_rule_id=FI_OPERATION_SOURCE_PART_SCOPE_WITHOUT_CHAPTER_RULE_ID,
        )
    return dc_replace(
        op,
        **replace_target(
            op,
            target_part=source_part,
            target_chapter=None,
        ),
        scope_provenance_tags=scope_tags,
        scope_confidence=ScopeConfidence(
            tag=FI_OPERATION_SOURCE_PART_SCOPE_WITHOUT_CHAPTER_RULE_ID,
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter=None,
        ),
        witness_rule_id=FI_OPERATION_SOURCE_PART_SCOPE_WITHOUT_CHAPTER_RULE_ID,
        lo=rewritten_lo,
    )


def _infer_letter_suffix_descendant_scope_from_stem_host(
    *,
    op: AmendmentOp,
    master: "ReplayState",
    source_model: "AmendmentSourceModel | None",
) -> tuple[str | None, str] | None:
    """Bind a partial letter-suffix edit to its unique live numeric stem.

    Some Finnish acts edit ``N a/g §`` by intro/item without repeating the
    chapter.  The amendment body is a flat source surface in that family, so
    its direct wrapper cannot provide chapter scope.  A unique live ``N §``
    stem is a typed structural host, however; use it only for a suffix target
    whose own section is absent and whose FI source expression is uniquely
    flat.  This is deliberately separate from the whole-section insert rule.
    """
    if source_model is None:
        return None
    if _frontend_target_view(op.target_selector).target_unit_kind != "section":
        return None
    if op.op_type not in {OpType.REPLACE, OpType.REPEAL, OpType.INSERT}:
        return None
    if _frontend_target_view(op.target_selector).target_chapter is not None or _frontend_target_view(op.target_selector).target_part is not None:
        return None
    if not (
        _frontend_target_view(op.target_selector).target_paragraph is not None
        or bool(_frontend_target_view(op.target_selector).target_item)
        or bool(_frontend_target_view(op.target_selector).target_special)
    ):
        return None
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
    match = _LETTER_SUFFIX_SECTION_RE.fullmatch(section_norm)
    if match is None:
        return None
    if master.find_section_path(section_norm, None, None) is not None:
        return None
    source_scope = source_model.operation_body_section_wrapper_scope(section_norm)
    if source_scope is None or source_scope != (None, None):
        return None
    stem_norm = match.group("stem")
    stem_path = master.find_section_path(stem_norm, None, None)
    if stem_path is None or section_norm in master.duplicate_section_labels:
        return None
    chapter = next((label for kind, label in stem_path if kind == "chapter"), None)
    if not chapter:
        return None
    part = next((label for kind, label in stem_path if kind == "part"), None)
    # The FI source must carry the exact suffix section; do not infer from a
    # stem-only johto mention when the body has no corresponding payload.
    if not source_model.body_has_section(section_norm):
        return None
    return part, chapter


def _strip_impossible_chapter_scope_for_bare_body_section_op(
    *,
    op: AmendmentOp,
    sibling_ops: Sequence[AmendmentOp] = (),
    muutos_tree: "etree._Element",
    master: "ReplayState",
    johto: str = "",
    source_model: "AmendmentSourceModel | None" = None,
    live_master_has_any_chapter: bool | None = None,
) -> AmendmentOp | None:
    """Clear chapter scope when the live statute proves a bare section target.

    This guards against parent-title leakage like ``rikoslain 1 luvun 7 §`` being
    misread as chapter scope for the amended statute itself, and stale source
    body wrappers that place an already-live root section under an unrelated
    chapter. We only clear the chapter when the amendment body or live target
    path proves a bare top-level section.
    """
    target = _frontend_target_view(op.target_selector)
    if target.target_unit_kind != "section" or not target.target_section or not target.target_chapter:
        return None
    # The body witness can only prove an unchaptered target when the live
    # statute has no chapters at all.  Once a chapter exists, the remaining
    # admissible proof below is entirely live-path based; avoid rebuilding the
    # source-model wrapper query for every op in that common case.  This is a
    # performance guard only: it does not widen the live resolver or change
    # the authority boundary.
    master_has_any_chapter = (
        _master_has_any_chapter(master)
        if live_master_has_any_chapter is None
        else live_master_has_any_chapter
    )
    body_scope = (
        _body_scope_for_section_label(
            muutos_tree=muutos_tree,
            section_label=_frontend_target_view(op.target_selector).target_section,
            source_model=source_model,
        )
        if not master_has_any_chapter
        else None
    )
    section_norm = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    has_descendant_target = (
        _frontend_target_view(op.target_selector).target_paragraph is not None
        or _frontend_target_view(op.target_selector).target_item is not None
        or _frontend_target_view(op.target_selector).target_special is not None
    )
    scoped_path = master.find_section_path(section_norm, _frontend_target_view(op.target_selector).target_chapter, _frontend_target_view(op.target_selector).target_part)
    live_path = master.find_section_path(section_norm, None, _frontend_target_view(op.target_selector).target_part)
    if live_path is None and _frontend_target_view(op.target_selector).target_part is not None:
        live_path = master.find_section_path(section_norm, None, None)
    live_chapter = (
        next((label for kind, label in live_path if kind == "chapter"), None)
        if live_path is not None
        else None
    )
    live_path_proves_unchaptered = (
        live_path is not None
        and live_chapter is None
        and scoped_path is None
        and section_norm not in master.duplicate_section_labels
        and not has_descendant_target
        and op.op_type in {OpType.REPLACE, OpType.REPEAL}
        and not any(
            _frontend_target_view(sibling.target_selector).target_unit_kind == "chapter"
            and _norm_num_token(_frontend_target_view(sibling.target_selector).target_section or "") == _norm_num_token(_frontend_target_view(op.target_selector).target_chapter)
            for sibling in sibling_ops
        )
    )
    body_proves_unchaptered = not master_has_any_chapter and body_scope == (None, None)
    if not body_proves_unchaptered and not (
        live_path_proves_unchaptered
        and not _johtolause_explicitly_mentions_chaptered_section_target(
            johto,
            target.target_chapter,
            target.target_section,
        )
    ):
        return None
    retained_scope_tags = tuple(
        tag for tag in op.scope_provenance_tags if tag != "chapter_scope_carry_forward"
    )
    retained_lo = op.lo
    if retained_lo is not None:
            retained_lo = dc_replace(
                _lo_with_path_update(retained_lo, chapter=None),
                provenance_tags=tuple(
                    tag for tag in retained_lo.provenance_tags if tag != "chapter_scope_carry_forward"
                ),
            )
    return dc_replace(
        op,
        **replace_target(op, target_chapter=None),
        scope_confidence=normalize_scope_confidence(None, resolved_chapter=None),
        scope_provenance_tags=retained_scope_tags,
        lo=retained_lo,
    )


def _retarget_stale_body_scope_for_section_op(
    *,
    op: AmendmentOp,
    muutos_tree: "etree._Element",
    master: "ReplayState",
    johto: str = "",
    source_model: "AmendmentSourceModel | None" = None,
) -> tuple[str | None, str | None] | None:
    """Retarget stale body-derived scope to the unique live section path.

    Some amendment XML wraps section payloads in an outdated chapter container
    even though the live statute has already rehomed those sections elsewhere.
    Only retarget when:
    - the op already carries chapter scope,
    - the scope came from a bounded explicit source, rewrite lane, or body-scope
      carry-forward lane,
    - the scoped live section does not exist, and
    - the amendment body uniquely places the section under a different part /
      chapter family that resolves to one live section path.
    """
    target = _frontend_target_view(op.target_selector)
    scope_witness = projection_scope_confidence(
        scope_confidence=op.scope_confidence,
        scope_provenance_tags=op.scope_provenance_tags,
        resolved_chapter=target.target_chapter,
    )
    if (
        target.target_unit_kind != "section"
        or not target.target_section
        or not target.target_chapter
        or (
            scope_witness is not None
            and scope_witness.source
            not in {
                ScopeResolutionSource.CARRY_FORWARD,
                ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
                ScopeResolutionSource.EXPLICIT_CHUNK,
            }
        )
    ):
        return None

    section_label = _norm_num_token(target.target_section)
    scoped_path = master.find_section_path(section_label, target.target_chapter, target.target_part)
    if scoped_path is not None:
        return None
    if target.target_chapter and section_label in _same_label_move_sections_for_chapter(johto, target.target_chapter):
        # PEG/clause-surface already owns explicit same-label move destinations
        # like "29 e §, joka samalla siirretään 5 b lukuun". If the live tree
        # still has the old same-labeled section under another chapter, that is
        # evidence of a pending move, not license to rewrite the target back to
        # the old host.
        return None
    if section_label in master.duplicate_section_labels and master.find_section_path(
        section_label,
        target.target_chapter,
        None,
    ) is None:
        # A globally duplicated label is still admissible when the typed
        # chapter-scoped resolver proves exactly one direct live match.  Keep
        # the broad duplicate guard for genuinely ambiguous chapter pairs.
        return None

    body_scope = _body_scope_for_section_label(
        muutos_tree=muutos_tree,
        section_label=section_label,
        # A stale part wrapper is the narrowed recovery lane that needs the
        # chapter-qualified source lookup (for example a section body still
        # wrapped under its former part).  When the part facet is absent, keep
        # the incumbent unique-body inference: the explicit chapter may itself
        # be stale and the source wrapper is the witness that identifies the
        # live relocation.
        target_chapter=(
            target.target_chapter
            if target.target_part is not None
            else None
        ),
        source_model=source_model,
    )
    if body_scope is None:
        return None

    body_part, body_chapter = body_scope
    if (
        scope_witness is not None
        and scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
        and op.op_type == OpType.INSERT
        and _frontend_target_view(op.target_selector).target_paragraph is None
        and not _frontend_target_view(op.target_selector).target_item
        and not _frontend_target_view(op.target_selector).target_special
    ):
        # Explicit chunk scope is source-owned. Do not rehome a whole-section
        # insert merely because the body wrapper resembles an existing live
        # section's chapter.
        return None
    if (
        op.op_type == OpType.INSERT
        and _frontend_target_view(op.target_selector).target_paragraph is None
        and not _frontend_target_view(op.target_selector).target_item
        and not _frontend_target_view(op.target_selector).target_special
        and body_chapter == _frontend_target_view(op.target_selector).target_chapter
        and body_part == _frontend_target_view(op.target_selector).target_part
    ):
        # A whole-section INSERT whose amendment body already agrees with the
        # explicit source scope is creating a new section there. A same-labeled
        # section elsewhere in the old live tree is not license to hijack the
        # insert into that existing chapter.
        return None

    # A whole-section REPLACE/REPEAL can carry a stale part wrapper even when
    # the chapter/section pair has one unique live home under another part.
    # Resolve that exact pair through the typed scoped resolver (which refuses
    # duplicate matches) before consulting the body-part fallback below. This
    # is a bounded rehoming of the already-named target, not a broad label
    # search, and it preserves the source body scope as witness metadata.
    if (
        op.op_type in {OpType.REPLACE, OpType.REPEAL}
        and not (
            scope_witness is not None
            and scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
        )
        and "chapter_scope_from_explicit_chunk" not in op.scope_provenance_tags
        and _frontend_target_view(op.target_selector).target_paragraph is None
        and not _frontend_target_view(op.target_selector).target_item
        and not _frontend_target_view(op.target_selector).target_special
    ):
        chapter_scoped_live_path = master.find_section_path(
            section_label,
            _frontend_target_view(op.target_selector).target_chapter,
            None,
        )
        if chapter_scoped_live_path is not None:
            live_part = next(
                (label for kind, label in chapter_scoped_live_path if kind == "part"),
                None,
            )
            live_chapter = next(
                (label for kind, label in chapter_scoped_live_path if kind == "chapter"),
                None,
            )
            if live_chapter and (
                live_chapter != _frontend_target_view(op.target_selector).target_chapter
                or live_part != _frontend_target_view(op.target_selector).target_part
            ):
                return live_part, live_chapter

    live_path = master.find_section_path(section_label, body_chapter, body_part)
    if live_path is None:
        live_path = master.find_section_path(section_label, None, body_part)
    if live_path is None:
        return None

    live_part = next((label for kind, label in live_path if kind == "part"), None)
    live_chapter = next((label for kind, label in live_path if kind == "chapter"), None)
    if not live_chapter or (live_chapter == _frontend_target_view(op.target_selector).target_chapter and live_part == _frontend_target_view(op.target_selector).target_part):
        return None
    return live_part, live_chapter


# ---------------------------------------------------------------------------
# _enrich_ops_from_amendment_tree
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _AmendmentTreeMetadata:
    source_issue_date: date | None
    source_title: str
    effective_date: date | None
    expiry_date: date | None
    provision_expiry_overrides: tuple[TemporaryProvisionExpiryOverride, ...]
    section_expiry_overrides: tuple[TemporarySectionExpiryOverride, ...]
    source_language_witness: SourceExpressionLanguageWitness | None
    # Byte-level anchor of the source clause in the raw amendment bytes, when a
    # verbatim contiguous span exists; None (fail-loud) otherwise. Stamped by
    # the acquisition stage, which owns the raw bytes + chosen operative text.
    source_anchor: "SourceAnchor | None" = None


def _amendment_tree_metadata(
    *,
    amendment_id: str,
    muutos_tree: "etree._Element",
) -> _AmendmentTreeMetadata:
    raw_text = etree.tostring(muutos_tree, method="text", encoding="unicode")
    return _AmendmentTreeMetadata(
        source_issue_date=_statute_issue_date(muutos_tree),
        source_title=_tree_title(muutos_tree),
        effective_date=_amendment_effective_date(muutos_tree),
        expiry_date=_amendment_expiry_date(muutos_tree, raw_text=raw_text),
        provision_expiry_overrides=_temporary_provision_expiry_overrides(
            muutos_tree,
            amendment_id,
            raw_text=raw_text,
        ),
        section_expiry_overrides=_temporary_section_expiry_overrides(
            muutos_tree,
            amendment_id,
            raw_text=raw_text,
        ),
        source_language_witness=source_expression_language_witness(muutos_tree),
    )


def _cited_operative_list_context_span(
    evidence: ClauseParserEvidenceTape, start: int, end: int, clause_text: str,
) -> tuple[int, int] | None:
    """Find an interior substitution list member repeated in attached provenance."""
    tokens = evidence.parser_tokens
    if (
        start == 0 or end == len(tokens)
        or tokens[start - 1].cat not in {"COMMA", "CONJ"}
        or tokens[end].cat not in {"COMMA", "CONJ"}
    ):
        return None
    head = next(
        (i for i in range(start - 1, -1, -1) if tokens[i].cat == "VERB" or tokens[i].char_start < 0),
        None,
    )
    if head is None or head + 2 >= start:
        return None
    verb = tokens[head]
    if verb.cat != "VERB" or verb.text != "muutetaan":
        return None
    boundary = next(
        (i for i in range(end, len(tokens)) if tokens[i].cat == "VERB" or tokens[i].char_start < 0),
        len(tokens),
    )
    if not end + 1 < boundary < len(tokens) or tokens[boundary].cat != "PROVENANCE_SPAN":
        return None

    text = evidence.parser_text
    after_provenance = next(
        (token.char_start for token in tokens[boundary + 1:] if token.char_start >= 0),
        len(text),
    )
    if clause_text not in text[tokens[boundary - 1].char_end:after_provenance]:
        return None
    # Verify the complete byte run after the verb, including the other members
    # and the provenance itself. The next parser verb belongs to the next run.
    context_end = next(
        (token.char_start for token in tokens[boundary + 1:] if token.cat == "VERB"),
        len(text),
    )
    return tokens[head + 1].char_start, context_end


def _source_anchor_for_cited_operative_list(
    *, source_artifact_id: str, source_bytes: bytes, context_text: str,
    member_prefix: str, clause_text: str,
) -> SourceAnchor | None:
    """Bind the exact context to the text tail of one operative XML verb."""
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandSourceOccurrenceError,
        extract_xml_physical_spans,
    )

    context = context_text.encode("utf-8")
    if context not in source_bytes:
        return None
    try:
        tree = parse_corpus_xml(source_bytes)
    except etree.XMLSyntaxError:
        return None
    formulas = cast(list[etree._Element], tree.xpath("//*[local-name()='formula' and @name='enactingClause']"))
    if len(formulas) != 1 or not _metadata_is_supported_formula(formulas[0]):
        return None
    blocks = cast(list[etree._Element], formulas[0].xpath(
        "./*[local-name()='blockContainer']/*[local-name()='block' and @name='substitutions']"
    ))
    if len(blocks) != 1 or len(blocks[0]) != 1 or (blocks[0].text or "").strip():
        return None
    verb = blocks[0][0]
    if (
        not isinstance(verb.tag, str) or etree.QName(verb).localname != "i"
        or len(verb) or (verb.text or "").strip() != "muutetaan"
        or (verb.tail or "").strip() != context_text
    ):
        return None
    try:
        spans = extract_xml_physical_spans(
            source_bytes, xml_paths=frozenset({_metadata_source_xml_path(verb)}),
        )
    except FinlandSourceOccurrenceError:
        return None
    if len(spans) != 1:
        return None
    (span,) = spans
    tail_start = span.byte_offset + span.byte_len
    while source_bytes[tail_start:tail_start + 1] in (b" ", b"\t", b"\r", b"\n"):
        tail_start += 1
    if not source_bytes.startswith(context, tail_start):
        return None

    offset = tail_start + len(member_prefix.encode("utf-8"))
    member = clause_text.encode("utf-8")
    quote = source_bytes[offset:offset + len(member)]
    if quote != member:
        return None
    return SourceAnchor(
        source_artifact_id=source_artifact_id,
        byte_offset=offset,
        byte_len=len(quote),
        quote_hash="sha256:" + hashlib.sha256(quote).hexdigest(),
    )


def _source_anchor_from_parse_witness_uncached(
    *,
    source_artifact_id: str,
    source_bytes: bytes | None,
    parse_witness: ParseWitness | None,
    parser_evidence: ClauseParserEvidenceTape | None,
) -> "SourceAnchor | None":
    """Project one typed parser span onto a unique raw-source byte span.

    ``ParseWitness.source_span`` is already owned by the canonical clause
    parser. Map its token coordinates back to the parser's normalized character
    tape and verify the exact bytes in the artifact. A list member repeated in
    its attached provenance first requires an exact operative XML text tail;
    a unique quote alone could be the citation. Other repeated quotes may use
    the immediately preceding parser-owned citation context. None of these
    routes projects an anchor across XML markup.
    """
    if (
        type(source_artifact_id) is not str
        or not source_artifact_id.strip()
        or type(source_bytes) is not bytes
        or not source_bytes
        or parse_witness is None
        or parser_evidence is None
        or parse_witness.source_span is None
    ):
        return None
    start, end = parse_witness.source_span
    if (
        type(start) is not int
        or type(end) is not int
        or start < 0
        or end <= start
        or end > len(parser_evidence.parser_tokens)
    ):
        return None
    selected = list(parser_evidence.parser_tokens[start:end])
    # Annotation sentinels (for example [END]) intentionally have no character
    # offsets.  They may bound an otherwise exact witness, but an interior
    # sentinel would make the projected source phrase discontinuous, so refuse
    # that case rather than splice around it.
    while selected and selected[0].char_start < 0:
        selected.pop(0)
    while selected and selected[-1].char_start < 0:
        selected.pop()
    if not selected or any(
        token.char_start < 0 or token.char_end <= token.char_start
        for token in selected
    ):
        return None
    char_start = selected[0].char_start
    char_end = selected[-1].char_end
    if (
        char_start < 0
        or char_end <= char_start
        or char_end > len(parser_evidence.parser_text)
    ):
        return None
    parser_text = parser_evidence.parser_text
    clause_text = parser_text[char_start:char_end]
    if not clause_text:
        return None
    if parse_witness.rule_id == "fi.section_ref" and parser_text.find(clause_text, char_end) >= 0:
        context_span = _cited_operative_list_context_span(parser_evidence, start, end, clause_text)
        if context_span is not None:
            context_start, context_end = context_span
            if not 0 <= context_start <= char_start < char_end <= context_end <= len(parser_text):
                return None
            context_text = parser_text[context_start:context_end].rstrip()
            if parser_text.find(context_text) != context_start or parser_text.find(context_text, context_start + 1) >= 0:
                return None
            # A failed contextual proof cannot fall through to the citation.
            return _source_anchor_for_cited_operative_list(
                source_artifact_id=source_artifact_id,
                source_bytes=source_bytes,
                context_text=context_text,
                member_prefix=parser_text[context_start:char_start],
                clause_text=clause_text,
            )
    anchor = compute_source_anchor(
        source_artifact_id=source_artifact_id,
        raw_bytes=source_bytes,
        clause_text=clause_text,
    )
    if anchor is not None:
        return anchor

    # A repeated operative citation such as ``3 ja 4 §`` can be disambiguated
    # by the canonical parser's immediately preceding citation token.  The
    # parser token stream has already typed that token as CITE; this projection
    # only removes the closing ``)`` that belongs to the source XML wrapper so
    # the exact citation bytes can be reverified in the raw artifact.  Any
    # other preceding shape remains fail-closed until its grammar owner can
    # provide an equally exact context production.
    preceding = [
        token
        for token in parser_evidence.raw_tokens
        if token.cat == "CITE"
        and token.char_start >= 0
        and token.char_end > token.char_start
        and token.char_end <= char_start
    ]
    if not preceding:
        return None
    context_token = max(preceding, key=lambda token: token.char_end)
    if any(
        token.char_start >= context_token.char_end
        and token.char_end <= char_start
        and token.char_end > token.char_start
        for token in parser_evidence.raw_tokens
    ):
        return None
    preceding_context_text = context_token.text.removesuffix(")")
    if not preceding_context_text:
        return None
    return compute_source_anchor_after_unique_context(
        source_artifact_id=source_artifact_id,
        raw_bytes=source_bytes,
        clause_text=clause_text,
        preceding_context_text=preceding_context_text,
    )


def _source_anchor_from_parse_witness(
    *,
    source_artifact_id: str,
    source_bytes: bytes | None,
    parse_witness: ParseWitness | None,
    parser_evidence: ClauseParserEvidenceTape | None,
    source_sha256: str | None = None,
    parser_text_sha256: str | None = None,
) -> "SourceAnchor | None":
    """Reuse one exact typed-span→raw-byte evidence projection.

    The cache is entered only when both content digests are supplied by the
    owning enrichment call.  Callers that do not have those detached
    identities retain the fail-closed uncached path.  A cached ``None`` is a
    real negative proof (ambiguous/missing source anchor), not a permission to
    retry with a raw-text fallback.
    """

    source_span = parse_witness.source_span if parse_witness is not None else None
    cacheable = (
        type(source_sha256) is str
        and bool(source_sha256)
        and type(parser_text_sha256) is str
        and bool(parser_text_sha256)
        and source_span is not None
    )
    if not cacheable:
        return _source_anchor_from_parse_witness_uncached(
            source_artifact_id=source_artifact_id,
            source_bytes=source_bytes,
            parse_witness=parse_witness,
            parser_evidence=parser_evidence,
        )
    key = _SourceAnchorCacheKey(
        source_artifact_id=source_artifact_id,
        source_sha256=cast(str, source_sha256),
        parser_text_sha256=cast(str, parser_text_sha256),
        source_span=source_span,
    )
    if key in _source_anchor_cache:
        _source_anchor_cache.move_to_end(key)
        return _source_anchor_cache[key]
    result = _source_anchor_from_parse_witness_uncached(
        source_artifact_id=source_artifact_id,
        source_bytes=source_bytes,
        parse_witness=parse_witness,
        parser_evidence=parser_evidence,
    )
    _source_anchor_cache[key] = result
    _source_anchor_cache.move_to_end(key)
    while len(_source_anchor_cache) > _SOURCE_ANCHOR_CACHE_MAX:
        _source_anchor_cache.popitem(last=False)
    return result


def _enrich_ops_from_amendment_tree(
    ops: list[AmendmentOp],
    amendment_id: str,
    muutos_tree: "etree._Element",
    master: "ReplayState | None" = None,
    johto: str = "",
    base_ir: IRNode | None = None,
    parent_id: str = "",
    metadata: _AmendmentTreeMetadata | None = None,
    source_model: "AmendmentSourceModel | None" = None,
    target_version_binding_product: _TargetVersionBindingProduct | None = None,
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> list[AmendmentOp]:
    """Stamp source-statute metadata (date, title, expiry) onto every op.

    Pure ``(ops, amendment_id, tree) -> ops`` transform.  The lxml tree is read-only.
    """
    metadata = metadata or _amendment_tree_metadata(
        amendment_id=amendment_id,
        muutos_tree=muutos_tree,
    )
    source_issue_date = metadata.source_issue_date
    source_title = metadata.source_title
    eff_date = metadata.effective_date
    expiry_date = metadata.expiry_date
    provision_expiry_overrides = metadata.provision_expiry_overrides
    section_expiry_overrides = metadata.section_expiry_overrides
    # Only stamp the expiry on op_source when the amendment has WHOLE-ACT expiry
    # ("Tämä laki on voimassa N päivään ...").  When the expiry is section-scoped
    # ("Lain 43 a—43 c § ovat voimassa ..."), op_source.expires must remain empty
    # so that permanently-modified sections (e.g. 16 §, 18 §, 20 §, 21 § in
    # 2012/991) do not get an erroneous expires stamp.  The section-scoped expiry
    # is applied per-section via the section_expiry_override block below.
    _section_scoped_expiry = any(
        override.target_mid == amendment_id for override in section_expiry_overrides
    ) or any(target.target_mid == amendment_id for target in provision_expiry_overrides)
    op_source = OperationSource(
        statute_id=amendment_id,
        title=source_title,
        enacted=source_issue_date.isoformat() if source_issue_date else "",
        effective=eff_date.isoformat() if eff_date else "",
        raw_text=johto.strip(),
        source_anchor=metadata.source_anchor,
        # _amendment_expiry_date returns the prose-inclusive last in-force day;
        # the kernel `expires` field is an exclusive cutoff, so convert here.
        expires=(
            ""
            if _section_scoped_expiry
            else (expires_on_from_valid_until(expiry_date).isoformat() if expiry_date else "")
        ),
    )
    source_bytes = source_model.source_bytes if source_model is not None else None
    source_sha256 = (
        source_model.source_digest.digest
        if source_model is not None
        and source_model.source_digest is not None
        else None
    )
    parser_evidence_ready = parser_evidence is not None
    parser_text_sha256 = (
        hashlib.sha256(parser_evidence.parser_text.encode("utf-8")).hexdigest()
        if parser_evidence is not None
        else None
    )

    def _source_for_scoped_op(scoped_op: AmendmentOp) -> OperationSource:
        nonlocal parser_evidence, parser_evidence_ready, parser_text_sha256
        if (
            source_bytes is None
            or not johto
            or scoped_op.lo is None
            or scoped_op.lo.parse_witness is None
        ):
            return op_source
        if not parser_evidence_ready:
            parser_evidence_ready = True
            parser_evidence = prepare_clause_parser_evidence(johto)
            parser_text_sha256 = hashlib.sha256(
                parser_evidence.parser_text.encode("utf-8")
            ).hexdigest()
        anchor = _source_anchor_from_parse_witness(
            source_artifact_id=amendment_id,
            source_bytes=source_bytes,
            parse_witness=scoped_op.lo.parse_witness,
            parser_evidence=parser_evidence,
            source_sha256=source_sha256,
            parser_text_sha256=parser_text_sha256,
        )
        if anchor is None:
            return op_source
        return dc_replace(op_source, source_anchor=anchor)

    enriched = []
    renumbered_section_labels_away = _renumbered_section_labels_away(ops)
    last_inferred_section_norm: str | None = None
    last_inferred_section_chapter: str | None = None
    last_inferred_section_part: str | None = None
    heading_scope_source_model = source_model
    live_master_has_any_chapter = (
        _master_has_any_chapter(master) if master is not None else None
    )
    for op in ops:
        scoped_op = op
        body_scoped = False
        if master is not None:
            source_part_rewrite = _rewrite_whole_section_insert_to_operation_part_scope(
                op=scoped_op,
                master=master,
                johto=johto,
                source_model=source_model,
            )
            stripped_op = (
                source_part_rewrite
                if source_part_rewrite is not None
                else _strip_impossible_chapter_scope_for_bare_body_section_op(
                    op=scoped_op,
                    sibling_ops=ops,
                    muutos_tree=muutos_tree,
                    master=master,
                    johto=johto,
                    source_model=source_model,
                    live_master_has_any_chapter=live_master_has_any_chapter,
                )
            )
            if stripped_op is not None:
                scoped_op = stripped_op
            scope_witness = projection_scope_confidence(
                scope_confidence=scoped_op.scope_confidence,
                scope_provenance_tags=scoped_op.scope_provenance_tags,
                resolved_chapter=_frontend_target_view(scoped_op.target_selector).target_chapter,
            )
            if (
                scoped_op.op_type == OpType.INSERT
                and _frontend_target_view(scoped_op.target_selector).target_unit_kind == "section"
                and _frontend_target_view(scoped_op.target_selector).target_chapter is not None
                and (
                    _frontend_target_view(scoped_op.target_selector).target_paragraph is not None
                    or _frontend_target_view(scoped_op.target_selector).target_item is not None
                    or _frontend_target_view(scoped_op.target_selector).target_special is not None
                )
                and scope_witness is not None
                and scope_witness.source is ScopeResolutionSource.CARRY_FORWARD
            ):
                carry_forward_host = master.find_section_path(
                    _norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section or ""),
                    _frontend_target_view(scoped_op.target_selector).target_chapter,
                    _frontend_target_view(scoped_op.target_selector).target_part,
                )
                if carry_forward_host is None:
                    retained_scope_tags = tuple(
                        tag for tag in scoped_op.scope_provenance_tags if tag != "chapter_scope_carry_forward"
                    )
                    retained_lo = scoped_op.lo
                    if retained_lo is not None:
                        retained_lo = dc_replace(
                            _lo_with_path_update(retained_lo, chapter=None),
                            provenance_tags=tuple(
                                tag for tag in retained_lo.provenance_tags if tag != "chapter_scope_carry_forward"
                            ),
                        )
                    scoped_op = dc_replace(
                        scoped_op,
                        **replace_target(scoped_op, target_chapter=None),
                        scope_confidence=normalize_scope_confidence(None, resolved_chapter=None),
                        scope_provenance_tags=retained_scope_tags,
                        lo=retained_lo,
                    )
                    scope_witness = projection_scope_confidence(
                        scope_confidence=scoped_op.scope_confidence,
                        scope_provenance_tags=scoped_op.scope_provenance_tags,
                        resolved_chapter=_frontend_target_view(scoped_op.target_selector).target_chapter,
                    )
            inferred_part = None
            inferred_chapter = None
            inferred_rule_id = "fi_body_chapter_scope_from_source_body"
            completed_part_scope = _source_body_part_scope_completion(
                op=scoped_op,
                muutos_tree=muutos_tree,
                source_model=source_model,
                master=master,
            )
            if completed_part_scope is not None:
                inferred_part = completed_part_scope.part
                inferred_chapter = completed_part_scope.chapter
                inferred_rule_id = completed_part_scope.rule_id
            if inferred_chapter is None and (
                _frontend_target_view(scoped_op.target_selector).target_chapter is None or (
                scoped_op.op_type == OpType.INSERT
                and _frontend_target_view(scoped_op.target_selector).target_unit_kind == "section"
                and _frontend_target_view(scoped_op.target_selector).target_paragraph is None
                and _frontend_target_view(scoped_op.target_selector).target_item is None
                and _frontend_target_view(scoped_op.target_selector).target_special is None
                and scope_witness is not None
                and scope_witness.source
                in {
                    ScopeResolutionSource.CARRY_FORWARD,
                    ScopeResolutionSource.EXPLICIT_CHUNK,
                    ScopeResolutionSource.LIVE_STEM_HOST,
                }
                )
            ):
                reinstated_scope = _infer_flat_reinstated_section_scope_from_base(
                    op=scoped_op,
                    muutos_tree=muutos_tree,
                    master=master,
                    base_ir=base_ir,
                    johto=johto,
                    amendment_id=amendment_id,
                    parent_id=parent_id,
                    source_model=source_model,
                    parse_totality_policy=parse_totality_policy,
                )
                if reinstated_scope is not None:
                    inferred_part, inferred_chapter = reinstated_scope
                    inferred_rule_id = "fi_reinstated_section_scope_from_prior_repeal_address"
                if inferred_chapter is None:
                    corroborated_body_scope = _infer_corroborated_body_scope_for_live_stem_insert(
                        op=scoped_op,
                        ops=ops,
                        master=master,
                        source_model=source_model,
                    )
                    if corroborated_body_scope is not None:
                        inferred_part, inferred_chapter = corroborated_body_scope
                        inferred_rule_id = "fi_live_stem_scope_overridden_by_corroborated_source_body"
                if inferred_chapter is None:
                    inferred_chapter = _infer_letter_suffix_insert_chapter_from_stem_host(
                        op=scoped_op,
                        muutos_tree=muutos_tree,
                        master=master,
                        source_model=source_model,
                    )
                    inferred_rule_id = "fi_letter_suffix_insert_scope_from_stem_host"
                if inferred_chapter is None:
                    stem_scope = _infer_letter_suffix_descendant_scope_from_stem_host(
                        op=scoped_op,
                        master=master,
                        source_model=source_model,
                    )
                    if stem_scope is not None:
                        inferred_part, inferred_chapter = stem_scope
                        inferred_rule_id = (
                            FI_LETTER_SUFFIX_DESCENDANT_SCOPE_FROM_STEM_RULE_ID
                        )
                if inferred_chapter is None and not _is_whole_section_insert(scoped_op):
                    inferred_chapter = _infer_unique_live_section_chapter_scope(
                        op=scoped_op,
                        master=master,
                    )
                    if inferred_chapter is not None:
                        inferred_rule_id = (
                            "fi_unique_live_section_chapter_scope"
                            if master.find_section_path(
                                _norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section or ""),
                                inferred_chapter,
                                _frontend_target_view(scoped_op.target_selector).target_part,
                            )
                            is not None
                            else "fi_letter_suffix_stem_host_chapter_scope"
                        )
                if inferred_chapter is None:
                    if heading_scope_source_model is None:
                        from lawvm.finland.source_model import AmendmentSourceModel

                        heading_scope_source_model = AmendmentSourceModel.from_tree(muutos_tree)
                    heading_scope = _infer_duplicate_section_scope_from_source_heading(
                        op=scoped_op,
                        master=master,
                        source_model=heading_scope_source_model,
                    )
                    if heading_scope is not None:
                        inferred_part, inferred_chapter = heading_scope
                        inferred_rule_id = "fi_duplicate_section_scope_from_source_heading"
                if inferred_chapter is None:
                    recodification_vacated_scope = _infer_recodification_vacated_insert_scope(
                        op=scoped_op,
                        ops=ops,
                        master=master,
                        source_model=source_model,
                        renumbered_section_labels=renumbered_section_labels_away,
                    )
                    if recodification_vacated_scope is not None:
                        inferred_part, inferred_chapter = recodification_vacated_scope
                        inferred_rule_id = "fi_recodification_vacated_insert_scope"
                    else:
                        inferred_chapter = _body_chapter_scope_for_section_op(
                            op=scoped_op,
                            muutos_tree=muutos_tree,
                            master=master,
                            johto=johto,
                            source_model=source_model,
                        )
                        inferred_rule_id = "fi_body_chapter_scope_from_source_body"
                if inferred_chapter is None:
                    inferred_chapter = _infer_flat_body_insert_chapter_from_bracketing_live_siblings(
                        op=scoped_op,
                        muutos_tree=muutos_tree,
                        master=master,
                    )
                    inferred_rule_id = "fi_flat_body_insert_scope_from_bracketing_live_siblings"
                if inferred_chapter is None:
                    inferred_chapter = _infer_flat_body_replace_chapter_from_live_section_gap(
                        op=scoped_op,
                        muutos_tree=muutos_tree,
                        master=master,
                    )
                    inferred_rule_id = "fi_flat_body_replace_scope_from_live_section_gap"
                if inferred_chapter is None:
                    sibling_scope = _infer_flat_body_replace_scope_from_bracketing_live_siblings(
                        op=scoped_op,
                        muutos_tree=muutos_tree,
                        master=master,
                    )
                    if sibling_scope is not None:
                        inferred_part, inferred_chapter = sibling_scope
                        inferred_rule_id = "fi_flat_body_replace_scope_from_bracketing_live_siblings"
                if (
                    inferred_chapter is None
                    and _is_whole_section_insert(scoped_op)
                    and _frontend_target_view(scoped_op.target_selector).target_chapter is None
                    and _frontend_target_view(scoped_op.target_selector).target_part == last_inferred_section_part
                    and last_inferred_section_chapter is not None
                    and _source_body_has_flat_whole_section(
                        muutos_tree=muutos_tree,
                        section_norm=_norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section),
                        target_part=_frontend_target_view(scoped_op.target_selector).target_part,
                    )
                    and _is_letter_suffix_section_family_continuation(
                        last_inferred_section_norm,
                        _norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section),
                    )
                ):
                    inferred_chapter = last_inferred_section_chapter
                    inferred_rule_id = "fi_flat_body_insert_scope_from_base_family_continuation"
            if inferred_chapter is not None:
                body_scoped = True
                inferred_scope_tag = (
                    _LETTER_SUFFIX_STEM_SCOPE_TAG
                    if inferred_rule_id == FI_LETTER_SUFFIX_DESCENDANT_SCOPE_FROM_STEM_RULE_ID
                    else "chapter_scope_carry_forward"
                )
                scoped_op = _add_inferred_section_chapter_scope(
                    scoped_op,
                    part=inferred_part,
                    chapter=inferred_chapter,
                    rule_id=inferred_rule_id,
                    scope_tag=inferred_scope_tag,
                    scope_source=(
                        ScopeResolutionSource.LIVE_STEM_HOST
                        if inferred_scope_tag == _LETTER_SUFFIX_STEM_SCOPE_TAG
                        else ScopeResolutionSource.CARRY_FORWARD
                    ),
                )
            elif scope_witness is not None and scope_witness.source in {
                ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
                ScopeResolutionSource.EXPLICIT_CHUNK,
            }:
                body_scoped = True
            if body_scoped and inferred_rule_id != "fi_reinstated_section_scope_from_prior_repeal_address":
                retargeted_scope = _retarget_stale_body_scope_for_section_op(
                    op=scoped_op,
                    muutos_tree=muutos_tree,
                    master=master,
                    johto=johto,
                    source_model=source_model,
                )
                if retargeted_scope is not None:
                    retargeted_part, retargeted_chapter = retargeted_scope
                    stale_body_part = _frontend_target_view(scoped_op.target_selector).target_part
                    stale_body_chapter = _frontend_target_view(scoped_op.target_selector).target_chapter
                    retargeted_lo = (
                        _lo_with_path_update(
                            scoped_op.lo,
                            part=retargeted_part,
                            chapter=retargeted_chapter,
                        )
                        if scoped_op.lo is not None
                        else scoped_op.lo
                    )
                    if retargeted_lo is not None:
                        retargeted_lo = dc_replace(
                            retargeted_lo,
                            provenance_tags=tuple(retargeted_lo.provenance_tags)
                            + tuple(
                                tag
                                for tag in (
                                    f"body_part_retargeted_from:{stale_body_part}" if stale_body_part else "",
                                    f"body_chapter_retargeted_from:{stale_body_chapter}" if stale_body_chapter else "",
                                )
                                if tag
                            ),
                        )
                    scoped_op = dc_replace(
                        scoped_op,
                        **replace_target(
                            scoped_op,
                            target_part=retargeted_part,
                            target_chapter=retargeted_chapter,
                        ),
                        scope_confidence=(
                            ScopeConfidence(
                                tag="body_container_membership_rewrite",
                                source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
                                confidence=ScopeResolutionConfidence.REWRITTEN,
                                resolved_chapter=retargeted_chapter,
                            )
                            if scope_witness is not None
                            and scope_witness.source is ScopeResolutionSource.EXPLICIT_CHUNK
                            else normalize_scope_confidence(
                                projection_scope_confidence(
                                    scope_confidence=scoped_op.scope_confidence,
                                    scope_provenance_tags=scoped_op.scope_provenance_tags,
                                    resolved_chapter=retargeted_chapter,
                                ),
                                resolved_chapter=retargeted_chapter,
                            )
                        ),
                        lo=retargeted_lo,
                    )
        # A named-row recovery op has a complete section focus but the legacy
        # selector intentionally starts with an unspecified enclosing scope.
        # When the live structural index proves exactly one section at the
        # statute root (the common flat-table shape), make that root scope
        # explicit before composing the canonical LegalOperation.  This keeps
        # the recovery on the typed structural path; it never guesses a
        # chapter or broadens to a sibling with the same label.
        if (
            scoped_op.lo is None
            and "named_table_row_single_recovery"
            in scoped_op.extraction_provenance_tags
            and master is not None
            and _frontend_target_view(scoped_op.target_selector).target_unit_kind == "section"
            and _frontend_target_view(scoped_op.target_selector).target_section
            and _frontend_target_view(scoped_op.target_selector).target_chapter is None
            and _frontend_target_view(scoped_op.target_selector).target_part is None
        ):
            target_norm = _norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section)
            live_path = master.find_section_path(target_norm, None, None)
            structural_path = (
                tuple(
                    (kind, label)
                    for kind, label in live_path
                    if kind in {"part", "chapter", "section"}
                )
                if live_path is not None
                else ()
            )
            if structural_path == (("section", target_norm),):
                scoped_op = dc_replace(
                    scoped_op,
                    target_selector=dc_replace(
                        scoped_op.target_selector,
                        scope=TargetScope(
                            scope_status=ScopeStatus.EXPLICIT_ROOT,
                        ),
                    ),
                    scope_confidence=ScopeConfidence(
                        tag=_NAMED_TABLE_ROW_SINGLE_ROOT_SCOPE_RULE_ID,
                        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                        confidence=ScopeResolutionConfidence.INFERRED,
                    ),
                    scope_provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *scoped_op.scope_provenance_tags,
                                _NAMED_TABLE_ROW_SINGLE_ROOT_SCOPE_RULE_ID,
                            )
                        )
                    ),
                )
        scoped_target = _frontend_target_view(scoped_op.target_selector)
        # Identity-renumber-of-absent-section -> whole-section INSERT.
        # A move verb group (``... siirretään ... §, sekä N-M § seuraavasti``)
        # can over-extend across the ``sekä`` coordination and emit identity
        # RENUMBER ops (dest leaf == target leaf) for the trailing new sections.
        # When the section is absent from the live parent it cannot be a rename
        # of an existing node; with the source body carrying the whole section
        # (body_scoped from ``fi_body_chapter_scope_from_source_body``) it is a
        # new INSERT. Replaying it as a same-label relabel otherwise raises
        # ``RELABEL target not found`` and silently drops the section body.
        if (
            master is not None
            and _is_identity_whole_section_renumber(scoped_op)
            and master.find_section_path(
                _norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section),
                _frontend_target_view(scoped_op.target_selector).target_chapter,
                _frontend_target_view(scoped_op.target_selector).target_part,
            )
            is None
            and _source_body_carries_whole_section(
                muutos_tree=muutos_tree,
                section_norm=_norm_num_token(_frontend_target_view(scoped_op.target_selector).target_section),
                target_part=_frontend_target_view(scoped_op.target_selector).target_part,
                source_model=source_model,
            )
        ):
            declared_move_destination = False
            if scoped_target.target_chapter is not None:
                declared_move_destination = _norm_num_token(
                    scoped_target.target_section
                ) in _same_label_move_sections_for_chapter(
                    johto, scoped_target.target_chapter
                )
            rewritten_lo = scoped_op.lo
            if scoped_op.lo is not None:
                rewritten_lo = (
                    _lo_to_declared_move_replace(scoped_op.lo)
                    if declared_move_destination
                    else _lo_to_whole_section_insert(scoped_op.lo)
                )
            scoped_op = dc_replace(
                scoped_op,
                op_type=OpType.REPLACE if declared_move_destination else OpType.INSERT,
                move_clause_target_unit_kind=(
                    "chapter" if declared_move_destination else scoped_op.move_clause_target_unit_kind
                ),
                scope_provenance_tags=tuple(scoped_op.scope_provenance_tags)
                + (
                    (
                        "identity_renumber_declared_move_to_replace"
                        if declared_move_destination
                        else "identity_renumber_absent_target_to_insert"
                    ),
                ),
                lo=rewritten_lo,
            )
        operation_source = _source_for_scoped_op(scoped_op)
        enriched.append(
            scoped_op.with_source_metadata(
                source_statute=amendment_id,
                source_issue_date=source_issue_date,
                source_title=source_title,
                lo=(
                    dc_replace(scoped_op.lo, source=operation_source)
                    if scoped_op.lo is not None
                    else scoped_op.lo
                ),
            )
        )
        if enriched[-1].op_id == "":
            enriched[-1] = dc_replace(enriched[-1], op_id=mint_fallback_op_id(amendment_id, enriched[-1]))
        canonical_fallback_rule_id: str | None = None
        if (
            "extraction_enacting_formula_body_replace"
            in enriched[-1].extraction_provenance_tags
        ):
            canonical_fallback_rule_id = (
                FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID
            )
        elif (
            "extraction_fallback_heuristic"
            in enriched[-1].extraction_provenance_tags
        ):
            canonical_fallback_rule_id = FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID
        elif (
            "named_table_row_single_recovery"
            in enriched[-1].extraction_provenance_tags
        ):
            # The named-row parser may be the only typed structural owner when
            # ClauseAST deliberately leaves a named descriptor as residual.
            # Promote that complete section + row claim into the same
            # canonical LegalOperation carrier used by other fallback seams;
            # do not leave it as an unbound AmendmentOp for the later cited
            # version selector stage to reject.
            canonical_fallback_rule_id = (
                _NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID
            )
        elif (
            _MIXED_EXPLICIT_TARGET_TAG in enriched[-1].extraction_provenance_tags
            and (
                target_version_binding_product is None
                or not _target_version_evidence_for_selector(
                    target_version_binding_product,
                    enriched[-1].target_selector,
                )
            )
        ):
            # The mixed explicit-target supplement is a typed extraction
            # recovery: its source clause names each additional target, and
            # scope enrichment above composes the chapter/part when the
            # source-owned selector proves it. A parser-owned cited-version
            # selector remains on the deferred-recovery lane: that lane
            # deliberately requires ``lo is None`` so the body-recovery stage
            # can rebind the exact historical target. Keep the original
            # extraction witness on the AmendmentOp, but otherwise promote a
            # complete selector to the canonical operation waist so
            # timeline/source-effect export cannot mistake an applied
            # operation for an unowned write. The binder remains fail-closed
            # for unresolved selectors.
            canonical_fallback_rule_id = (
                FI_MIXED_EXPLICIT_TARGET_CANONICAL_OPERATION_RULE_ID
            )
        if enriched[-1].lo is None and canonical_fallback_rule_id is not None:
            enriched[-1] = _bind_fallback_canonical_operation(
                enriched[-1],
                source=operation_source,
                rule_id=canonical_fallback_rule_id,
            )
        enriched_cols = _frontend_target_view(enriched[-1].target_selector)
        if _is_whole_section_insert(enriched[-1]) and enriched_cols.target_chapter:
            last_inferred_section_norm = _norm_num_token(enriched_cols.target_section)
            last_inferred_section_chapter = enriched_cols.target_chapter
            last_inferred_section_part = enriched_cols.target_part
        elif _is_whole_section_insert(enriched[-1]):
            last_inferred_section_norm = None
            last_inferred_section_chapter = None
            last_inferred_section_part = None
    patched = enriched
    for target in provision_expiry_overrides:
        if target.target_mid != amendment_id:
            continue
        expiry_iso = expires_on_from_valid_until(target.expiry).isoformat()
        next_patched = []
        for op in patched:
            target_matches = (
                (
                    _frontend_target_view(op.target_selector).target_unit_kind == "chapter"
                    and target.chapter is not None
                    and _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
                    == _norm_num_token(target.chapter)
                )
                if target.chapter is not None
                else (
                    target.chapter is None
                    and _frontend_target_view(op.target_selector).target_unit_kind == "section"
                    and _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
                    == target.section
                    and _frontend_target_view(op.target_selector).target_paragraph == target.subsection
                    and _frontend_target_view(op.target_selector).target_special == target.special
                )
            )
            if target_matches and op.lo is not None and op.lo.source is not None:
                next_patched.append(
                    dc_replace(
                        op,
                        lo=dc_replace(
                            op.lo,
                            source=dc_replace(
                                op.lo.source,
                                expires=expiry_iso,
                            ),
                        ),
                    )
                )
            else:
                next_patched.append(op)
        patched = next_patched
    for override in section_expiry_overrides:
        if override.target_mid != amendment_id:
            continue
        labels = override.labels
        section_expiry = override.expiry
        next_patched: list[AmendmentOp] = []
        for op in patched:
            if (
                _frontend_target_view(op.target_selector).target_unit_kind == "section"
                # Both `labels` and the target_section must pass through the
                # SAME canonical token normalizer.  `labels` were built by
                # `_parse_section_list_labels` (internal whitespace stripped,
                # lowercased → e.g. "21b"); a raw ".lower()" on a spaced path
                # label like "21 b" would miss "21b".  Normalize both sides.
                and _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
                in {_norm_num_token(label) for label in labels}
                and (
                    override.chapter is None
                    or _norm_num_token(_frontend_target_view(op.target_selector).target_chapter or "")
                    == _norm_num_token(override.chapter)
                )
                and op.lo is not None
                and op.lo.source is not None
            ):
                next_patched.append(
                    dc_replace(
                        op,
                        lo=dc_replace(
                            op.lo,
                            # section_expiry is the prose-inclusive last in-force
                            # day; kernel `expires` is exclusive — convert here.
                            source=dc_replace(
                                op.lo.source,
                                expires=expires_on_from_valid_until(section_expiry).isoformat(),
                            ),
                        ),
                    )
                )
            else:
                next_patched.append(op)
        patched = next_patched
    return patched


# ---------------------------------------------------------------------------
# _tag_temporary_ops — tag ops from temporary amendments
# ---------------------------------------------------------------------------

FI_TEMPORARY_EXPIRY_COALESCENCE_RULE_ID = (
    "fi.temporary_expiry.intrinsic_fact_coalescence.v1"
)
FI_TEMPORARY_EXPIRY_COALESCENCE_FINDING_KIND = (
    "TEMPORAL.DUPLICATE_OPERATION_GROUP_EXPIRY_COALESCED"
)
FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_RULE_ID = (
    "fi.temporary_expiry.compatibility_representative_unresolved.v1"
)
FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_FINDING_KIND = (
    "TEMPORAL.OPERATION_GROUP_EXPIRY_REPRESENTATIVE_UNRESOLVED"
)
FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID = (
    "fi.temporary_event.identity_projection_scalars.v1"
)


class TemporaryExpiryRepresentativePolicy(StrEnum):
    """Declared evidence-only choice of one compatibility event carrier."""

    CANONICAL_MAX_COMPATIBILITY_WITNESS = (
        "canonical_max_compatibility_witness"
    )


def _temporary_address_finding_projection(
    address: LegalAddress,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
) -> dict[str, JsonValue]:
    address = _validate_address(address)
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def _same_temporary_address_population(
    left: tuple[LegalAddress, ...],
    right: tuple[LegalAddress, ...],
    _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
        _temporary_address_finding_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare address populations by the canonical scope projection."""

    if type(left) is not tuple or type(right) is not tuple:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "address populations must be exact tuples"
        )
    return _canonical_bytes([_project_address(item) for item in left]) == (
        _canonical_bytes([_project_address(item) for item in right])
    )


def _temporary_exact_text(value: str, *, field: str) -> str:
    if type(value) is not str:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            f"{field} must be an exact str"
        )
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryEventSourceRow:
    """Exact operation row from which one temporary event was emitted."""

    operation: LegalOperation | None
    compatibility_op_id: str

    def __post_init__(
        self,
        _operation_type: type[LegalOperation] = LegalOperation,
        _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
            _temporary_address_finding_projection
        ),
        _require_text: Callable[..., str] = _temporary_exact_text,
    ) -> None:
        if self.operation is not None and type(self.operation) is not _operation_type:
            raise TypeError(
                "TemporaryEventSourceRow.operation must be exactly "
                "LegalOperation or None"
            )
        if type(self.compatibility_op_id) is not str:
            raise TypeError(
                "TemporaryEventSourceRow.compatibility_op_id must be an "
                "exact str"
            )
        if self.operation is None:
            if self.compatibility_op_id:
                raise ValueError(
                    "an operation-less temporary source row cannot claim a "
                    "compatibility_op_id"
                )
        elif self.compatibility_op_id != self.operation.op_id:
            raise ValueError(
                "TemporaryEventSourceRow.compatibility_op_id must recompute "
                "from its exact operation"
            )
        else:
            _require_text(
                self.operation.op_id,
                field="source_row.operation.op_id",
            )
            if type(self.operation.sequence) is not int:
                raise TypeError(
                    f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
                    "source_row.operation.sequence must be an exact int"
                )
            if self.operation.witness_rule_id is not None:
                _require_text(
                    self.operation.witness_rule_id,
                    field="source_row.operation.witness_rule_id",
                )
            _project_address(self.operation.target)
            if self.operation.destination is not None:
                _project_address(self.operation.destination)


def _temporary_operation_event_key(operation: LegalOperation) -> str:
    if operation.op_id:
        return operation.op_id
    section_labels = tuple(
        label for kind, label in operation.target.path if kind == "section"
    )
    if section_labels:
        (section_label, *_other_section_labels) = section_labels
        return section_label
    return "op"


def _same_temporary_activation_rule(
    left: ActivationRule | None,
    right: ActivationRule | None,
    _rule_type: type[ActivationRule] = ActivationRule,
    _require_text: Callable[..., str] = _temporary_exact_text,
) -> bool:
    """Compare activation rules by the exact fields event facts project."""

    if left is None or right is None:
        return left is right
    if type(left) is not _rule_type or type(right) is not _rule_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "activation rules must be exact"
        )
    return all(
        _require_text(left_value, field=f"activation_rule.{field}")
        == _require_text(right_value, field=f"activation_rule.{field}")
        for field, left_value, right_value in (
            ("kind", left.kind, right.kind),
            ("effective_date", left.effective_date, right.effective_date),
            ("condition_ref", left.condition_ref, right.condition_ref),
            ("raw_text", left.raw_text, right.raw_text),
        )
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryEventEmission:
    """One event paired with the exact source row that emitted it."""

    event: TemporalEvent
    source_row: TemporaryEventSourceRow

    def __post_init__(
        self,
        _event_type: type[TemporalEvent] = TemporalEvent,
        _source_row_type: type[TemporaryEventSourceRow] = TemporaryEventSourceRow,
        _operation_group_mode: TemporalEventBindingMode = (
            TemporalEventBindingMode.OPERATION_GROUP
        ),
        _activation_type: type[ActivationRule] = ActivationRule,
        _event_key: Callable[[LegalOperation], str] = _temporary_operation_event_key,
        _same_addresses: Callable[
            [tuple[LegalAddress, ...], tuple[LegalAddress, ...]], bool
        ] = _same_temporary_address_population,
        _same_activation: Callable[
            [ActivationRule | None, ActivationRule | None], bool
        ] = _same_temporary_activation_rule,
        _require_text: Callable[..., str] = _temporary_exact_text,
    ) -> None:
        if type(self.event) is not _event_type:
            raise TypeError(
                "TemporaryEventEmission.event must be exactly TemporalEvent"
            )
        if type(self.source_row) is not _source_row_type:
            raise TypeError(
                "TemporaryEventEmission.source_row must be exactly "
                "TemporaryEventSourceRow"
            )
        for field_name, value in (
            ("event.event_id", self.event.event_id),
            ("event.kind", self.event.kind),
            ("event.effective", self.event.effective),
            ("event.expires", self.event.expires),
            ("event.scope.target_statute", self.event.scope.target_statute),
        ):
            _require_text(value, field=field_name)
        if self.event.group_id is not None:
            _require_text(self.event.group_id, field="event.group_id")
        if self.event.derived_from_effect_intent is not None:
            _require_text(
                self.event.derived_from_effect_intent,
                field="event.derived_from_effect_intent",
            )
        if type(self.event.scope.include_future_descendants) is not bool:
            raise TypeError(
                f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
                "event.scope.include_future_descendants must be an exact bool"
            )
        operation = self.source_row.operation
        source = operation.source if operation is not None else None
        if self.event.source is not source:
            raise ValueError(
                "TemporaryEventEmission event source must be the exact "
                "operation source"
            )
        expected_addresses = (operation.target,) if operation is not None else ()
        scope = self.event.scope
        if (
            not _same_addresses(scope.exact_addresses, expected_addresses)
            or scope.address_prefixes
            or scope.predicates
            or scope.include_future_descendants
        ):
            raise ValueError(
                "TemporaryEventEmission scope must bind exactly the source "
                "operation target"
            )
        if self.event.binding_mode is not _operation_group_mode:
            raise ValueError(
                "TemporaryEventEmission requires operation-group binding"
            )
        if (
            self.event.target_operation is not None
            or self.event.derived_from_effect_intent is not None
        ):
            raise ValueError(
                "TemporaryEventEmission cannot carry an unrelated selector "
                "or effect-intent rider"
            )
        expected_group = ""
        if operation is not None:
            if operation.group_id:
                expected_group = operation.group_id
            elif source is not None and source.statute_id:
                expected_group = source.statute_id
        if expected_group and self.event.group_id != expected_group:
            raise ValueError(
                "TemporaryEventEmission group must match its operation facts"
            )

        start_date = source.effective if source is not None else ""
        end_date = source.expires if source is not None else ""
        raw_source_text = source.raw_text if source is not None else ""
        if self.event.kind == "commence":
            expected_activation = (
                _activation_type(
                    kind="fixed_date",
                    effective_date=start_date,
                    raw_text=raw_source_text,
                )
                if start_date
                else _activation_type(kind="immediate", raw_text=raw_source_text)
            )
            if (
                self.event.effective != start_date
                or self.event.expires
                or not _same_activation(
                    self.event.activation_rule,
                    expected_activation,
                )
            ):
                raise ValueError(
                    "TemporaryEventEmission commencement facts do not "
                    "recompute from the operation source"
                )
        elif self.event.kind == "expire":
            if (
                not end_date
                or self.event.effective
                or self.event.expires != end_date
                or self.event.activation_rule is not None
            ):
                raise ValueError(
                    "TemporaryEventEmission expiry facts do not recompute "
                    "from the operation source"
                )
        else:
            raise ValueError(
                "TemporaryEventEmission supports only commence and expire events"
            )
        if operation is not None:
            expected_event_id = (
                f"fi-temporary:{self.event.group_id}:"
                f"{_event_key(operation)}:{self.event.kind}"
            )
            if self.event.event_id != expected_event_id:
                raise ValueError(
                    "TemporaryEventEmission event_id does not recompute from "
                    "its operation and group"
                )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryEventFact:
    """Complete temporary-event semantics, excluding compatibility event id."""

    kind: TemporalEventKind
    scope: TemporalScope
    effective: str
    expires: str
    source: OperationSource | None
    activation_rule: ActivationRule | None
    group_id: str | None
    derived_from_effect_intent: str | None
    target_operation: TemporalOperationSelector | None
    binding_mode: TemporalEventBindingMode


def _temporary_source_anchor_projection(
    anchor: SourceAnchor | None,
    _anchor_type: type[SourceAnchor] = SourceAnchor,
) -> JsonValue:
    if anchor is None:
        return None
    if type(anchor) is not _anchor_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "source anchor must be exact"
        )
    if type(anchor.byte_offset) is not int or type(anchor.byte_len) is not int:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "source anchor offsets must be exact ints"
        )
    return {
        "source_artifact_id": _temporary_exact_text(
            anchor.source_artifact_id,
            field="source_anchor.source_artifact_id",
        ),
        "span_unit": "byte",
        "byte_offset": anchor.byte_offset,
        "byte_len": anchor.byte_len,
        "quote_hash": _temporary_exact_text(
            anchor.quote_hash,
            field="source_anchor.quote_hash",
        ),
    }


def _temporary_expiry_override_projection(
    override: ExpiryOverride,
    _override_type: type[ExpiryOverride] = ExpiryOverride,
) -> JsonValue:
    if type(override) is not _override_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "expiry override must be exact"
        )
    if type(override.section_labels) is not frozenset or any(
        type(label) is not str for label in override.section_labels
    ):
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "expiry override labels must be an exact frozenset of exact strings"
        )
    return {
        "source_statute_id": _temporary_exact_text(
            override.source_statute_id,
            field="expiry_override.source_statute_id",
        ),
        "source_title": _temporary_exact_text(
            override.source_title,
            field="expiry_override.source_title",
        ),
        "enacted": _temporary_exact_text(
            override.enacted,
            field="expiry_override.enacted",
        ),
        "effective": _temporary_exact_text(
            override.effective,
            field="expiry_override.effective",
        ),
        "new_expires": _temporary_exact_text(
            override.new_expires,
            field="expiry_override.new_expires",
        ),
        "section_labels": sorted(override.section_labels),
    }


def _temporary_operation_source_projection(
    source: OperationSource | None,
    _source_type: type[OperationSource] = OperationSource,
    _project_override: Callable[[ExpiryOverride], JsonValue] = (
        _temporary_expiry_override_projection
    ),
    _project_anchor: Callable[[SourceAnchor | None], JsonValue] = (
        _temporary_source_anchor_projection
    ),
) -> JsonValue:
    if source is None:
        return None
    if type(source) is not _source_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "operation source must be exact"
        )
    if type(source.expiry_chain) is not tuple:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "operation source expiry_chain must be an exact tuple"
        )
    if type(source.expected_apply_count) is not int:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "operation source expected_apply_count must be an exact int"
        )
    return {
        "statute_id": _temporary_exact_text(
            source.statute_id,
            field="source.statute_id",
        ),
        "title": _temporary_exact_text(source.title, field="source.title"),
        "enacted": _temporary_exact_text(source.enacted, field="source.enacted"),
        "effective": _temporary_exact_text(
            source.effective,
            field="source.effective",
        ),
        "expires": _temporary_exact_text(source.expires, field="source.expires"),
        "expires_original": _temporary_exact_text(
            source.expires_original,
            field="source.expires_original",
        ),
        "expiry_chain": [
            _project_override(override) for override in source.expiry_chain
        ],
        "raw_text": _temporary_exact_text(source.raw_text, field="source.raw_text"),
        "source_anchor": _project_anchor(source.source_anchor),
        "corrected_by": _temporary_exact_text(
            source.corrected_by,
            field="source.corrected_by",
        ),
        "commencement_source": _temporary_exact_text(
            source.commencement_source,
            field="source.commencement_source",
        ),
        "commencement_title": _temporary_exact_text(
            source.commencement_title,
            field="source.commencement_title",
        ),
        "authority_layer": _temporary_exact_text(
            source.authority_layer,
            field="source.authority_layer",
        ),
        "legal_status": _temporary_exact_text(
            source.legal_status,
            field="source.legal_status",
        ),
        "branch_id": _temporary_exact_text(
            source.branch_id,
            field="source.branch_id",
        ),
        "scenario_id": _temporary_exact_text(
            source.scenario_id,
            field="source.scenario_id",
        ),
        "expected_apply_count": source.expected_apply_count,
    }


def _temporary_scope_fact_projection(
    scope: TemporalScope,
    _scope_type: type[TemporalScope] = TemporalScope,
    _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
        _temporary_address_finding_projection
    ),
) -> JsonValue:
    if type(scope) is not _scope_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: scope must be exact"
        )
    if (
        type(scope.exact_addresses) is not tuple
        or type(scope.address_prefixes) is not tuple
        or type(scope.predicates) is not tuple
    ):
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "scope collections must be exact tuples"
        )
    if type(scope.include_future_descendants) is not bool:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "scope include_future_descendants must be an exact bool"
        )
    return {
        "target_statute": _temporary_exact_text(
            scope.target_statute,
            field="scope.target_statute",
        ),
        "exact_addresses": [
            _project_address(address) for address in scope.exact_addresses
        ],
        "address_prefixes": [
            _project_address(address) for address in scope.address_prefixes
        ],
        "predicates": list(scope.predicates),
        "include_future_descendants": scope.include_future_descendants,
    }


def _temporary_activation_rule_projection(
    rule: ActivationRule | None,
    _rule_type: type[ActivationRule] = ActivationRule,
) -> JsonValue:
    if rule is None:
        return None
    if type(rule) is not _rule_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "activation rule must be exact"
        )
    return {
        "kind": _temporary_exact_text(rule.kind, field="activation_rule.kind"),
        "effective_date": _temporary_exact_text(
            rule.effective_date,
            field="activation_rule.effective_date",
        ),
        "condition_ref": _temporary_exact_text(
            rule.condition_ref,
            field="activation_rule.condition_ref",
        ),
        "raw_text": _temporary_exact_text(
            rule.raw_text,
            field="activation_rule.raw_text",
        ),
    }


def _temporary_operation_selector_projection(
    selector: TemporalOperationSelector | None,
    _selector_type: type[TemporalOperationSelector] = TemporalOperationSelector,
) -> JsonValue:
    if selector is None:
        return None
    if type(selector) is not _selector_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "operation selector must be exact"
        )
    return {
        "source_statute": _temporary_exact_text(
            selector.source_statute,
            field="target_operation.source_statute",
        ),
        "operation_id": _temporary_exact_text(
            selector.operation_id,
            field="target_operation.operation_id",
        ),
        "supersedes_group_id": _temporary_exact_text(
            selector.supersedes_group_id,
            field="target_operation.supersedes_group_id",
        ),
    }


def _temporary_event_fact_projection(
    fact: TemporaryEventFact,
    _fact_type: type[TemporaryEventFact] = TemporaryEventFact,
    _binding_type: type[TemporalEventBindingMode] = TemporalEventBindingMode,
    _project_scope: Callable[[TemporalScope], JsonValue] = (
        _temporary_scope_fact_projection
    ),
    _project_source: Callable[[OperationSource | None], JsonValue] = (
        _temporary_operation_source_projection
    ),
    _project_activation: Callable[[ActivationRule | None], JsonValue] = (
        _temporary_activation_rule_projection
    ),
    _project_selector: Callable[
        [TemporalOperationSelector | None], JsonValue
    ] = _temporary_operation_selector_projection,
) -> JsonValue:
    if type(fact) is not _fact_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: fact must be exact"
        )
    if type(fact.binding_mode) is not _binding_type:
        raise TypeError(
            f"{FI_TEMPORARY_EVENT_IDENTITY_PROJECTION_RULE_ID}: "
            "binding mode must be exact"
        )
    group_id = fact.group_id
    if group_id is not None:
        group_id = _temporary_exact_text(group_id, field="fact.group_id")
    effect_intent = fact.derived_from_effect_intent
    if effect_intent is not None:
        effect_intent = _temporary_exact_text(
            effect_intent,
            field="fact.derived_from_effect_intent",
        )
    return {
        "kind": _temporary_exact_text(fact.kind, field="fact.kind"),
        "scope": _project_scope(fact.scope),
        "effective": _temporary_exact_text(
            fact.effective,
            field="fact.effective",
        ),
        "expires": _temporary_exact_text(fact.expires, field="fact.expires"),
        "source": _project_source(fact.source),
        "activation_rule": _project_activation(fact.activation_rule),
        "group_id": group_id,
        "derived_from_effect_intent": effect_intent,
        "target_operation": _project_selector(fact.target_operation),
        "binding_mode": fact.binding_mode.value,
    }


def _same_temporary_event_fact(
    left: TemporaryEventFact,
    right: TemporaryEventFact,
    _project_fact: Callable[[TemporaryEventFact], JsonValue] = (
        _temporary_event_fact_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare temporary-event facts by their canonical semantic projection."""

    return _canonical_bytes(_project_fact(left)) == _canonical_bytes(
        _project_fact(right)
    )


def _temporary_event_fact(
    event: TemporalEvent,
    _fact_type: type[TemporaryEventFact] = TemporaryEventFact,
    _event_type: type[TemporalEvent] = TemporalEvent,
) -> TemporaryEventFact:
    if type(event) is not _event_type:
        raise TypeError("temporary event fact projection requires an exact event")
    binding_mode = event.binding_mode
    if binding_mode is None:
        raise TypeError(
            "temporary event binding_mode must be resolved before coalescence"
        )
    return _fact_type(
        kind=event.kind,
        scope=event.scope,
        effective=event.effective,
        expires=event.expires,
        source=event.source,
        activation_rule=event.activation_rule,
        group_id=event.group_id,
        derived_from_effect_intent=event.derived_from_effect_intent,
        target_operation=event.target_operation,
        binding_mode=binding_mode,
    )


def _temporary_event_compatibility_representative_key(
    emission: TemporaryEventEmission,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
        _temporary_address_finding_projection
    ),
) -> bytes:
    """Order only compatibility facts proved by the exact emission carrier."""

    operation = emission.source_row.operation
    return _canonical_bytes(
        {
            "event_id": emission.event.event_id if operation is not None else "",
            "compatibility_op_id": operation.op_id if operation is not None else "",
            "operation": (
                {
                    "op_id": operation.op_id,
                    "sequence": operation.sequence,
                    "action": operation.action.value,
                    "target": _project_address(operation.target),
                    "destination": (
                        _project_address(operation.destination)
                        if operation.destination is not None
                        else None
                    ),
                    "witness_rule_id": operation.witness_rule_id,
                }
                if operation is not None
                else None
            ),
        }
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryCoalescenceAccount:
    """Conserved account for source rows merged into one expiry fact."""

    fact: TemporaryEventFact
    retained_emission: TemporaryEventEmission
    coalesced_emissions: tuple[TemporaryEventEmission, ...]
    representative_policy: TemporaryExpiryRepresentativePolicy

    rule_id: ClassVar[str] = FI_TEMPORARY_EXPIRY_COALESCENCE_RULE_ID
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = "identical_operation_group_expiry_fact"
    strict_mode_disposition: ClassVar[str] = (
        "accepted_exact_equivalence_with_complete_account"
    )

    def __post_init__(
        self,
        _project_fact: Callable[[TemporalEvent], TemporaryEventFact] = (
            _temporary_event_fact
        ),
        _representative_key: Callable[[TemporaryEventEmission], bytes] = (
            _temporary_event_compatibility_representative_key
        ),
        _same_fact: Callable[
            [TemporaryEventFact, TemporaryEventFact], bool
        ] = _same_temporary_event_fact,
    ) -> None:
        if type(self.fact) is not TemporaryEventFact:
            raise TypeError(
                "TemporaryExpiryCoalescenceAccount.fact must be exactly "
                "TemporaryEventFact"
            )
        if self.fact.kind != "expire":
            raise ValueError(
                "TemporaryExpiryCoalescenceAccount fact must be an expiry"
            )
        if (
            self.fact.binding_mode
            is not TemporalEventBindingMode.OPERATION_GROUP
        ):
            raise ValueError(
                "TemporaryExpiryCoalescenceAccount fact must use "
                "operation-group binding"
            )
        if type(self.retained_emission) is not TemporaryEventEmission:
            raise TypeError(
                "TemporaryExpiryCoalescenceAccount.retained_emission must be "
                "exactly TemporaryEventEmission"
            )
        if (
            type(self.coalesced_emissions) is not tuple
            or not self.coalesced_emissions
            or any(
                type(emission) is not TemporaryEventEmission
                for emission in self.coalesced_emissions
            )
        ):
            raise TypeError(
                "TemporaryExpiryCoalescenceAccount.coalesced_emissions must "
                "contain at least one exact TemporaryEventEmission"
            )
        if (
            type(self.representative_policy)
            is not TemporaryExpiryRepresentativePolicy
        ):
            raise TypeError(
                "TemporaryExpiryCoalescenceAccount.representative_policy "
                "must be exact"
            )
        accounted_emissions = (
            self.retained_emission,
            *self.coalesced_emissions,
        )
        if any(
            not _same_fact(_project_fact(emission.event), self.fact)
            for emission in accounted_emissions
        ):
            raise ValueError(
                "TemporaryExpiryCoalescenceAccount emissions must all carry "
                "the exact accounted event fact"
            )
        representative_keys = tuple(
            _representative_key(emission)
            for emission in accounted_emissions
        )
        maximum_key = max(representative_keys)
        if representative_keys.count(maximum_key) != 1:
            raise ValueError(
                "TemporaryExpiryCoalescenceAccount requires one unique "
                "canonical compatibility representative"
            )
        (canonical_representative,) = tuple(
            emission
            for emission, key in zip(
                accounted_emissions,
                representative_keys,
                strict=True,
            )
            if key == maximum_key
        )
        if self.retained_emission is not canonical_representative:
            raise ValueError(
                "TemporaryExpiryCoalescenceAccount retained emission does "
                "not follow its canonical compatibility policy"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryExpiryRepresentativeResidual:
    """Equal maximal compatibility keys leave representative choice unresolved."""

    fact: TemporaryEventFact
    input_emissions: tuple[TemporaryEventEmission, ...]

    rule_id: ClassVar[str] = (
        FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_RULE_ID
    )
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = "equal_maximal_compatibility_keys"
    strict_mode_disposition: ClassVar[str] = "blocking_no_coalescence"
    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _project_fact: Callable[[TemporalEvent], TemporaryEventFact] = (
            _temporary_event_fact
        ),
        _representative_key: Callable[[TemporaryEventEmission], bytes] = (
            _temporary_event_compatibility_representative_key
        ),
        _same_fact: Callable[
            [TemporaryEventFact, TemporaryEventFact], bool
        ] = _same_temporary_event_fact,
    ) -> None:
        if type(self.fact) is not TemporaryEventFact:
            raise TypeError(
                "TemporaryExpiryRepresentativeResidual.fact must be exact"
            )
        if self.fact.kind != "expire":
            raise ValueError(
                "TemporaryExpiryRepresentativeResidual fact must be an expiry"
            )
        if (
            self.fact.binding_mode
            is not TemporalEventBindingMode.OPERATION_GROUP
        ):
            raise ValueError(
                "TemporaryExpiryRepresentativeResidual fact must use "
                "operation-group binding"
            )
        if (
            type(self.input_emissions) is not tuple
            or len(self.input_emissions) < 2
            or any(
                type(emission) is not TemporaryEventEmission
                for emission in self.input_emissions
            )
        ):
            raise TypeError(
                "TemporaryExpiryRepresentativeResidual.input_emissions must "
                "contain at least two exact emissions"
            )
        if any(
            not _same_fact(_project_fact(emission.event), self.fact)
            for emission in self.input_emissions
        ):
            raise ValueError(
                "representative residual inputs must carry one exact fact"
            )
        representative_keys = tuple(
            _representative_key(emission)
            for emission in self.input_emissions
        )
        maximum_key = max(representative_keys)
        if representative_keys.count(maximum_key) < 2:
            raise ValueError(
                "representative residual requires equal maximal compatibility keys"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TemporaryEventGroup:
    """Candidate group for exact-fact coalescence."""

    fact: TemporaryEventFact
    members: tuple[TemporaryEventEmission, ...]
    coalescible: bool


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporaryEventCoalescenceResult:
    """Total exact-object account for retained and coalesced emissions."""

    input_emissions: tuple[TemporaryEventEmission, ...]
    retained_emissions: tuple[TemporaryEventEmission, ...]
    accounts: tuple[TemporaryExpiryCoalescenceAccount, ...]
    representative_policy: TemporaryExpiryRepresentativePolicy
    representative_residuals: tuple[
        TemporaryExpiryRepresentativeResidual, ...
    ] = ()

    def __post_init__(
        self,
        _project_fact: Callable[[TemporalEvent], TemporaryEventFact] = (
            _temporary_event_fact
        ),
        _representative_key: Callable[[TemporaryEventEmission], bytes] = (
            _temporary_event_compatibility_representative_key
        ),
        _same_fact: Callable[
            [TemporaryEventFact, TemporaryEventFact], bool
        ] = _same_temporary_event_fact,
    ) -> None:
        for name, emissions in (
            ("input_emissions", self.input_emissions),
            ("retained_emissions", self.retained_emissions),
        ):
            if type(emissions) is not tuple or any(
                type(emission) is not TemporaryEventEmission
                for emission in emissions
            ):
                raise TypeError(f"{name} must contain exact emissions")
        if type(self.accounts) is not tuple or any(
            type(account) is not TemporaryExpiryCoalescenceAccount
            for account in self.accounts
        ):
            raise TypeError("accounts must contain exact coalescence accounts")
        if type(self.representative_residuals) is not tuple or any(
            type(residual) is not TemporaryExpiryRepresentativeResidual
            for residual in self.representative_residuals
        ):
            raise TypeError(
                "representative_residuals must contain exact residuals"
            )
        if (
            type(self.representative_policy)
            is not TemporaryExpiryRepresentativePolicy
        ):
            raise TypeError("representative_policy must be exact")
        if any(
            account.representative_policy is not self.representative_policy
            for account in self.accounts
        ):
            raise ValueError("every account must use the result policy")
        if any(
            sum(retained is account.retained_emission for retained in self.retained_emissions)
            != 1
            for account in self.accounts
        ):
            raise ValueError("every account representative must be retained exactly once")
        coalesced_emissions = tuple(
            emission
            for account in self.accounts
            for emission in account.coalesced_emissions
        )
        accounted_ids = Counter(
            id(emission)
            for emission in (
                *self.retained_emissions,
                *coalesced_emissions,
            )
        )
        if accounted_ids != Counter(
            id(emission) for emission in self.input_emissions
        ):
            raise ValueError(
                "TemporaryEventCoalescenceResult must conserve the exact input "
                "emission population"
            )
        for residual in self.representative_residuals:
            if any(
                sum(
                    retained is residual_emission
                    for retained in self.retained_emissions
                )
                != 1
                for residual_emission in residual.input_emissions
            ):
                raise ValueError(
                    "unresolved representative inputs must each remain retained"
                )

        duplicate_groups: list[_TemporaryEventGroup] = []
        for emission in self.input_emissions:
            fact = _project_fact(emission.event)
            if (
                fact.kind != "expire"
                or fact.binding_mode
                is not TemporalEventBindingMode.OPERATION_GROUP
            ):
                continue
            matching_groups = tuple(
                group
                for group in duplicate_groups
                if _same_fact(group.fact, fact)
            )
            if not matching_groups:
                duplicate_groups.append(
                    _TemporaryEventGroup(
                        fact=fact,
                        members=(emission,),
                        coalescible=True,
                    )
                )
                continue
            (matching_group,) = matching_groups
            duplicate_groups = [
                dc_replace(
                    group,
                    members=(*group.members, emission),
                )
                if group is matching_group
                else group
                for group in duplicate_groups
            ]
        duplicate_groups = [
            group for group in duplicate_groups if len(group.members) >= 2
        ]
        required_group_populations = Counter(
            tuple(sorted(id(emission) for emission in group.members))
            for group in duplicate_groups
        )
        accounted_group_populations = Counter(
            tuple(
                sorted(
                    id(emission)
                    for emission in (
                        account.retained_emission,
                        *account.coalesced_emissions,
                    )
                )
            )
            for account in self.accounts
        ) + Counter(
            tuple(
                sorted(id(emission) for emission in residual.input_emissions)
            )
            for residual in self.representative_residuals
        )
        for group in duplicate_groups:
            group_ids = tuple(
                sorted(id(emission) for emission in group.members)
            )
            matching_accounts = tuple(
                account
                for account in self.accounts
                if tuple(
                    sorted(
                        id(emission)
                        for emission in (
                            account.retained_emission,
                            *account.coalesced_emissions,
                        )
                    )
                )
                == group_ids
            )
            matching_residuals = tuple(
                residual
                for residual in self.representative_residuals
                if tuple(
                    sorted(
                        id(emission)
                        for emission in residual.input_emissions
                    )
                )
                == group_ids
            )
            representative_keys = tuple(
                _representative_key(emission)
                for emission in group.members
            )
            maximum_key = max(representative_keys)
            has_representative_tie = (
                representative_keys.count(maximum_key) > 1
            )
            if has_representative_tie:
                if matching_accounts or len(matching_residuals) != 1:
                    raise ValueError(
                        "equal maximal representative keys require one typed "
                        "unresolved decision"
                    )
            elif len(matching_accounts) != 1 or matching_residuals:
                raise ValueError(
                    "a unique maximal representative requires one exact "
                    "coalescence account"
                )
        if accounted_group_populations != required_group_populations:
            raise ValueError(
                "coalescence accounts and residuals must exactly partition "
                "duplicate operation-group expiry populations"
            )

    @property
    def events(self) -> tuple[TemporalEvent, ...]:
        return tuple(emission.event for emission in self.retained_emissions)


def coalesce_temporary_expiry_emissions(
    emissions: Sequence[TemporaryEventEmission],
    _project_fact: Callable[[TemporalEvent], TemporaryEventFact] = (
        _temporary_event_fact
    ),
    _representative_key: Callable[[TemporaryEventEmission], bytes] = (
        _temporary_event_compatibility_representative_key
    ),
    _same_fact: Callable[
        [TemporaryEventFact, TemporaryEventFact], bool
    ] = _same_temporary_event_fact,
) -> TemporaryEventCoalescenceResult:
    """Merge only byte-for-semantics equal group expiry facts.

    Every input remains represented either by its emitted event or by one
    ``TemporaryExpiryCoalescenceAccount`` member. Compatibility event ids do
    not participate in the equality predicate.
    """

    input_emissions = tuple(emissions)
    groups: list[_TemporaryEventGroup] = []
    for emission in input_emissions:
        if type(emission) is not TemporaryEventEmission:
            raise TypeError(
                "temporary expiry coalescence requires exact emission carriers"
            )
        fact = _project_fact(emission.event)
        coalescible = (
            fact.kind == "expire"
            and fact.binding_mode is TemporalEventBindingMode.OPERATION_GROUP
        )
        matching_group = next(
            (
                group
                for group in groups
                if coalescible
                and group.coalescible
                and _same_fact(group.fact, fact)
            ),
            None,
        )
        if matching_group is None:
            groups.append(
                _TemporaryEventGroup(
                    fact=fact,
                    members=(emission,),
                    coalescible=coalescible,
                )
            )
            continue
        groups = [
            dc_replace(
                group,
                members=(*group.members, emission),
            )
            if group is matching_group
            else group
            for group in groups
        ]

    retained_emissions: list[TemporaryEventEmission] = []
    accounts: list[TemporaryExpiryCoalescenceAccount] = []
    representative_residuals: list[
        TemporaryExpiryRepresentativeResidual
    ] = []
    for group in groups:
        if not group.members:
            raise RuntimeError("temporary event coalescence produced an empty group")
        representative_keys = tuple(
            _representative_key(emission)
            for emission in group.members
        )
        maximum_key = max(representative_keys)
        representative_indexes = tuple(
            index
            for index, key in enumerate(representative_keys)
            if key == maximum_key
        )
        if len(representative_indexes) != 1:
            retained_emissions.extend(group.members)
            representative_residuals.append(
                TemporaryExpiryRepresentativeResidual(
                    fact=group.fact,
                    input_emissions=group.members,
                )
            )
            continue
        (representative_index,) = representative_indexes
        representative = group.members[representative_index]
        retained_emissions.append(representative)
        coalesced_emissions = tuple(
            sorted(
                (
                    emission
                    for index, emission in enumerate(group.members)
                    if index != representative_index
                ),
                key=_representative_key,
            )
        )
        if not coalesced_emissions:
            continue
        accounts.append(
            TemporaryExpiryCoalescenceAccount(
                fact=group.fact,
                retained_emission=representative,
                coalesced_emissions=coalesced_emissions,
                representative_policy=(
                    TemporaryExpiryRepresentativePolicy.CANONICAL_MAX_COMPATIBILITY_WITNESS
                ),
            )
        )
    return TemporaryEventCoalescenceResult(
        input_emissions=input_emissions,
        retained_emissions=tuple(retained_emissions),
        accounts=tuple(accounts),
        representative_policy=(
            TemporaryExpiryRepresentativePolicy.CANONICAL_MAX_COMPATIBILITY_WITNESS
        ),
        representative_residuals=tuple(representative_residuals),
    )


def _temporary_source_row_finding_projection(
    row: TemporaryEventSourceRow,
) -> dict[str, object]:
    operation = row.operation
    if operation is None:
        return {
            "compatibility_op_id": row.compatibility_op_id,
            "operation_status": "unavailable",
        }
    source = operation.source
    return {
        "compatibility_op_id": row.compatibility_op_id,
        "operation_status": "available",
        "action": operation.action.value,
        "target": _temporary_address_finding_projection(operation.target),
        "destination": (
            _temporary_address_finding_projection(operation.destination)
            if operation.destination is not None
            else None
        ),
        "source_statute": source.statute_id if source is not None else "",
        "source_anchor": (
            source.source_anchor.as_jsonable()
            if source is not None and source.source_anchor is not None
            else None
        ),
    }


def _temporary_emission_finding_projection(
    emission: TemporaryEventEmission,
    *,
    disposition: str,
) -> dict[str, object]:
    if disposition not in {"retained", "coalesced", "unresolved"}:
        raise ValueError(
            "temporary emission finding disposition must be retained, "
            "coalesced, or unresolved"
        )
    return {
        "disposition": disposition,
        "compatibility_event_id": emission.event.event_id,
        **_temporary_source_row_finding_projection(emission.source_row),
    }


def _temporary_expiry_coalescence_finding(
    account: TemporaryExpiryCoalescenceAccount,
    *,
    amendment_id: str,
) -> Finding:
    fact = account.fact
    accounted_emissions = (
        account.retained_emission,
        *account.coalesced_emissions,
    )
    return Finding(
        kind=FI_TEMPORARY_EXPIRY_COALESCENCE_FINDING_KIND,
        role="observation",
        stage="frontend_compile",
        detail={
            "message": (
                "Multiple source operation rows emitted one identical "
                "operation-group expiry fact; one event was retained and "
                "every merged source row is conserved in this account."
            ),
            "rule_id": account.rule_id,
            "rule_family": account.rule_family,
            "reason_code": account.reason_code,
            "strict_mode_disposition": account.strict_mode_disposition,
            "representative_policy": account.representative_policy.value,
            "merged_source_row_count": len(accounted_emissions),
            "retained_event_count": 1,
            "coalesced_duplicate_count": len(
                account.coalesced_emissions
            ),
            "kind": fact.kind,
            "effective": fact.effective,
            "expires": fact.expires,
            "group_id": fact.group_id,
            "binding_mode": fact.binding_mode.value,
            "scope": {
                "target_statute": fact.scope.target_statute,
                "exact_addresses": [
                    _temporary_address_finding_projection(address)
                    for address in fact.scope.exact_addresses
                ],
                "address_prefixes": [
                    _temporary_address_finding_projection(address)
                    for address in fact.scope.address_prefixes
                ],
                "include_future_descendants": (
                    fact.scope.include_future_descendants
                ),
            },
            "source_rows": [
                _temporary_emission_finding_projection(
                    account.retained_emission,
                    disposition="retained",
                ),
                *(
                    _temporary_emission_finding_projection(
                        emission,
                        disposition="coalesced",
                    )
                    for emission in account.coalesced_emissions
                ),
            ],
        },
        source_statute=amendment_id,
        blocking=False,
    )


def _temporary_expiry_representative_residual_finding(
    residual: TemporaryExpiryRepresentativeResidual,
    *,
    amendment_id: str,
) -> Finding:
    fact = residual.fact
    return Finding(
        kind=FI_TEMPORARY_EXPIRY_REPRESENTATIVE_UNRESOLVED_FINDING_KIND,
        role="obligation",
        stage="frontend_compile",
        detail={
            "message": (
                "Equal maximal compatibility keys leave no intrinsic expiry "
                "representative; every input event remains retained."
            ),
            "rule_id": residual.rule_id,
            "rule_family": residual.rule_family,
            "reason_code": residual.reason_code,
            "strict_mode_disposition": residual.strict_mode_disposition,
            "input_emission_count": len(residual.input_emissions),
            "retained_event_count": len(residual.input_emissions),
            "kind": fact.kind,
            "effective": fact.effective,
            "expires": fact.expires,
            "group_id": fact.group_id,
            "binding_mode": fact.binding_mode.value,
            "source_rows": [
                _temporary_emission_finding_projection(
                    emission,
                    disposition="unresolved",
                )
                for emission in residual.input_emissions
            ],
        },
        source_statute=amendment_id,
        blocking=True,
    )


def _temporary_events_for_op(
    op: AmendmentOp,
    amendment_id: str,
    *,
    target_statute: str = "",
) -> tuple[TemporaryEventEmission, ...]:
    """Build executable temporal carriers for one temporary amendment op."""
    operation = op.lo
    source = (
        operation.source
        if operation is not None and operation.source is not None
        else None
    )
    start_date = (source.effective if source is not None else "") or ""
    end_date = (source.expires if source is not None else "") or ""
    raw_source_text = source.raw_text if source is not None else ""
    activation_rule = (
        ActivationRule(
            kind="fixed_date",
            effective_date=start_date,
            raw_text=raw_source_text,
        )
        if start_date
        else ActivationRule(kind="immediate", raw_text=raw_source_text)
    )
    scope = TemporalScope(
        target_statute=target_statute or amendment_id,
        exact_addresses=(operation.target,) if operation is not None else (),
    )
    event_key = (
        _temporary_operation_event_key(operation)
        if operation is not None
        else op.op_id
        or _frontend_target_view(op.target_selector).target_section
        or "op"
    )
    events = [
        TemporalEvent(
            event_id=f"fi-temporary:{amendment_id}:{event_key}:commence",
            kind="commence",
            scope=scope,
            effective=start_date,
            source=source,
            activation_rule=activation_rule,
            group_id=amendment_id,
        )
    ]
    if end_date:
        events.append(
            TemporalEvent(
                event_id=f"fi-temporary:{amendment_id}:{event_key}:expire",
                kind="expire",
                scope=scope,
                expires=end_date,
                source=source,
                group_id=amendment_id,
                # The expiry belongs to this temporary operation's version,
                # not to every historical version already resident at the
                # exact address.  Keep the exact scope as an operation-group
                # carrier so replay can stamp the temporary op without
                # capping durable background text.  A scope-standalone event
                # would end the base version too and would make an expired
                # temporary replacement erase the provision permanently.
                binding_mode=TemporalEventBindingMode.OPERATION_GROUP,
            )
        )
    source_row = TemporaryEventSourceRow(
        operation=operation,
        compatibility_op_id=operation.op_id if operation is not None else "",
    )
    return tuple(
        TemporaryEventEmission(event=event, source_row=source_row)
        for event in events
    )


def _body_text_for_temporary_op(
    op: AmendmentOp,
    *,
    muutos_tree: "etree._Element | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> str:
    """Return amendment-body text for a section-targeted temporary op."""
    if _frontend_target_view(op.target_selector).target_unit_kind != "section" or not _frontend_target_view(op.target_selector).target_section:
        return ""

    target_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section)
    if not target_label:
        return ""

    if source_model is not None:
        result = source_model.lookup_section_payload_text(target_label)
        return result.text if result.lookup_status == "unique" else ""

    if muutos_tree is None:
        return ""
    return _section_payload_text_from_tree(muutos_tree, target_label)


def _section_payload_text_from_tree(
    tree: "etree._Element",
    section_label: str,
) -> str:
    """Return one section's payload text from the canonical source tree."""

    target_label = _norm_num_token(section_label)
    if not target_label:
        return ""
    for section in tree.findall(".//{*}section"):
        num_el = section.find("{*}num")
        if num_el is None or not num_el.text:
            continue
        if _normalize_source_section_num(num_el.text) != target_label:
            continue
        content_nodes = section.findall(".//{*}content")
        if content_nodes:
            return " ".join(
                etree.tostring(node, method="text", encoding="unicode")
                for node in content_nodes
            )
        return etree.tostring(section, method="text", encoding="unicode")
    return ""


def explicit_payload_fixed_term_expiry_date_from_source(
    source_bytes: bytes,
    section_label: str,
) -> date | None:
    """Reconstruct a payload-local fixed-term expiry from the raw source."""

    text = _section_payload_text_from_tree(
        parse_corpus_xml(source_bytes),
        section_label,
    )
    if not text:
        return None
    parsed = parse_whole_law_validity(_normalize_fi_parse_text(text))
    return parsed.valid_until if parsed is not None else None


def _tag_temporary_ops(
    ops: list[AmendmentOp],
    *,
    amendment_id: str,
    target_statute: str = "",
    muutos_tree: "etree._Element | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> tuple[list[AmendmentOp], list[TemporaryEventEmission]]:
    """Return a new list with ``is_temporary=True`` on every op.

    Called when the johtolause contains "väliaikaisesti" (or the source title
    contains "väliaikais").  Emits live ``TemporalEvent`` carriers for the
    temporary window instead of the retired activation-shell helper.

    When the op has already been enriched by ``_enrich_ops_from_amendment_tree``
    (i.e. ``op.lo.source`` is set), the live temporal carrier is populated from
    the OperationSource dates:

    - ``effective`` ← ``op.lo.source.effective`` (effective entry-into-force date)
    - ``expires``   ← ``op.lo.source.expires``   (expiry date, if present)

    When no source dates are available, the event still exists as explicit
    temporal authority, but its begin/end payload remains empty rather than
    being fabricated from provenance.

    This is intentionally conservative: the temporal carrier can always be
    narrowed later by commencement/expiry sentence parsing.
    """
    from lawvm.finland.ops import temporary_signal_for_op

    tagged: list[AmendmentOp] = []
    temporal_events: list[TemporaryEventEmission] = []
    for op in ops:
        if temporary_signal_for_op(op):
            tagged.append(op)
            continue
        tagged_op = dc_replace(op, is_temporary=True)
        tagged_op = _apply_inferred_payload_expiry_to_temporary_ops(
            [tagged_op],
            muutos_tree=muutos_tree,
            source_model=source_model,
        )[0]
        temporal_events.extend(
            _temporary_events_for_op(
                tagged_op,
                amendment_id,
                target_statute=target_statute,
            )
        )
        tagged.append(tagged_op)
    return tagged, temporal_events


def _apply_inferred_payload_expiry_to_temporary_ops(
    ops: list[AmendmentOp],
    *,
    muutos_tree: "etree._Element | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> list[AmendmentOp]:
    """Stamp inferred expiry on temporary ops when payload text names tax years.

    This is a bounded Finland-local recovery for older temporary tax provisions
    that never include an explicit ``on voimassa`` sunset clause. We only infer
    expiry when the op is already temporary and the amendment body itself names a
    closed tax-year window.
    """
    from lawvm.finland.ops import temporary_signal_for_op

    patched: list[AmendmentOp] = []
    for op in ops:
        lo = op.lo
        source = lo.source if (lo is not None and lo.source is not None) else None
        if (
            lo is not None
            and
            source is not None
            and temporary_signal_for_op(op)
            and not source.expires
        ):
            inferred = _infer_expiry_date_from_temporary_payload_text(
                _body_text_for_temporary_op(
                    op,
                    muutos_tree=muutos_tree,
                    source_model=source_model,
                )
            )
            if (
                inferred is not None
                and not _expiry_date_precedes_effective_date(inferred, source.effective)
            ):
                patched.append(
                    dc_replace(
                        op,
                        lo=dc_replace(
                            lo,
                            # inferred tax-year sunset is the inclusive Dec 31 of
                            # the latest named year; kernel `expires` is exclusive.
                            source=dc_replace(
                                source,
                                expires=expires_on_from_valid_until(inferred).isoformat(),
                            ),
                        ),
                    )
                )
                continue
        patched.append(op)
    return patched


def _explicit_payload_fixed_term_expiry_date(
    op: AmendmentOp,
    *,
    muutos_tree: "etree._Element | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> date | None:
    """Return the explicit fixed-term expiry stated in a whole-section payload.

    This owns the case where the amendment replaces/inserts a temporary section
    whose own payload says "Tämä laki/asetus ... on voimassa D asti". The
    existing whole-law validity parser owns that clause shape; this helper only
    binds the parsed bound to the already-typed op target carrying that payload.
    """
    if _frontend_target_view(op.target_selector).target_unit_kind != "section" or not _frontend_target_view(op.target_selector).target_section:
        return None
    if source_model is not None:
        has_validity_literal = source_model.unique_section_source_text_contains(
            _frontend_target_view(op.target_selector).target_section,
            "voimassa",
        )
        if has_validity_literal is False:
            return None
    text = _body_text_for_temporary_op(
        op,
        muutos_tree=muutos_tree,
        source_model=source_model,
    )
    if not text and op.lo is not None and op.lo.payload is not None:
        if op.lo.payload.kind is not IRNodeKind.SECTION:
            return None
        text = irnode_to_text(op.lo.payload)
    if not text:
        return None
    parsed = parse_whole_law_validity(_normalize_fi_parse_text(text))
    return parsed.valid_until if parsed is not None else None


def _stamp_explicit_payload_fixed_term_expiry(
    ops: list[AmendmentOp],
    *,
    muutos_tree: "etree._Element | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
) -> list[AmendmentOp]:
    """Stamp explicit payload-local fixed-term expiry onto matching op sources."""
    patched: list[AmendmentOp] = []
    for op in ops:
        lo = op.lo
        source = lo.source if (lo is not None and lo.source is not None) else None
        if lo is None or source is None or source.expires:
            patched.append(op)
            continue
        expiry = _explicit_payload_fixed_term_expiry_date(
            op,
            muutos_tree=muutos_tree,
            source_model=source_model,
        )
        if expiry is None or _expiry_date_precedes_effective_date(expiry, source.effective):
            patched.append(op)
            continue
        patched.append(
            dc_replace(
                op,
                lo=dc_replace(
                    lo,
                    source=dc_replace(
                        source,
                        expires=expires_on_from_valid_until(expiry).isoformat(),
                    ),
                ),
            )
        )
    return patched


def _tag_expiring_source_ops(
    ops: list[AmendmentOp],
    *,
    amendment_id: str,
    target_statute: str = "",
) -> tuple[list[AmendmentOp], list[TemporaryEventEmission]]:
    """Promote ops with typed finite source expiry to temporary ops.

    Whole-amendment fixed-term clauses are parsed into ``OperationSource.expires``
    during metadata enrichment. That typed source bound must become an explicit
    temporal carrier even when the drafting text does not contain the word
    ``väliaikaisesti`` and the fixed term lives in the amendment's own
    entry-into-force clause rather than inside the provision payload.
    """
    from lawvm.finland.ops import temporary_signal_for_op

    tagged: list[AmendmentOp] = []
    temporal_events: list[TemporaryEventEmission] = []
    for op in ops:
        if temporary_signal_for_op(op):
            tagged.append(op)
            continue
        if op.op_type not in {OpType.REPLACE, OpType.INSERT}:
            tagged.append(op)
            continue
        source = op.lo.source if (op.lo is not None and op.lo.source is not None) else None
        if source is None or not source.expires:
            tagged.append(op)
            continue
        tagged_op = dc_replace(op, is_temporary=True)
        tagged.append(tagged_op)
        temporal_events.extend(
            _temporary_events_for_op(
                tagged_op,
                amendment_id,
                target_statute=target_statute,
            )
        )
    return tagged, temporal_events


# ---------------------------------------------------------------------------
# _extract_temporary_targets_from_johtolause — per-op temporary scoping
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _TemporaryTargetScopes:
    """Typed temporary target levels recovered from one johtolause.

    ``sections`` remains iterable/equality-compatible with the former
    ``frozenset[str]`` return so existing diagnostic callers keep their narrow
    projection.  Chapter labels travel on their own explicitly levelled field;
    no later stage has to infer an address level from a bare label.
    """

    sections: frozenset[str]
    chapters: frozenset[str] = frozenset()
    # Source excerpts of temporariness mentions no target was read from.
    # Nothing is tagged for them; the caller emits a blocking residual.
    unresolved: tuple[str, ...] = ()

    def __contains__(self, label: object) -> bool:
        return label in self.sections

    def __iter__(self) -> Iterator[str]:
        return iter(self.sections)

    def __len__(self) -> int:
        return len(self.sections)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, _TemporaryTargetScopes):
            return (
                self.sections == other.sections
                and self.chapters == other.chapters
                and self.unresolved == other.unresolved
            )
        if isinstance(other, (set, frozenset)):
            return self.sections == other
        return NotImplemented

TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND = "TIME.TEMPORARY_SCOPE_UNRESOLVED"
_SECTION_LABEL_LIST_TOKEN_CATS = frozenset({"NUM", "LETTER", "DASH", "COMMA", "CONJ"})
_TEMPORARY_CLAUSE_END_TOKEN_CATS = frozenset({"VERB", "TEMPORAL", "PROV", "END"})


def _temporary_target_list_continues(after_adverb: str) -> bool:
    """True when another ``§`` follows the first one before the clause ends.

    ``väliaikaisesti 14 §, 20 §:n 1 momentti …`` names more targets than the
    first label list; whether the adverb covers them is not read here.
    """
    pykala_seen = False
    for token in tokenize(after_adverb):
        if token.cat in _TEMPORARY_CLAUSE_END_TOKEN_CATS:
            return False
        if token.cat == "PYKALA":
            if pykala_seen:
                return True
            pykala_seen = True
    return False


def _is_section_label_list(fragment: str) -> bool:
    """True when *fragment* is only a section-label list such as ``58 c–58 h ja 59 a``.

    Labels lexed from any other text between ``väliaikaisesti`` and its ``§``
    (a statute name, a postposed ``N § väliaikaisesti, M``) do not name the
    temporary target.
    """
    tokens = tokenize(fragment)
    return (
        bool(tokens)
        and tokens[0].cat == "NUM"
        and all(token.cat in _SECTION_LABEL_LIST_TOKEN_CATS for token in tokens)
    )

# "väliaikaisesti" token
_VAALIAIKAISESTI_RE = compile_classifier_regex(r'\bväliaikaisesti\b', re.IGNORECASE, classifier_id="fi.frontend_compile.vaaliaikaisesti_re")
# Valid Finnish section label: one or more digits followed by optional letter suffix
# e.g. "5", "21b", "16g", "87a"
_VALID_SECTION_LABEL_RE = compile_classifier_regex(
    r'^\d+[a-z]*$',
    re.IGNORECASE,
    classifier_id="fi.frontend_compile.valid_section_label",
    enable_prefilter=True,
)
_SECTION_REF_RE = re.compile(r'(\d+\s*[a-z]*)\s*§', re.IGNORECASE)
_TEMPORARY_MOMENT_SCOPE_RE = re.compile(
    r'^\s*(?:uusi|uudet)\s+\d+(?:\s*(?:,|ja|sekä|\-|–)\s*\d+)*\s+moment',
    re.IGNORECASE,
)


def _infer_temporary_targets_from_preceding_section_context(
    johto: str,
    *,
    vaali_start: int,
    after_vaali: str,
) -> frozenset[str]:
    """Recover section-scoped temporariness for ``uusi N momentti`` clauses.

    Some mixed amendments scope ``väliaikaisesti`` only to a new subsection
    under an already named section, for example:

      ``... lisätään 51 §:ään ... väliaikaisesti uusi 5 momentti ...``

    In that shape there is no section label after ``väliaikaisesti`` to parse,
    but the host section is still explicit in the immediately preceding clause.
    """
    lookahead = after_vaali[:80]
    # lawvm-regex: prefilter bounded `uusi N moment...` modifier-shape gate over owned johto lookahead; mints no legal state
    if _TEMPORARY_MOMENT_SCOPE_RE.match(lookahead) is None:
        return frozenset()

    # lawvm-regex: owning_parser host-section label scan over the owned johto preceding väliaikaisesti; not a cross-plane raw_text read
    preceding_matches = list(_SECTION_REF_RE.finditer(johto[:vaali_start]))
    if not preceding_matches:
        return frozenset()

    candidate = _norm_num_token(preceding_matches[-1].group(1))
    # lawvm-regex: prefilter valid section-label shape gate on a normalized token; mints no legal state
    if not candidate or _VALID_SECTION_LABEL_RE.match(candidate) is None:
        return frozenset()

    return frozenset({candidate})


def _temporary_scope_excerpt(johto: str, start: int) -> str:
    """Return the ~400-character johtolause window around a temporariness mention."""
    return " ".join(johto[max(0, start - 150) : start + 250].split())


def _every_verb_clause_is_temporary(johto: str) -> bool:
    """True when the adverb ``väliaikaisesti`` modifies every operative verb.

    Two constructions put every operation of the johtolause in the temporary
    scope: each operative verb is immediately followed by the adverb
    (``muutetaan väliaikaisesti …``), or a single operative verb ends in the
    adverb and the closing formula (``… väliaikaisesti seuraavasti:``,
    ``… väliaikaisesti näin kuuluvaksi:``). Any other placement may modify
    only part of the johtolause.
    """
    tokens = tokenize(johto)
    verbs = [index for index, token in enumerate(tokens) if token.cat == "VERB"]
    if not verbs:
        return False
    if all(index + 1 < len(tokens) and tokens[index + 1].cat == "TEMPORAL" for index in verbs):
        return True
    if len(verbs) != 1:
        return False
    for index, token in enumerate(tokens):
        if token.cat != "TEMPORAL":
            continue
        closing = [following.text.lower().rstrip(":") for following in tokens[index + 1 :]]
        if closing in (["seuraavasti"], ["näin", "kuuluvaksi"]):
            return True
    return False


def _extract_temporary_targets_from_johtolause(
    johto: str,
) -> _TemporaryTargetScopes | None:
    """Determine which structural labels are in the temporary scope.

    Returns:
    - ``None``          — whole-amendment is temporary (tag ALL ops).  Returned
                          only when no occurrence names a target and
                          ``väliaikaisesti`` modifies every operative verb
                          (:func:`_every_verb_clause_is_temporary`).
    - ``_TemporaryTargetScopes`` — only ops whose explicitly typed target level
      and label match one of these sets should be tagged.  A temporariness
      mention that yields no target is carried in ``unresolved``; it never
      widens the scope to the whole amendment.

    Algorithm:
    1. Find each ``väliaikaisesti`` in the johtolause.
    2. Collect the text fragment between ``väliaikaisesti`` and the first
       ``§`` that follows it (the natural Finnish section-group terminator).
    3. Strip a leading ``uusi``/``uudet`` word (common before section numbers
       in insertion clauses).
    4. Parse and filter to *valid* section labels (digits + optional suffix).
    5. If valid labels are found, return them (section-scoped).
    6. Otherwise return ``None`` only for the whole-johtolause constructions;
       every other occurrence is ``unresolved``.

    Examples::

        # Whole-amendment: the adverb follows the only verb
        "muutetaan väliaikaisesti testilain 5 §"
        # fragment = "testilain 5" → "testilain5" not valid → None (whole)

        # Unresolved: the adverb sits inside a back-reference
        "muutetaan X lain 5 §, sellaisena kuin se on väliaikaisesti muutettuna"
        # no target, adverb does not follow the verb → unresolved

        # Section-scoped: clean section number follows väliaikaisesti
        "lisätään lakiin uusi 4 a §, väliaikaisesti uusi 21 b § sekä ..."
        # fragment = "21 b" → {"21b"} valid → frozenset({"21b"})

        # Section-scoped in multi-verb clause
        "muutetaan X lain 5 § ja lisätään väliaikaisesti uusi 6 §"
        # fragment = "6" → {"6"} valid → frozenset({"6"})
    """
    # lawvm-regex: prefilter väliaikaisesti adverb presence guard over owned johto; mints no legal state
    if _VAALIAIKAISESTI_RE.search(johto) is None:
        # ``väliaikais…`` without the adverb, e.g. a cited title
        # ``… väliaikaisesta muuttamisesta annettu laki``: no temporary target.
        lowered = johto.lower()
        return _TemporaryTargetScopes(
            sections=frozenset(),
            unresolved=(_temporary_scope_excerpt(johto, max(0, lowered.find("väliaikais"))),),
        )

    all_valid_labels: set[str] = set()
    all_valid_chapters: set[str] = set()
    unresolved: list[str] = []
    labels_discarded = False
    # lawvm-regex: prefilter per-occurrence väliaikaisesti adverb scan over owned johto; mints no legal state
    occurrences = list(_VAALIAIKAISESTI_RE.finditer(johto))
    for occurrence_index, m_vaali in enumerate(occurrences):
        after_vaali = johto[m_vaali.end():]
        # A chapter read after the next adverb belongs to that adverb.
        own_span_end = (
            occurrences[occurrence_index + 1].start() - m_vaali.end()
            if occurrence_index + 1 < len(occurrences)
            else len(after_vaali)
        )

        valid_labels: frozenset[str] = frozenset()
        occurrence_discarded = False

        # Find the first "§" after this "väliaikaisesti"
        pykala_pos = after_vaali.find('§')
        if pykala_pos >= 0:
            section_fragment = after_vaali[:pykala_pos]
            # Strip a leading "uusi" / "uudet" word (insertion clauses)
            section_fragment = _TEMPORARY_SECTION_PREFIX_RE.sub("", section_fragment)
            raw_labels = _parse_section_list_labels(section_fragment)

            # Filter: keep only labels that look like valid Finnish section identifiers.
            # "testilain5", "xlain5", etc. are statute-name artifacts → discard.
            valid_labels = frozenset(
                # lawvm-regex: prefilter valid section-label shape filter on normalized tokens; mints no legal state
                lbl for lbl in raw_labels if _VALID_SECTION_LABEL_RE.match(lbl)
            )
            if valid_labels and not _is_section_label_list(section_fragment):
                valid_labels = frozenset()
                labels_discarded = occurrence_discarded = True
                unresolved.append(_temporary_scope_excerpt(johto, m_vaali.start()))
            elif valid_labels and _temporary_target_list_continues(after_vaali):
                unresolved.append(_temporary_scope_excerpt(johto, m_vaali.start()))

        if not valid_labels and not occurrence_discarded:
            valid_labels = _infer_temporary_targets_from_preceding_section_context(
                johto,
                vaali_start=m_vaali.start(),
                after_vaali=after_vaali,
            )

        all_valid_labels.update(valid_labels)

        # Chapter targets use the same typed provision-reference parser as the
        # expiry metadata path.  The regex only locates a bounded candidate;
        # only a parser result carrying ``chapter`` is admitted.  This covers
        # ``väliaikaisesti lakiin uusi 2 a luku`` without treating a nearby
        # section number as a chapter by string coincidence.
        occurrence_chapters: set[str] = set()
        for chapter_match in _TEMPORARY_CHAPTER_TARGET_RE.finditer(after_vaali):
            chapter_ref = _TEMPORARY_SECTION_PREFIX_RE.sub("", chapter_match.group(0))
            for target in parse_body_provision_tail(chapter_ref):
                if target.chapter:
                    all_valid_chapters.add(_norm_num_token(target.chapter))
                    if chapter_match.start() < own_span_end:
                        occurrence_chapters.add(_norm_num_token(target.chapter))
        if not valid_labels and not occurrence_chapters and not occurrence_discarded:
            unresolved.append(_temporary_scope_excerpt(johto, m_vaali.start()))

    if (
        not all_valid_labels
        and not all_valid_chapters
        and not labels_discarded
        and _every_verb_clause_is_temporary(johto)
    ):
        return None

    return _TemporaryTargetScopes(
        sections=frozenset(all_valid_labels),
        chapters=frozenset(all_valid_chapters),
        unresolved=tuple(unresolved),
    )


# ---------------------------------------------------------------------------
# Enacting-formula body INSERT fallback
# ---------------------------------------------------------------------------

_ENACTING_FORMULA_EXACT = "eduskunnan päätöksen mukaisesti"
_LETTER_SUFFIX_NUM_RE = compile_classifier_regex(
    r"^\d+\s+[a-z]\s*§",
    re.IGNORECASE,
    classifier_id="fi.frontend_compile.letter_suffix_num",
    enable_prefilter=True,
)
_PLAIN_SECTION_NUM_RE = compile_classifier_regex(
    r"^\d+\s*§",
    re.IGNORECASE,
    classifier_id="fi.frontend_compile.plain_section_num",
    enable_prefilter=True,
)
_OPERATIVE_VERB_RE = compile_classifier_regex(r"\b(?:kumotaan|muutetaan|lisätään|poistetaan|siirretään)\b", re.IGNORECASE, classifier_id="fi.frontend_compile.operative_verb_re")
_BODY_ONLY_ITEM_LABEL_RE = compile_classifier_regex(
    r"^\s*(\d+[a-z]?)\)",
    classifier_id="fi.frontend_compile.body_only_item_label",
    enable_prefilter=True,
)
# Structural-target marker in a johtolause (hoisted per §1.11 from the act-wide
# body-recovery fallback guard); presence means the johto already names a target.
_JOHTO_STRUCTURAL_TARGET_MARKER_RE = compile_classifier_regex(r"\b(?:§|luku|luvun|osa|osan|liite|liitteen)\b", classifier_id="fi.frontend_compile.johto_structural_target_marker_re")


def _body_direct_sections(muutos_tree: "etree._Element") -> "list[etree._Element]":
    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    direct_sections = list(body.findall("./{*}section"))
    if direct_sections:
        return direct_sections
    sections: list[etree._Element] = []
    for container in body.findall("./{*}hcontainer"):
        name = (container.get("name") or "").strip()
        if name in {"entryIntoForce", "conclusions", "signatures"}:
            continue
        sections.extend(container.findall("./{*}section"))
    return sections


def _body_section_groups(muutos_tree: "etree._Element") -> "list[tuple[etree._Element, tuple[etree._Element, ...]]]":
    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    groups: list[tuple[etree._Element, list[etree._Element]]] = []

    containers = list(body.findall("./{*}hcontainer"))
    if not containers:
        return [(section, ()) for section in body.findall("./{*}section")]

    for container in containers:
        name = (container.get("name") or "").strip()
        if name in {"entryIntoForce", "conclusions", "signatures"}:
            continue
        for child in container:
            child_tag = _direct_child_localname(child)
            if child_tag == "section":
                groups.append((child, []))
            elif child_tag == "subsection" and groups:
                groups[-1][1].append(child)

    return [(section, tuple(orphans)) for section, orphans in groups]


def _is_body_only_amendment_surface(johto: str, source_title: str) -> bool:
    cleaned_johto = _WHITESPACE_RE.sub(" ", johto or "").strip().lower()
    cleaned_title = _WHITESPACE_RE.sub(" ", source_title or "").strip().lower()
    # lawvm-regex: prefilter operative-verb presence guard over owned johto (any verb -> not a body-only surface); mints no legal state
    if not cleaned_johto or _OPERATIVE_VERB_RE.search(cleaned_johto):
        return False
    if "muuttamisesta" not in cleaned_title or "kumoamisesta" in cleaned_title:
        return False
    return "päätöksen mukaisesti" in cleaned_johto or cleaned_johto.endswith("esittelystä")


def _section_label_from_xml(sec: "etree._Element") -> str:
    num_el = sec.find("{*}num")
    if num_el is None:
        return ""
    return _norm_num_token(num_el.text or "")


def _live_subsection_label_for_item(section: IRNode, item_label: str) -> int | None:
    hits: set[int] = set()
    for child in section.children:
        if child.kind is not IRNodeKind.SUBSECTION or child.label is None:
            continue
        for grandchild in child.children:
            if grandchild.kind is IRNodeKind.PARAGRAPH and _norm_num_token(str(grandchild.label or "")) == item_label:
                try:
                    hits.add(int(str(child.label)))
                except ValueError:
                    continue
    if len(hits) != 1:
        return None
    return next(iter(hits))


def _body_section_item_labels(
    sec: "etree._Element",
    orphan_subsections: "tuple[etree._Element, ...]" = (),
) -> list[str]:
    labels: list[str] = []
    p_elements = list(sec.findall(".//{*}p"))
    for orphan in orphan_subsections:
        p_elements.extend(orphan.findall(".//{*}p"))
    for p_el in p_elements:
        text = _WHITESPACE_RE.sub(" ", etree.tostring(p_el, method="text", encoding="unicode")).strip()
        # lawvm-regex: prefilter leading item-label lexer over the amendment's own body <p> text payload; pure label-token shape, mints no legal state
        match = _BODY_ONLY_ITEM_LABEL_RE.match(text)
        if match:
            labels.append(_norm_num_token(match.group(1)))
    return [label for label in labels if label]


def _section_has_direct_omission(sec: "etree._Element") -> bool:
    for child in sec:
        tag = _direct_child_localname(child)
        if tag == "omission":
            return True
        if tag == "p" and (child.get("class") or "").strip() == "omission":
            return True
        if tag == "hcontainer" and (child.get("name") or "").strip() == "omission":
            return True
    return False


def _section_direct_payload_paragraph_count(
    sec: "etree._Element",
    orphan_subsections: "tuple[etree._Element, ...]" = (),
) -> int:
    count = 0
    for child in sec:
        if _direct_child_localname(child) != "p":
            continue
        if (child.get("class") or "").strip() == "omission":
            continue
        text = _WHITESPACE_RE.sub(" ", etree.tostring(child, method="text", encoding="unicode")).strip()
        if text:
            count += 1
    for orphan in orphan_subsections:
        text = _WHITESPACE_RE.sub(" ", etree.tostring(orphan, method="text", encoding="unicode")).strip()
        if text:
            count += 1
    for child in sec:
        if _direct_child_localname(child) != "subsection":
            continue
        text = _WHITESPACE_RE.sub(" ", etree.tostring(child, method="text", encoding="unicode")).strip()
        # lawvm-regex: prefilter item-label lexer over the amendment's own body subsection text payload (excludes item-labelled subsections from the count); mints no legal state
        if text and not _BODY_ONLY_ITEM_LABEL_RE.match(text):
            count += 1
    return count


def _xml_text(element: "etree._Element") -> str:
    return _WHITESPACE_RE.sub(" ", etree.tostring(element, method="text", encoding="unicode")).strip()


def _act_wide_sparse_subsection_text_blocks(sec: "etree._Element") -> tuple[str, ...]:
    """Return sparse unnumbered subsection blocks carried by one body section.

    This recognizes a narrow AKN shape used by act-wide ``muutetaan ...
    seuraavasti`` amendments: the body section has a direct leading omission and
    one unnumbered subsection whose intro/paragraph children carry consecutive
    changed live moments, with an omission marker preserving the tail.
    """
    if not _section_has_direct_omission(sec):
        return ()
    subsections = [child for child in sec if _direct_child_localname(child) == "subsection"]
    if len(subsections) != 1:
        return ()
    subsection = subsections[0]
    blocks: list[str] = []
    saw_omission = False
    for child in subsection:
        tag = _direct_child_localname(child)
        if tag == "hcontainer" and (child.get("name") or "").strip() == "omission":
            saw_omission = True
            continue
        if tag in {"intro", "paragraph", "content", "p"}:
            text = _xml_text(child)
            if text:
                blocks.append(text)
    if not saw_omission or len(blocks) < 2:
        return ()
    return tuple(blocks)


def _unique_live_subsection_window_for_text_blocks(
    live_section: IRNode,
    blocks: tuple[str, ...],
) -> tuple[int, ...]:
    live_subsections = [
        child
        for child in live_section.children
        if child.kind is IRNodeKind.SUBSECTION and str(child.label or "").isdigit()
    ]
    if not blocks or len(blocks) > len(live_subsections):
        return ()

    matches: list[tuple[float, tuple[int, ...]]] = []
    for start in range(0, len(live_subsections) - len(blocks) + 1):
        window = live_subsections[start : start + len(blocks)]
        scores = [
            SequenceMatcher(
                None,
                block,
                _WHITESPACE_RE.sub(" ", irnode_to_text(live_subsection)).strip(),
            ).ratio()
            for block, live_subsection in zip(blocks, window, strict=True)
        ]
        if all(score >= 0.70 for score in scores):
            labels = tuple(int(str(live_subsection.label)) for live_subsection in window)
            matches.append((sum(scores) / len(scores), labels))

    if len(matches) != 1:
        return ()
    return matches[0][1]


def _next_integer_subsection_label(section: IRNode) -> int | None:
    labels: list[int] = []
    for child in section.children:
        if child.kind is not IRNodeKind.SUBSECTION or child.label is None:
            continue
        try:
            labels.append(int(str(child.label)))
        except ValueError:
            return None
    if not labels:
        return 1
    return max(labels) + 1


def _extract_enacting_formula_body_insert_ops_fallback(
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
) -> "list[AmendmentOp]":
    """Recover INSERT ops from amendments that encode only the enacting formula.

    Some older amendments (e.g. 1997/147) have only "Eduskunnan päätöksen
    mukaisesti" as their enacting clause, body sections without eId attributes,
    and no block-level amendment instructions.  The johtolause extraction paths
    all return empty, causing the amendment to be silently skipped.

    For these amendments, body sections with letter suffixes (e.g. "26 a §")
    that do not yet exist in the master statute are genuinely new insertions.
    Plain-number sections are ignored — they are presumed replacements handled
    by later amendments with proper johtolause.

    Conditions for triggering:
    - johto (after normalization) matches exactly the enacting formula
    - body has at least one section without an eId attribute
    - at least one such section has a letter-suffix label absent from master
    """
    cleaned = _WHITESPACE_RE.sub(" ", johto).strip().lower()
    if cleaned != _ENACTING_FORMULA_EXACT:
        return []
    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    sections_no_eid = [s for s in body.findall(".//{*}section") if not s.get("eId")]
    if not sections_no_eid:
        return []
    ops: list[AmendmentOp] = []
    for sec in sections_no_eid:
        num_el = sec.find("{*}num")
        if num_el is None:
            continue
        num_text = (num_el.text or "").strip()
        # lawvm-regex: prefilter letter-suffix num-shape lexer over the amendment's own body <num> payload (gates INSERT fallback); pure label-token shape, mints no legal state
        if not _LETTER_SUFFIX_NUM_RE.match(num_text):
            continue  # plain-number sections handled elsewhere
        label = _norm_num_token(num_text)
        if not label:
            continue
        if master.find_section(label) is not None:
            continue  # already exists — not a new INSERT
        ops.append(AmendmentOp(op_id="", op_type=OpType.INSERT, **fi_section_target(label)))
    return ops


def _enacting_formula_body_insert_unowned_section_findings(
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
    *,
    accepted_ops: "list[AmendmentOp]",
    amendment_id: str,
) -> "list[Finding]":
    """Own sibling body sections skipped by the enacting-formula insert fallback."""
    cleaned = _WHITESPACE_RE.sub(" ", johto).strip().lower()
    if cleaned != _ENACTING_FORMULA_EXACT:
        return []

    accepted_targets = {
        _frontend_target_view(op.target_selector).target_section
        for op in accepted_ops
        if op.op_type == OpType.INSERT and _frontend_target_view(op.target_selector).target_unit_kind == "section" and _frontend_target_view(op.target_selector).target_section
    }
    if not accepted_targets:
        return []

    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    sections_no_eid = [s for s in body.findall(".//{*}section") if not s.get("eId")]
    findings: list[Finding] = []
    for index, sec in enumerate(sections_no_eid):
        num_el = sec.find("{*}num")
        if num_el is None:
            num_text = ""
            label = ""
            reason_code = "missing_num"
        else:
            num_text = (num_el.text or "").strip()
            label = _norm_num_token(num_text)
            if label in accepted_targets:
                continue
            # lawvm-regex: prefilter letter-suffix num-shape lexer over the amendment's own body <num> payload (diagnostic reason_code); pure label-token shape, mints no legal state
            if not _LETTER_SUFFIX_NUM_RE.match(num_text):
                # lawvm-regex: prefilter plain-num shape classification over the amendment's own body <num> payload (diagnostic reason_code); mints no legal state
                if _PLAIN_SECTION_NUM_RE.match(num_text):
                    reason_code = "plain_number_not_owned_by_insert_fallback"
                else:
                    reason_code = "unsupported_num_shape"
            elif not label:
                reason_code = "unparseable_section_label"
            elif master.find_section(label) is not None:
                reason_code = "existing_letter_section_not_inserted"
            else:
                reason_code = "letter_section_not_selected"
        findings.append(
            Finding(
                kind="PARSE.UNOWNED_BODY_SECTION",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": "Enacting-formula body insert fallback left a sibling body section unowned.",
                    "fallback_rule": "_extract_enacting_formula_body_insert_ops_fallback",
                    "reason_code": reason_code,
                    "section_index": index,
                    "num_text": num_text,
                    "target_section": label,
                    "accepted_insert_targets": sorted(accepted_targets),
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    return findings


def _extract_enacting_formula_body_replace_ops_fallback(
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
) -> "list[AmendmentOp]":
    """Recover one direct section REPLACE from enacting-formula-only amendments.

    Some amendments carry only the ceremonial formula ``Eduskunnan päätöksen
    mukaisesti`` in the preamble and encode the operative change directly as one
    numbered section under ``statuteProvisionsWrapper``. In that bounded shape,
    a lone plain-number section that already exists in the master statute is an
    explicit whole-section replacement, not a new insert.

    Guardrails:
    - johto must match the exact ceremonial formula
    - body must not contain parts/chapters
    - there must be exactly one section without an eId
    - the section label must be a plain-number section already present in master
    """
    cleaned = _WHITESPACE_RE.sub(" ", johto).strip().lower()
    if cleaned != _ENACTING_FORMULA_EXACT:
        return []
    body = muutos_tree.find(".//{*}body")
    if body is None:
        return []
    if body.find(".//{*}chapter") is not None or body.find(".//{*}part") is not None:
        return []
    sections_no_eid = [s for s in body.findall(".//{*}section") if not s.get("eId")]
    if len(sections_no_eid) != 1:
        return []
    sec = sections_no_eid[0]
    num_el = sec.find("{*}num")
    if num_el is None:
        return []
    num_text = (num_el.text or "").strip()
    # lawvm-regex: prefilter plain-num shape gate over the amendment's own body <num> payload (ceremonial-formula REPLACE fallback); pure label-token shape, mints no legal state
    if not _PLAIN_SECTION_NUM_RE.match(num_text):
        return []
    label = _norm_num_token(num_text)
    if not label or master.find_section(label) is None:
        return []
    return [AmendmentOp(op_id="", op_type=OpType.REPLACE, **fi_section_target(label))]


def _extract_ceremonial_body_only_ops_fallback(
    johto: str,
    source_title: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
) -> "list[AmendmentOp]":
    """Recover sparse body-only amendments with no operative preamble.

    Some decree amendments publish only a ceremonial preamble and encode the
    operative surface as body sections. The title supplies amendment character
    (``... muuttamisesta``); the body supplies explicit provision labels. This
    fallback owns only labels visible in the body and only against matching live
    state:

    - body item labels become item-level REPLACE/INSERT ops under the unique
      live subsection that owns the item list;
    - a direct omission followed by one body paragraph appends a new subsection;
    - one direct body paragraph with no omission replaces subsection 1, keeping
      the existing section heading outside the mutation boundary.
    """
    if not _is_body_only_amendment_surface(johto, source_title):
        return []
    if muutos_tree.find(".//{*}chapter") is not None or muutos_tree.find(".//{*}part") is not None:
        return []

    ops: list[AmendmentOp] = []
    for sec, orphan_subsections in _body_section_groups(muutos_tree):
        section_label = _section_label_from_xml(sec)
        if not section_label:
            continue
        live_section = master.find_section(section_label)
        if live_section is None:
            continue

        item_labels = _body_section_item_labels(sec, orphan_subsections)
        if item_labels:
            existing_owner_labels = {
                owner_label
                for item_label in item_labels
                for owner_label in [_live_subsection_label_for_item(live_section, item_label)]
                if owner_label is not None
            }
            if len(existing_owner_labels) != 1:
                continue
            [owner_label] = list(existing_owner_labels)
            for item_label in item_labels:
                op_type = OpType.REPLACE if _live_subsection_label_for_item(live_section, item_label) is not None else OpType.INSERT
                ops.append(
                    AmendmentOp(
                        op_id="",
                        op_type=op_type,
                        **fi_section_target(
                            section_label,
                            subsection=owner_label,
                            item=item_label,
                        ),
                    )
                )
            continue

        direct_payload_count = _section_direct_payload_paragraph_count(sec, orphan_subsections)
        if direct_payload_count != 1:
            continue
        if _section_has_direct_omission(sec):
            next_label = _next_integer_subsection_label(live_section)
            if next_label is None:
                continue
            ops.append(
                AmendmentOp(
                    op_id="",
                    op_type=OpType.INSERT,
                    **fi_section_target(section_label, subsection=next_label),
                )
            )
            continue
        if _live_subsection_label_for_item(live_section, "1") is None and live_section.children:
            ops.append(
                AmendmentOp(
                    op_id="",
                    op_type=OpType.REPLACE,
                    **fi_section_target(section_label, subsection=1),
                )
            )

    return _dedupe_fallback_ops_ir(ops)


def _extract_act_wide_body_section_replace_ops_fallback(
    johto: str,
    source_title: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
) -> "list[AmendmentOp]":
    """Recover body-labelled section replacements from act-wide change formulas.

    Some Finnish amendment regulations say only that the named act/regulation is
    changed ``seuraavasti`` and leave the concrete provision labels to the
    body.  In that bounded shape the body section labels are source-owned target
    evidence.  This recovery deliberately refuses formulas that already name a
    section, chapter, part, or appendix target in the preamble.
    """
    cleaned_johto = _WHITESPACE_RE.sub(" ", johto or "").strip().lower()
    cleaned_title = _WHITESPACE_RE.sub(" ", source_title or "").strip().lower()
    if "muutetaan" not in cleaned_johto or "seuraavasti" not in cleaned_johto:
        return []
    if "muuttamisesta" not in cleaned_title or "kumoamisesta" in cleaned_title:
        return []
    # lawvm-regex: prefilter structural-target marker guard over owned johto (refuses act-wide body recovery when the johto already names a structural target); mints no legal state
    if _JOHTO_STRUCTURAL_TARGET_MARKER_RE.search(cleaned_johto):
        return []
    if muutos_tree.find(".//{*}chapter") is not None or muutos_tree.find(".//{*}part") is not None:
        return []

    ops: list[AmendmentOp] = []
    seen: set[str] = set()
    for sec, _orphan_subsections in _body_section_groups(muutos_tree):
        section_label = _section_label_from_xml(sec)
        if not section_label or section_label in seen:
            return []
        live_section = master.find_section(section_label)
        if live_section is None:
            return []
        seen.add(section_label)
        sparse_blocks = _act_wide_sparse_subsection_text_blocks(sec)
        sparse_targets = _unique_live_subsection_window_for_text_blocks(live_section, sparse_blocks)
        if sparse_blocks and not sparse_targets:
            return []
        if sparse_targets:
            for target_paragraph in sparse_targets:
                ops.append(
                    AmendmentOp(
                        op_id="",
                        op_type=OpType.REPLACE,
                        **fi_section_target(section_label, subsection=target_paragraph),
                    )
                )
            continue
        ops.append(
            AmendmentOp(
                op_id="",
                op_type=OpType.REPLACE,
                **fi_section_target(section_label),
            )
        )
    return _dedupe_fallback_ops_ir(ops)


def _accepted_fallback_op_findings(
    ops: "list[AmendmentOp]",
    *,
    amendment_id: str,
    source: str,
    rule_id: str,
    johto: str,
) -> "list[Finding]":
    """Emit one witnessed observation per executable op minted from raw text.

    A heuristic fallback recognizer minted these ops from raw johtolause because
    no typed parser owned the clause. Each minted op carries ``witness_rule_id``
    and ``fallback_provenance``; this records the matching finding so the
    raw-text mint is a first-class evidence object, never a silent legal-state
    move (no-representation-regression witness exception).
    """
    findings: "list[Finding]" = []
    johto_preview = _WHITESPACE_RE.sub(" ", johto or "").strip()[:240]
    for op in ops:
        findings.append(
            Finding(
                kind="PARSE.FALLBACK_OP_FROM_RAW_TEXT",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": (
                        "Executable op minted from raw johtolause by a heuristic "
                        "fallback recognizer; no typed parser owned the clause."
                    ),
                    "fallback_source": source,
                    "rule_id": rule_id,
                    "op_type": op.op_type,
                    "description": op.description(),
                    "target_section": _frontend_target_view(op.target_selector).target_section or "",
                    "target_unit_kind": _frontend_target_view(op.target_selector).target_unit_kind,
                    "target_paragraph": _frontend_target_view(op.target_selector).target_paragraph,
                    "target_item": _frontend_target_view(op.target_selector).target_item or "",
                    "target_special": _frontend_target_view(op.target_selector).target_special or "",
                    "johto_preview": johto_preview,
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    return findings


def _bind_fallback_canonical_operation(
    op: AmendmentOp,
    *,
    source: OperationSource,
    rule_id: str,
) -> AmendmentOp:
    """Compose one fully scoped fallback claim into the canonical operation waist.

    The fallback recognizer owns action and relative target, while enrichment
    owns source metadata and may resolve an explicit/inferred container scope.
    Only after that scope is complete can the two typed owners be composed.
    An unscoped fallback remains an ``AmendmentOp`` recovery claim with no
    canonical ``LegalOperation`` and therefore cannot acquire timeline-export
    authority accidentally.
    """

    if op.lo is not None:
        return op
    target = op.target_selector.to_legal_address_if_complete()
    action = {
        OpType.INSERT: StructuralAction.INSERT,
        OpType.REPLACE: StructuralAction.REPLACE,
        OpType.REPEAL: StructuralAction.REPEAL,
    }.get(op.op_type)
    if target is None or action is None or not op.op_id:
        return op
    return dc_replace(
        op,
        lo=LegalOperation(
            op_id=op.op_id,
            sequence=0,
            action=action,
            target=target,
            source=source,
            group_id=f"finland-johto:{source.statute_id or 'unknown'}",
            witness_rule_id=rule_id,
            parse_witness=ParseWitness(rule_id=rule_id),
        ),
    )


def _act_wide_body_section_replace_findings(
    ops: "list[AmendmentOp]",
    *,
    amendment_id: str,
    johto: str,
) -> "list[Finding]":
    findings: list[Finding] = []
    if not ops:
        return findings
    for op in ops:
        findings.append(
            Finding(
                kind="PARSE.BODY_SECTION_REPLACE_FROM_ACT_WIDE_FORMULA",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": (
                        "Act-wide muutetaan formula supplied no provision target; "
                        "a labelled body section already present in live state was "
                        "used as the source-owned replacement target."
                    ),
                    "rule_id": FI_ACT_WIDE_BODY_SECTION_REPLACE_RULE_ID,
                    "description": op.description(),
                    "target_section": _frontend_target_view(op.target_selector).target_section or "",
                    "target_paragraph": _frontend_target_view(op.target_selector).target_paragraph,
                    "johto_preview": _WHITESPACE_RE.sub(" ", johto or "").strip()[:240],
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    return findings


def _normalize_same_destination_move_replace_riders(
    ops: list[AmendmentOp],
    *,
    amendment_id: str,
) -> tuple[list[AmendmentOp], list[Finding]]:
    """Bind a redundant typed move rider to its already-resolved destination.

    Some Finnish clauses say that a section is changed ``and at the same time
    moved`` to a chapter which the parser has already bound onto the section's
    explicit target scope.  The canonical operation deliberately retains the
    move destination as source evidence, but the destination is not a second
    mutation when it is exactly the target's parent.  Admit only the complete
    typed proof (whole-section REPLACE, container move, explicit scope,
    parse-witnessed source, exact parent/destination equality).  The proof is
    carried as a provenance tag for the later timeline binding; no raw clause
    text is consulted here and a mismatched rider remains untagged/rejected.
    """

    normalized: list[AmendmentOp] = []
    findings: list[Finding] = []
    for op in ops:
        lo = op.lo
        scope = projection_scope_confidence(
            scope_confidence=op.scope_confidence,
            scope_provenance_tags=op.scope_provenance_tags,
            resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
        )
        target_path = tuple(lo.target.path) if lo is not None else ()
        destination_path = (
            tuple(lo.move_destination.path)
            if lo is not None and lo.move_destination is not None
            else ()
        )
        candidate = (
            lo is not None
            and op.op_type is OpType.REPLACE
            and _frontend_target_view(op.target_selector).target_unit_kind == "section"
            and not _frontend_target_view(op.target_selector).target_paragraph
            and not _frontend_target_view(op.target_selector).target_item
            and not _frontend_target_view(op.target_selector).target_subitem
            and not _frontend_target_view(op.target_selector).target_special
            and lo.action is StructuralAction.REPLACE
            and lo.destination is None
            and lo.move_destination is not None
            and lo.text_patch is None
            and op.move_clause_target_unit_kind in {"chapter", "part"}
            and lo.parse_witness is not None
            and scope is not None
            and scope.source is ScopeResolutionSource.EXPLICIT_CHUNK
            and target_path
            and destination_path
            and target_path[:-1] == destination_path
            and destination_path[-1][0] == op.move_clause_target_unit_kind
        )
        if not candidate:
            normalized.append(op)
            continue
        tagged_lo = dc_replace(
            lo,
            provenance_tags=tuple(
                dict.fromkeys(
                    (*lo.provenance_tags, _SAME_DESTINATION_MOVE_REPLACE_RIDER_TAG)
                )
            ),
        )
        normalized.append(dc_replace(op, lo=tagged_lo))
        findings.append(
            Finding(
                kind=_SAME_DESTINATION_MOVE_REPLACE_RIDER_RULE_ID,
                role="observation",
                stage="frontend_compile",
                detail={
                    "rule_id": _SAME_DESTINATION_MOVE_REPLACE_RIDER_RULE_ID,
                    "family": "action_family_recovery",
                    "reason": (
                        "typed explicit target parent already represents the "
                        "source-declared move destination"
                    ),
                    "op_id": op.op_id,
                    "target_path": target_path,
                    "destination_path": destination_path,
                    "move_unit_kind": op.move_clause_target_unit_kind,
                    "scope_rule": scope.tag,
                    "scope_source": scope.source.value,
                    "parse_rule": lo.parse_witness.rule_id,
                    "strict_disposition": "allow",
                    "quirks_disposition": QuirksDisposition.RECORD,
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    return normalized, findings


# ---------------------------------------------------------------------------
# normalize_and_compile_ops — the main frontend extraction orchestrator
# ---------------------------------------------------------------------------



def _resolve_frontend_parse_totality_policy(
    *,
    parse_result: ClauseParseResult | None,
    requested_policy: ParseTotalityPolicy | None,
) -> ParseTotalityPolicy:
    if requested_policy is None:
        if parse_result is not None:
            return parse_result.parse_totality_policy
        return PARSE_TOTALITY_SAMPLED
    if not isinstance(requested_policy, ParseTotalityPolicy):
        raise TypeError("parse_totality_policy must be ParseTotalityPolicy")
    if (
        parse_result is not None
        and parse_result.parse_totality_policy != requested_policy
    ):
        raise ValueError(
            "precomputed parse_result totality policy does not match "
            "parse_totality_policy"
        )
    return requested_policy


def _parse_clause_for_frontend_compile(
    text: str,
    *,
    statute_id: str,
    parse_totality_policy: ParseTotalityPolicy,
) -> "ClauseParseResult":
    """Production parse ingress with an explicit cache-visible policy."""

    if not isinstance(parse_totality_policy, ParseTotalityPolicy):
        raise TypeError("parse_totality_policy must be ParseTotalityPolicy")
    return parse_johtolause_clause(
        text,
        statute_id=statute_id,
        totality_policy=parse_totality_policy,
    )


@with_flat_body_scope_inference_cache
def normalize_and_compile_ops(
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
    amendment_id: str,
    source_title: str,
    used_preamble_body_fallback: bool,
    parent_id: str = "",
    strict_profile: StrictProfile | None = None,
    parse_result: ClauseParseResult | None = None,
    regex_recognition_coverage_out: list[RegexRecognitionCoverage] | None = None,
    base_ir: IRNode | None = None,
    amendment_metadata: _AmendmentTreeMetadata | None = None,
    source_model: "AmendmentSourceModel | None" = None,
    parse_totality_policy: ParseTotalityPolicy | None = None,
    precomputed_normalized_legal_operations: _CitedScopeNormalizedOperationProduct
    | None = None,
    precomputed_legal_operation_product: _LegalOperationProduct | None = None,
    legal_operation_product_out: list[_LegalOperationProduct] | None = None,
    check_first_lowered_payloads: Callable[[tuple[LegalOperation, ...]], None] | None = None,
    offer_checked_part_section_scope: bool = False,
    temporary_event_coalescence_out: list[TemporaryEventCoalescenceResult]
    | None = None,
) -> "PhaseResult[list[AmendmentOp]]":
    """Normalize PEG output and compile to AmendmentOps.

    Extracted from the ``if not _vts_ops_enrich_done:`` block in
    ``process_muutoslaki``.  Pure refactoring — behaviour is identical.

    Takes ``johto`` (already normalized by ``_normalize_johtolause_verbs``),
    runs the PEG extractor, applies the LO normalization chain, compiles to
    ``AmendmentOp`` objects, and runs all fallback recovery paths.

    Args:
        johto:              Normalized johtolause text.
        muutos_tree:        Parsed amendment lxml tree (read-only).
        master:             Master statute being replayed (read for chapter structure).
        base_ir:            Original parent statute IR, used only as a read-only prior-address witness.
        amendment_id:                Amendment statute id (for enrichment + logging).
        source_title:       Amendment title (for title-fallback path).
        used_preamble_body_fallback: True when ``johto`` came from sec_1 body text.
        parent_id:          Parent statute id (for peg-skip check).
        strict_profile:     Optional strictness gate; None uses the caller-provided default behavior.
        parse_result:       Optional precomputed Finland ClauseParseResult for this johtolause.
        precomputed_normalized_legal_operations: Optional call-local,
            identity-bound scope-normalization product produced by cited-scope
            preflight; absent for ordinary callers.
        temporary_event_coalescence_out: Optional typed observer sink for the
            exact retained/coalesced emission account. Findings remain a
            projection of this carrier, not its replacement.

    Returns:
        PhaseResult where:
        - ``output``         — ``List[AmendmentOp]``
        - ``finding_ledger`` — frontend extraction findings; wrapper
                               observations/obligations remain compatibility
                               projections over this ledger
    """
    from lawvm.core.phase_result import Finding, PhaseResult

    if precomputed_normalized_legal_operations is not None:
        if (
            precomputed_normalized_legal_operations.master_identity != id(master.ir)
            or precomputed_normalized_legal_operations.source_tree_identity
            != id(muutos_tree)
        ):
            raise ValueError(
                "precomputed normalized legal operations are bound to a different "
                "master or source tree"
            )
        if (
            precomputed_normalized_legal_operations.source_model_identity is not None
            and (
                source_model is None
                or precomputed_normalized_legal_operations.source_model_identity
                != id(source_model)
            )
        ):
            raise ValueError(
                "precomputed normalized legal operations are bound to a different "
                "source model"
            )

    resolved_parse_totality_policy = _resolve_frontend_parse_totality_policy(
        parse_result=parse_result,
        requested_policy=parse_totality_policy,
    )
    if amendment_metadata is not None:
        tree_metadata = amendment_metadata
    elif source_model is not None:
        # The source model owns the detached metadata surface and its
        # amendment-id-specific expiry overrides.  Rebuilding the same
        # metadata from the XML root here defeats that cache on every cited
        # recursive normalization while risking a second source projection.
        tree_metadata = source_model.amendment_tree_metadata(amendment_id)
    else:
        tree_metadata = _amendment_tree_metadata(
            amendment_id=amendment_id,
            muutos_tree=muutos_tree,
        )
    # A paired expression has two source planes: the FI operation/metadata
    # witness above and the exact payload-language body carried by
    # ``source_model``.  Body-only recovery may inspect the latter for
    # source-owned structure, but it must never receive a synthetic hybrid
    # document.  All legal effects and operation metadata remain anchored to
    # ``muutos_tree``/``johto``.
    payload_body_tree = (
        source_model.payload_tree
        if source_model is not None and source_model.payload_tree is not None
        else muutos_tree
    )
    frontend_findings_out: list[Finding] = []

    def extend_target_version_findings(
        candidate_findings: Sequence[Finding],
    ) -> None:
        for finding in candidate_findings:
            if finding.kind == "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED":
                for index, existing in enumerate(frontend_findings_out):
                    if (
                        existing.kind == finding.kind
                        and existing.source_statute == finding.source_statute
                        and existing.detail.get("rule_id")
                        == finding.detail.get("rule_id")
                        and existing.detail.get("candidate_bindings")
                        == finding.detail.get("candidate_bindings")
                        and existing.detail.get("selected_statute_id")
                        == finding.detail.get("selected_statute_id")
                    ):
                        frontend_findings_out[index] = finding
                        break
                else:
                    frontend_findings_out.append(finding)
                continue
            frontend_findings_out.append(finding)

    def _strict_rejected_op_findings(candidate_ops: list[AmendmentOp], *, source: str) -> list[Finding]:
        findings: list[Finding] = []
        for op in candidate_ops:
            failed = FailedOp.from_scope(
                amendment_id=amendment_id,
                description=op.description(),
                action_type=op.op_type,
                reason=f"{source} rejected by strict profile (allows_target_guessing=False)",
                target_section=_frontend_target_view(op.target_selector).target_section or "",
                target_unit_kind=_frontend_target_view(op.target_selector).target_unit_kind,
                target_chapter=_frontend_target_view(op.target_selector).target_chapter,
                target_subsection=_op_target_subsection_label(op),
                target_item=_frontend_target_view(op.target_selector).target_item,
            )
            detail = {
                **failed.as_detail(),
                "message": failed.reason,
            }
            findings.append(
                Finding(
                    kind="ELAB.REJECTED_OPERATION",
                    role="observation",
                    stage="frontend_compile",
                    detail=detail,
                    source_statute=amendment_id,
                    blocking=False,
                )
            )
            findings.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail=detail,
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
            # Registered PARSE barrier for the same strict target-guessing
            # refuse: keeps the ELAB pair for existing consumers and makes the
            # registry-declared PARSE.STRICT_REJECTED_TARGET_GUESSING reachable
            # from the live frontend_compile path (guard-liveness Gate 1e).
            findings.append(
                Finding(
                    kind="PARSE.STRICT_REJECTED_TARGET_GUESSING",
                    role="obligation",
                    stage="frontend_compile",
                    detail=detail,
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
        return findings

    def _legal_operation_conversion_skip_findings(lo: LegalOperation) -> list[Finding]:
        skip = classify_legal_operation_conversion_skip(lo)
        if skip is None:
            return []
        detail = {
            **skip.as_detail(),
            "source": "AmendmentOp.from_lo",
        }
        findings = [
            Finding(
                kind=skip.finding_kind,
                role="observation",
                stage="frontend_compile",
                detail=detail,
                source_statute=amendment_id,
                blocking=False,
            )
        ]
        if not skip.blocking:
            return findings
        findings.append(Finding(
            kind="ELAB.STRICT_REJECTED_OPERATION",
            role="obligation",
            stage="frontend_compile",
            detail=detail,
            source_statute=amendment_id,
            blocking=True,
        ))
        return findings

    # Normalize typography before any structural parsing: em-dash → en-dash,
    # horizontal space variants (NBSP, thin space, etc.) → plain space.
    johto = _normalize_fi_parse_text(johto)
    parse_result_local = parse_result
    # The post-parse supplement family all consumes the same typed parser
    # evidence tape.  Production callers already parsed this exact normalized
    # clause immediately before entering this phase, so reuse that owned tape;
    # an input-text identity check prevents a hand-built or stale parse result
    # from crossing the parser waist.  Standalone callers still build one tape
    # locally, and the supplements retain their own fallback for non-production
    # call sites.
    parser_evidence: ClauseParserEvidenceTape | None = None
    if (
        parse_result_local is not None
        and parse_result_local.parser_evidence is not None
        and parse_result_local.parser_input_text == johto
    ):
        parser_evidence = parse_result_local.parser_evidence
    else:
        parser_evidence = prepare_clause_parser_evidence(johto)
    _allows_additive_subsection_fallback = "sellaisena kuin se on" in johto.lower()

    if precomputed_legal_operation_product is not None and parse_result_local is None:
        raise ValueError(
            "precomputed legal operations require the owning ClauseParseResult"
        )
    prechecked_legal_ops: list[LegalOperation] | None = None
    parser_has_structural_targets = False
    # Rank-17: collect typed receipts for clause nodes the ingress seam cannot
    # lower (MetaClause/ItemShiftClause/NamedRowClause) so they stop being a
    # silent drop. Filled by whichever extraction call actually runs.
    _ingress_lowering_diagnostics: list[ClauseAstLoweringDiagnostic] = []
    if precomputed_legal_operation_product is not None:
        prechecked_legal_ops = list(
            precomputed_legal_operation_product.operations
        )
        _ingress_lowering_diagnostics.extend(
            precomputed_legal_operation_product.lowering_diagnostics
        )
    if used_preamble_body_fallback:
        if parse_result_local is None:
            parse_result_local = _parse_clause_for_frontend_compile(
                johto,
                statute_id=parent_id or amendment_id,
                parse_totality_policy=resolved_parse_totality_policy,
            )
        if prechecked_legal_ops is None:
            prechecked_legal_ops = extract_johtolause_legal_ops_from_parse_result(
                parse_result_local, diagnostics_out=_ingress_lowering_diagnostics
            )
        parser_has_structural_targets = _parser_produced_structural_targets(prechecked_legal_ops)

    peg_skip_for_sec1_repeal_list = used_preamble_body_fallback and _sec1_fallback_peg_skip_required(
        johto,
        parent_id,
        parser_has_structural_targets=parser_has_structural_targets,
    )
    legal_ops: list[LegalOperation] = []
    if not peg_skip_for_sec1_repeal_list:
        if parse_result_local is None:
            parse_result_local = _parse_clause_for_frontend_compile(
                johto,
                statute_id=parent_id or amendment_id,
                parse_totality_policy=resolved_parse_totality_policy,
            )
        if prechecked_legal_ops is not None:
            legal_ops = prechecked_legal_ops
        else:
            legal_ops = extract_johtolause_legal_ops_from_parse_result(
                parse_result_local, diagnostics_out=_ingress_lowering_diagnostics
            )
    if legal_operation_product_out is not None or check_first_lowered_payloads is not None:
        if legal_operation_product_out is not None and (
            type(legal_operation_product_out) is not list or legal_operation_product_out
        ):
            raise ValueError("original legal operation product sink must be an empty exact list")
        if parse_result_local is None:
            raise ValueError("original legal operation capture requires ClauseParseResult")
        if precomputed_legal_operation_product is None:
            original_product = _capture_legal_operation_product(
                parse_result=parse_result_local,
                operations=(tuple(prechecked_legal_ops) if prechecked_legal_ops is not None else tuple(legal_ops)),
                lowering_diagnostics=tuple(_ingress_lowering_diagnostics),
            )
        else:
            original_product = precomputed_legal_operation_product
            recaptured_product = _capture_legal_operation_product(
                parse_result=parse_result_local,
                operations=original_product.operations,
                lowering_diagnostics=original_product.lowering_diagnostics,
            )
            if (
                original_product.parser_input_hash != recaptured_product.parser_input_hash
                or original_product.denominator_source_hash != recaptured_product.denominator_source_hash
                or original_product.denominator_account_root != recaptured_product.denominator_account_root
                or original_product.operation_value_roots != recaptured_product.operation_value_roots
            ):
                raise ValueError("precomputed original legal operation snapshot is absent or changed")
        if check_first_lowered_payloads is not None:
            check_first_lowered_payloads(original_product.operations)
        if legal_operation_product_out is not None:
            legal_operation_product_out.append(original_product)
    for _ld in _ingress_lowering_diagnostics:
        frontend_findings_out.append(
            Finding(
                kind=_ld.kind,
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": _ld.reason,
                    "node_kind": _ld.node_kind,
                    "rule_id": _ld.rule_id,
                    "sequence": _ld.sequence,
                    "scope": str(_ld.scope) if _ld.scope is not None else "",
                    "detail": _ld.detail or "",
                    "source_statute": amendment_id,
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    if parse_result_local is not None:
        # Conservation across the frontend boundary: parse-layer findings are
        # part of this phase's output. In particular a blocking parse-layer
        # violation must not vanish while a fallback-recovered op replays in
        # its place.
        frontend_findings_out.extend(parse_result_local.findings)

    # Validate parser-owned target-version bindings once at this phase waist.
    # The selector pass runs again after late supplements and fallback
    # recovery; both passes consume this immutable product so their findings
    # and strict-mode behaviour remain identical without rescanning bindings.
    target_version_binding_product = _build_target_version_binding_product(
        parse_result=parse_result_local,
        amendment_id=amendment_id,
        source_language_witness=tree_metadata.source_language_witness,
    )

    # Dotted ``kohta`` descriptors are intentionally not lowered by the
    # generic ClauseAST bridge: their meaning belongs to the cited statute's
    # structural source, not to surface punctuation alone.  Promote only the
    # exact source-IR match and keep every other verdict as a typed residual.
    dotted_batch = resolve_dotted_subprovision_operations(
        parse_result_local.resolved if parse_result_local is not None else None,
        source_ir=master.ir,
        sequence_start=len(legal_ops),
        operation_prefix=f"fi_dotted_subprovision_{amendment_id.replace('/', '_')}",
    )
    if dotted_batch.resolutions:
        for resolution in dotted_batch.resolutions:
            proved = resolution.proved
            frontend_findings_out.append(
                Finding(
                    kind=(
                        DOTTED_SOURCE_PROOF_FINDING_KIND
                        if proved
                        else DOTTED_SOURCE_PROOF_BLOCKED_FINDING_KIND
                    ),
                    role="observation" if proved else "obligation",
                    stage="frontend_compile",
                    detail=resolution.as_detail(source_excerpt=johto),
                    source_statute=amendment_id,
                    blocking=not proved,
                )
            )
    if dotted_batch.operations:
        existing_operation_keys = {
            (operation.action, operation.target.path)
            for operation in legal_ops
        }
        for operation in dotted_batch.operations:
            operation_key = (operation.action, operation.target.path)
            if operation_key in existing_operation_keys:
                continue
            legal_ops.append(operation)
            existing_operation_keys.add(operation_key)
    if peg_skip_for_sec1_repeal_list:
        frontend_findings_out.append(
            Finding(
                kind="PARSE.GRAMMAR_SKIP_PREAMBLE_REPEAL_LIST",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": "PEG extraction skipped for sec1 repeal-list fallback pattern",
                    "source_statute": amendment_id,
                    "parent_statute": parent_id,
                    "used_preamble_body_fallback": True,
                    "johto_excerpt": johto[:200],
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )

    # Detect väliaikainen (temporary) amendments.
    # _temporary_targets: typed section/chapter labels that are temporary, or
    #   None when the whole amendment is temporary (or when no temporariness).
    # _is_temporary_whole: True when the entire amendment is temporary
    #   (väliaikaisesti modifies the verb or the source title carries the flag).
    _temporary_targets: _TemporaryTargetScopes | None = None
    _is_temporary_whole: bool = False

    if "väliaikais" in johto.lower():
        _targets = _extract_temporary_targets_from_johtolause(johto)
        if _targets is None:
            # "väliaikaisesti" modifies every operative verb → whole amendment
            _is_temporary_whole = True
        else:
            # section-scoped: only specific labels
            _temporary_targets = _targets
            frontend_findings_out.extend(
                Finding(
                    kind=TEMPORARY_SCOPE_UNRESOLVED_FINDING_KIND,
                    role="obligation",
                    stage="frontend_compile",
                    detail={
                        "message": (
                            "The johtolause marks something temporary but no temporary target "
                            "was read; no operation was tagged temporary for this mention."
                        ),
                        "amendment_id": amendment_id,
                        "johto_excerpt": excerpt,
                    },
                    source_statute=amendment_id,
                    blocking=True,
                )
                for excerpt in _targets.unresolved
            )
        _replay_print(
            f"  [{amendment_id}] VÄLIAIKAINEN — temporary amendment"
            f" (scope={'whole' if _is_temporary_whole else repr(_temporary_targets)},"
            f" title: {source_title[:60]})"
        )
    elif "väliaikais" in source_title.lower():
        # Title-only signal: whole amendment temporary
        _is_temporary_whole = True
        _replay_print(f"  [{amendment_id}] VÄLIAIKAINEN — temporary amendment (title: {source_title[:80]})")

    if legal_ops:
        # LO normalization operates on LegalOperation (Phase 4.5 step 4)
        if precomputed_normalized_legal_operations is not None:
            legal_ops = list(precomputed_normalized_legal_operations.operations)
        else:
            legal_ops = _strip_unjustified_chapter_scope_from_unique_sections(
                legal_ops,
                johto,
                master,
                source_model=source_model,
            )
            legal_ops = _assign_chapter_scope_from_johtolause(
                legal_ops,
                johto,
                master,
                base_ir=base_ir,
                offer_checked_part_section_scope=offer_checked_part_section_scope,
            )
            legal_ops = _assign_scope_from_renumber_destinations(legal_ops)
        ops: list[AmendmentOp] = []
        for i, lo in enumerate(legal_ops):
            converted_ops = AmendmentOp.from_lo(lo, i)
            if not converted_ops:
                frontend_findings_out.extend(_legal_operation_conversion_skip_findings(lo))
            ops.extend(converted_ops)
        ops, target_version_findings = _attach_target_version_selectors(
            ops,
            parse_result=parse_result_local,
            amendment_id=amendment_id,
            source_language_witness=tree_metadata.source_language_witness,
            binding_product=target_version_binding_product,
        )
        extend_target_version_findings(target_version_findings)
        ops, heading_scope_findings = _restore_heading_facet_for_mixed_scope_section_replaces(
            ops,
            parse_result=parse_result_local,
            amendment_id=amendment_id,
        )
        frontend_findings_out.extend(heading_scope_findings)
        ops = _lift_explicit_scopes_from_cited_version_ops(
            ops,
            master=master,
            amendment_id=amendment_id,
            parent_id=parent_id,
            parse_totality_policy=resolved_parse_totality_policy,
        )
        ops = _supplement_missing_repeals_after_item_shift_clause(
            ops,
            johto,
            scope_id=amendment_id,
            findings_out=frontend_findings_out,
            parser_evidence=parser_evidence,
        )
        sectionless_body_payload = None
        if source_model is not None and len(ops) == 1:
            candidate = ops[0]
            if (
                candidate.op_type in {OpType.REPLACE, OpType.INSERT}
                and _frontend_target_view(candidate.target_selector).target_unit_kind == "section"
                and _frontend_target_view(candidate.target_selector).target_section
                and _frontend_target_view(candidate.target_selector).target_paragraph is None
                and not _frontend_target_view(candidate.target_selector).target_item
                and not _frontend_target_view(candidate.target_selector).target_special
            ):
                # Bind the mixed-row recognizer to the typed source payload
                # carrier.  The FI lane may expose a sectionless wrapper,
                # while FI-leading/SV-body exposes the same table under a
                # normal section node; both are the same structural proof and
                # neither should require a language-specific replay lookup.
                sectionless_body_payload = source_model.lookup_payload_ir(
                    _frontend_target_view(candidate.target_selector).target_unit_kind,
                    _frontend_target_view(candidate.target_selector).target_section,
                    _frontend_target_view(candidate.target_selector).target_chapter,
                    _frontend_target_view(candidate.target_selector).target_part,
                )
                if sectionless_body_payload.payload_ir is None:
                    sectionless_body_payload = (
                        source_model.lookup_sectionless_body_payload_ir(
                            _frontend_target_view(candidate.target_selector).target_section
                        )
                    )
        ops = _supplement_named_table_row_mixed_clause_ops(
            ops,
            johto,
            sectionless_body_payload=sectionless_body_payload,
            parser_evidence=parser_evidence,
        )
        ops = _tag_numbered_table_target_clause_ops(ops, johto)
        ops = _supplement_item_and_moment_clause_ops(ops, johto)
        ops = _supplement_mixed_explicit_clause_ops(ops, johto)
        ops = _supplement_jolloin_moment_renumber_ops(ops, johto)
    else:
        ops = []
    # A named table-row clause can be the only structural claim in a formula
    # whose surface parser deliberately leaves the prose descriptor as a
    # typed lowering residual (for example ``Kauhavan käräjäoikeutta koskeva
    # kohta``).  Let the canonical named-row parser recover that claim even
    # when the ordinary ClauseAST stream is empty; the recovered op still
    # carries its named-row witness and must pass the normal payload/target
    # elaboration seams below.  This is not a broad raw-text fallback: the
    # recognizer owns exactly the named-table-row construction family.
    ops = _tag_named_table_row_single_clause_ops(
        ops,
        johto,
        amendment_id=amendment_id,
        findings_out=frontend_findings_out,
        parser_evidence=parser_evidence,
    )
    ops, osalta_findings = _supplement_sparse_osalta_row_omission_repeals(
        ops,
        johto,
        amendment_id=amendment_id,
    )
    frontend_findings_out.extend(osalta_findings)
    if ops:
        logger.debug("  %s legal_ops → ops: %s", amendment_id, [op.description() for op in ops])
    if ops:
        frontend_findings_out.extend(
            _duplicate_frontend_target_observations(
                ops,
                amendment_id,
                stage="frontend_extraction",
            )
        )
        frontend_findings_out.extend(
            _semantic_collapse_move_or_renumber_observations(
                ops,
                johto,
                amendment_id,
                parse_result=parse_result_local,
            )
        )
        unrecovered_move_relabel_obs = _destinationless_move_or_relabel_observations(ops, johto, amendment_id)
        if unrecovered_move_relabel_obs:
            frontend_findings_out.extend(unrecovered_move_relabel_obs)
            for obs in unrecovered_move_relabel_obs:
                frontend_findings_out.append(
                Finding(
                    kind=obs.kind,
                    role="observation",
                    stage="frontend_compile",
                    detail={
                        **dict(obs.detail),
                        "message": "Move/relabel clause left a destination-less renumber after frontend repairs.",
                        "source_statute": amendment_id,
                    },
                    blocking=False,
                )
            )
        frontend_findings_out.extend(
            _scope_anchor_dependence_observations(
                ops,
                amendment_id,
            )
        )

    # Metadata enrichment (source statute/date/title) on all AmendmentOps
    ops = _enrich_ops_from_amendment_tree(
        ops,
        amendment_id,
        muutos_tree,
        master,
        johto=johto,
        base_ir=base_ir,
        parent_id=parent_id or "",
        metadata=tree_metadata,
        source_model=source_model,
        target_version_binding_product=target_version_binding_product,
        parse_totality_policy=resolved_parse_totality_policy,
        parser_evidence=parser_evidence,
    )
    ops, same_destination_move_findings = _normalize_same_destination_move_replace_riders(
        ops,
        amendment_id=amendment_id,
    )
    frontend_findings_out.extend(same_destination_move_findings)
    ops = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        ops,
        source_model=source_model,
        master=master,
    )
    ops, historical_kohta_findings = _normalize_historical_top_level_kohta_subsection_ops(
        ops,
        johto=johto,
        muutos_tree=payload_body_tree,
        master=master,
        amendment_id=amendment_id,
    )
    frontend_findings_out.extend(historical_kohta_findings)
    if _target_version_binding_pass_is_stable(
        ops,
        target_version_binding_product,
    ):
        final_target_version_findings: list[Finding] = []
    else:
        ops, final_target_version_findings = _attach_target_version_selectors(
            ops,
            parse_result=parse_result_local,
            amendment_id=amendment_id,
            source_language_witness=tree_metadata.source_language_witness,
            binding_product=target_version_binding_product,
        )
    extend_target_version_findings(final_target_version_findings)
    ops = _retime_ops_from_cited_version_effective_dates(
        ops,
        findings_out=frontend_findings_out,
    )
    ops = _dedupe_fallback_ops_ir(ops)
    item_shift_tagging = _tag_explicit_item_shift_after_repeal_hints(
        ops,
        johto,
        amendment_id=amendment_id,
        findings_out=frontend_findings_out,
        parser_evidence=parser_evidence,
    )
    ops = list(item_shift_tagging.ops)
    for residual in item_shift_tagging.residuals:
        clause = residual.clause
        clause_description = (
            (
                "item shift "
                f"{clause.target_section or ''} § {clause.target_paragraph or ''} mom "
                f"{','.join(clause.source_items)}→{','.join(clause.target_items)}"
            )
            if clause is not None
            else "declined item-shift source clause"
        )
        failed = FailedOp.from_scope(
            amendment_id=amendment_id,
            description=clause_description,
            action_type=None,
            reason=(
                "canonical item-shift clause did not authorize exactly one REPEAL op; "
                "resolve the parser decline or ambiguous/unbound lowering candidates"
            ),
            target_section=clause.target_section or "" if clause is not None else "",
            target_unit_kind="section",
            target_subsection=(
                str(clause.target_paragraph)
                if clause is not None and clause.target_paragraph is not None
                else None
            ),
            target_item=(
                clause.target_items[0]
                if clause is not None and clause.target_items
                else None
            ),
        )
        detail = {
            **failed.as_detail(),
            "message": failed.reason,
            "rule_id": residual.rule_id,
            "reason_code": residual.reason_code,
            "source_clause": residual.source_clause,
            "source_span": list(residual.source_span),
            "source_items": list(clause.source_items) if clause is not None else [],
            "target_items": list(clause.target_items) if clause is not None else [],
            "candidate_repeals": [
                {
                    "op_id": candidate.op_id,
                    "target_unit_kind": candidate.target_unit_kind,
                    "target_part": candidate.target_part,
                    "target_chapter": candidate.target_chapter,
                    "target_section": candidate.target_section,
                    "target_paragraph": candidate.target_paragraph,
                    "target_item": candidate.target_item,
                    "target_subitem": candidate.target_subitem,
                    "target_special": candidate.target_special,
                }
                for candidate in residual.candidates
            ],
        }
        frontend_findings_out.append(
            Finding(
                kind="ELAB.REJECTED_OPERATION",
                role="observation",
                stage="frontend_compile",
                detail=detail,
                source_statute=amendment_id,
                blocking=False,
            )
        )
        if strict_profile is not None:
            frontend_findings_out.append(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="frontend_compile",
                    detail=detail,
                    source_statute=amendment_id,
                    blocking=True,
                )
            )
    ops, rejected_overbroad_section_repeals = _reject_overbroad_section_repeals_for_deep_targets(
        ops,
        johto=johto,
        amendment_id=amendment_id,
    )
    frontend_findings_out.extend(rejected_overbroad_section_repeals)

    # Tag temporary ops (väliaikaisesti).  This is a coarse signal; the live
    # TemporalEvent carrier still prefers commencement/expiry sentences when
    # they are available separately from the amendment body.
    temporary_event_emissions: list[TemporaryEventEmission] = []
    if ops:
        ops = _stamp_explicit_payload_fixed_term_expiry(
            ops,
            muutos_tree=muutos_tree,
            source_model=source_model,
        )
    if ops:
        ops, source_expiry_events = _tag_expiring_source_ops(
            ops,
            amendment_id=amendment_id,
            target_statute=parent_id or "",
        )
        temporary_event_emissions.extend(source_expiry_events)
    if ops:
        if _is_temporary_whole:
            ops, temp_events = _tag_temporary_ops(
                ops,
                amendment_id=amendment_id,
                target_statute=parent_id or "",
                muutos_tree=muutos_tree,
                source_model=source_model,
            )
            temporary_event_emissions.extend(temp_events)
        elif _temporary_targets is not None:
            # Scoped: only tag ops whose typed target level/label is in the
            # corresponding set.  A chapter label is never compared with a
            # section field by accident.
            tagged_ops: list[AmendmentOp] = []
            for op in ops:
                target_label = _norm_num_token(_frontend_target_view(op.target_selector).target_section or "")
                if _frontend_target_view(op.target_selector).target_unit_kind == "chapter":
                    in_scope = target_label in {
                        _norm_num_token(label)
                        for label in _temporary_targets.chapters
                    }
                else:
                    in_scope = target_label in {
                        _norm_num_token(label)
                        for label in _temporary_targets.sections
                    }
                if in_scope:
                    temp_tagged, temp_events = _tag_temporary_ops(
                        [op],
                        amendment_id=amendment_id,
                        target_statute=parent_id or "",
                        muutos_tree=muutos_tree,
                        source_model=source_model,
                    )
                    tagged_ops.extend(temp_tagged)
                    temporary_event_emissions.extend(temp_events)
                else:
                    tagged_ops.append(op)
            ops = tagged_ops
    if ops:
        ops = _apply_inferred_payload_expiry_to_temporary_ops(
            ops,
            muutos_tree=muutos_tree,
            source_model=source_model,
        )
    # After tagging, detect ops that are temporary but have no parseable
    # expiry date.  These should produce an explicit degradation observation;
    # the temporal sidecar already carries the real temporary signal.
    if ops:
        from lawvm.finland.ops import temporary_signal_for_op

        patched_ops: list[AmendmentOp] = []
        for op in ops:
            if (
                temporary_signal_for_op(op)
                and op.lo is not None
                and op.lo.source is not None
                and not op.lo.source.expires
            ):
                frontend_findings_out.append(
                    Finding(
                        kind="TIME.UNRESOLVED_TEMPORARY_EXPIRY",
                        role="observation",
                        stage="frontend_compile",
                        detail={
                            "amendment_id": amendment_id,
                            "target_section": _frontend_target_view(op.target_selector).target_section or "",
                            "target_chapter": _frontend_target_view(op.target_selector).target_chapter or "",
                        },
                        source_statute=amendment_id,
                        blocking=False,
                    )
                )
            patched_ops.append(op)
        ops = patched_ops

    # Fallback paths (still AmendmentOp-based, skips LO normalization chain)
    # Heuristic #29: parse_ops_fallback_heuristic — gated by allows_target_guessing.
    # Retained rank-3 fallback (load-bearing residual, proven by
    # normalize_fallback_heuristic_census); only fires when the typed parse
    # yields no ops.
    _allows_fallback = strict_profile is None or strict_profile.allows_target_guessing
    fallback_result = parse_ops_fallback_heuristic_with_coverage(
        johto,
        source_artifact_id=amendment_id,
    )
    fallback_ops = fallback_result.ops
    if regex_recognition_coverage_out is not None:
        regex_recognition_coverage_out.extend(fallback_result.regex_recognition_coverage)
    if fallback_ops and _allows_fallback:
        logger.debug("  %s fallback_ops: %s", amendment_id, [op.description() for op in fallback_ops])
        for op in fallback_ops:
            op._from_fallback = True
            op.extraction_provenance_tags = tuple(
                dict.fromkeys(
                    (
                        *op.extraction_provenance_tags,
                        "extraction_fallback_heuristic",
                    )
                )
            )
            if not op.witness_rule_id:
                op.witness_rule_id = FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID
            op.restamp_provenance()
        enriched_fallback_ops = _enrich_ops_from_amendment_tree(
            fallback_ops,
            amendment_id,
            muutos_tree,
            master,
            johto=johto,
            base_ir=base_ir,
            parent_id=parent_id or "",
            metadata=tree_metadata,
            source_model=source_model,
            parse_totality_policy=resolved_parse_totality_policy,
            parser_evidence=parser_evidence,
        )
        fallback_plain_insert_count = sum(
            1
            for op in enriched_fallback_ops
            if op.op_type == OpType.INSERT
            and _frontend_target_view(op.target_selector).target_special is None
        )
        for op in enriched_fallback_ops:
            # Enrichment may retarget the canonical operation after resolving
            # source-owned container scope. Keep the durable recovery stamp in
            # lockstep with that composed operation.
            op.restamp_provenance()
        enriched_fallback_ops, rejected_overbroad_fallback_repeals = _reject_overbroad_section_repeals_for_deep_targets(
            enriched_fallback_ops,
            johto=johto,
            amendment_id=amendment_id,
        )
        frontend_findings_out.extend(rejected_overbroad_fallback_repeals)
        if not ops:
            frontend_findings_out.extend(
                _accepted_fallback_op_findings(
                    enriched_fallback_ops,
                    amendment_id=amendment_id,
                    source="parse_ops_fallback_heuristic",
                    rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
                    johto=johto,
                )
            )
            ops = enriched_fallback_ops
        elif _allows_additive_subsection_fallback and fallback_plain_insert_count > 0:
            additive_admission = _admit_additive_fallback_candidates(
                ops,
                enriched_fallback_ops,
                amendment_id=amendment_id,
                johto=johto,
                muutos_tree=payload_body_tree,
            )
            frontend_findings_out.extend(additive_admission.findings)
            for op in additive_admission.partition.accepted_items:
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        [op],
                        amendment_id=amendment_id,
                        source="parse_ops_fallback_heuristic_additive_insert",
                        rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
                        johto=johto,
                    )
                )
                ops.append(op)
    elif fallback_ops:
        frontend_findings_out.extend(
            _strict_rejected_op_findings(
                fallback_ops,
                source="parse_ops_fallback_heuristic",
            )
        )
    if not ops:
        body_replace_ops = _extract_root_replace_ops_from_body_fallback(
            johto, payload_body_tree
        )
        if body_replace_ops:
            if _allows_fallback:
                logger.debug(
                    "  %s body_replace_ops: %s",
                    amendment_id,
                    [op.description() for op in body_replace_ops],
                )
                ops = _enrich_ops_from_amendment_tree(
                    body_replace_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    # M2: stamp the recognizer directly (replaces the deleted
                    # ``body_root_replace_fallback`` boolean). The trailing
                    # ``restamp_provenance`` folds in the markers set just below.
                    op._stamped_recognizers = op._stamped_recognizers | {
                        RecognizerId.BODY_ROOT_REPLACE
                    }
                    op._from_fallback = True
                    if not op.witness_rule_id:
                        op.witness_rule_id = FI_BODY_ROOT_REPLACE_FALLBACK_RULE_ID
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, "extraction_body_root_replace"))
                    )
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        ops,
                        amendment_id=amendment_id,
                        source="_extract_root_replace_ops_from_body_fallback",
                        rule_id=FI_BODY_ROOT_REPLACE_FALLBACK_RULE_ID,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        body_replace_ops,
                        source="_extract_root_replace_ops_from_body_fallback",
                    )
                )
    if not ops:
        ef_replace_ops = _extract_enacting_formula_body_replace_ops_fallback(
            johto, payload_body_tree, master
        )
        if ef_replace_ops:
            if _allows_fallback:
                logger.debug(
                    "  %s enacting_formula_body_replace_ops: %s",
                    amendment_id,
                    [op.description() for op in ef_replace_ops],
                )
                for op in ef_replace_ops:
                    # The bounded body recognizer owns the candidate action and
                    # relative section target. Stamp that ownership before
                    # enrichment so the source/scope composition boundary can
                    # construct a canonical operation only after the target is
                    # complete.
                    op._from_fallback = True
                    op.witness_rule_id = (
                        FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID
                    )
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys(
                            (
                                *op.extraction_provenance_tags,
                                "extraction_enacting_formula_body_replace",
                            )
                        )
                    )
                    op.restamp_provenance()
                ops = _enrich_ops_from_amendment_tree(
                    ef_replace_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    # Enrichment may retarget the canonical operation after
                    # resolving source-owned container scope.
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        ops,
                        amendment_id=amendment_id,
                        source="_extract_enacting_formula_body_replace_ops_fallback",
                        rule_id=FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        ef_replace_ops,
                        source="_extract_enacting_formula_body_replace_ops_fallback",
                    )
                )

    if not ops:
        ceremonial_body_ops = _extract_ceremonial_body_only_ops_fallback(
            johto, source_title, payload_body_tree, master
        )
        if ceremonial_body_ops:
            if _allows_fallback:
                logger.debug(
                    "  %s ceremonial_body_only_ops: %s",
                    amendment_id,
                    [op.description() for op in ceremonial_body_ops],
                )
                ops = _enrich_ops_from_amendment_tree(
                    ceremonial_body_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    op._from_fallback = True
                    op.witness_rule_id = FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, "extraction_ceremonial_body_only"))
                    )
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        ops,
                        amendment_id=amendment_id,
                        source="_extract_ceremonial_body_only_ops_fallback",
                        rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        ceremonial_body_ops,
                        source="_extract_ceremonial_body_only_ops_fallback",
                    )
                )

    if not ops:
        act_wide_body_replace_ops = _extract_act_wide_body_section_replace_ops_fallback(
            johto,
            source_title,
            payload_body_tree,
            master,
        )
        if act_wide_body_replace_ops:
            if _allows_fallback:
                logger.debug(
                    "  %s act_wide_body_section_replace_ops: %s",
                    amendment_id,
                    [op.description() for op in act_wide_body_replace_ops],
                )
                ops = _enrich_ops_from_amendment_tree(
                    act_wide_body_replace_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    op._from_fallback = True
                    op.witness_rule_id = FI_ACT_WIDE_BODY_SECTION_REPLACE_RULE_ID
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, "extraction_act_wide_body_section_replace"))
                    )
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _act_wide_body_section_replace_findings(
                        ops,
                        amendment_id=amendment_id,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        act_wide_body_replace_ops,
                        source="_extract_act_wide_body_section_replace_ops_fallback",
                    )
                )

    if not ops:
        # Retained rank-3 title-fallback lane (load-bearing residual, proven by
        # normalize_fallback_heuristic_census); fires only when the body yields
        # no ops.
        title_fallback_ops = parse_ops_title_fallback(source_title)
        if title_fallback_ops:
            if _allows_fallback:
                logger.debug(
                    "  %s title_fallback_ops: %s",
                    amendment_id,
                    [op.description() for op in title_fallback_ops],
                )
                ops = _enrich_ops_from_amendment_tree(
                    title_fallback_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    op._from_fallback = True
                    if not op.witness_rule_id:
                        op.witness_rule_id = FI_TITLE_FALLBACK_RULE_ID
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, "extraction_title_fallback"))
                    )
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        ops,
                        amendment_id=amendment_id,
                        source="parse_ops_title_fallback",
                        rule_id=FI_TITLE_FALLBACK_RULE_ID,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        title_fallback_ops,
                        source="parse_ops_title_fallback",
                    )
                )

    if not ops:
        ef_insert_ops = _extract_enacting_formula_body_insert_ops_fallback(
            johto, payload_body_tree, master
        )
        if ef_insert_ops:
            frontend_findings_out.extend(
                _enacting_formula_body_insert_unowned_section_findings(
                    johto,
                    payload_body_tree,
                    master,
                    accepted_ops=ef_insert_ops,
                    amendment_id=amendment_id,
                )
            )
            if _allows_fallback:
                logger.debug(
                    "  %s enacting_formula_body_insert_ops: %s",
                    amendment_id,
                    [op.description() for op in ef_insert_ops],
                )
                ops = _enrich_ops_from_amendment_tree(
                    ef_insert_ops,
                    amendment_id,
                    muutos_tree,
                    master,
                    johto=johto,
                    base_ir=base_ir,
                    parent_id=parent_id or "",
                    metadata=tree_metadata,
                    source_model=source_model,
                    parse_totality_policy=resolved_parse_totality_policy,
                    parser_evidence=parser_evidence,
                )
                for op in ops:
                    op._from_fallback = True
                    if not op.witness_rule_id:
                        op.witness_rule_id = FI_ENACTING_FORMULA_BODY_INSERT_FALLBACK_RULE_ID
                    op.extraction_provenance_tags = tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, "extraction_enacting_formula_body_insert"))
                    )
                    op.restamp_provenance()
                frontend_findings_out.extend(
                    _accepted_fallback_op_findings(
                        ops,
                        amendment_id=amendment_id,
                        source="_extract_enacting_formula_body_insert_ops_fallback",
                        rule_id=FI_ENACTING_FORMULA_BODY_INSERT_FALLBACK_RULE_ID,
                        johto=johto,
                    )
                )
            else:
                frontend_findings_out.extend(
                    _strict_rejected_op_findings(
                        ef_insert_ops,
                        source="_extract_enacting_formula_body_insert_ops_fallback",
                    )
                )

    # Tag sec1 body-text fallback on all ops from this amendment
    if used_preamble_body_fallback and ops:
        for op in ops:
            op.extraction_provenance_tags = tuple(
                dict.fromkeys((*op.extraction_provenance_tags, "extraction_preamble_body"))
            )
            if op.scope_confidence is None:
                op.scope_confidence = ScopeConfidence(
                    tag="target_scope_from_sec1_operative_body",
                    source=ScopeResolutionSource.EXPLICIT_CHUNK,
                    confidence=ScopeResolutionConfidence.EXPLICIT,
                    resolved_chapter=_frontend_target_view(op.target_selector).target_chapter,
                )
            # M2: stamp the recognizer directly (replaces the deleted
            # ``sec1_body_johto_fallback`` boolean). ``stamp_recognizer`` restamps.
            op.stamp_recognizer(RecognizerId.SEC1_BODY_JOHTO)
    if ops:
        reinstated_scope_ops: list[AmendmentOp] = []
        for op in ops:
            reinstated_scope = _infer_flat_reinstated_section_scope_from_base(
                op=op,
                muutos_tree=muutos_tree,
                master=master,
                base_ir=base_ir,
                johto=johto,
                amendment_id=amendment_id,
                parent_id=parent_id,
                source_model=source_model,
                parse_totality_policy=resolved_parse_totality_policy,
            )
            if reinstated_scope is None:
                reinstated_scope_ops.append(op)
                continue
            reinstated_part, reinstated_chapter = reinstated_scope
            if reinstated_chapter is None or (
                reinstated_part == _frontend_target_view(op.target_selector).target_part and reinstated_chapter == _frontend_target_view(op.target_selector).target_chapter
            ):
                reinstated_scope_ops.append(op)
                continue
            reinstated_scope_ops.append(
                _add_inferred_section_chapter_scope(
                    op,
                    part=reinstated_part,
                    chapter=reinstated_chapter,
                    rule_id="fi_reinstated_section_scope_from_prior_repeal_address",
                )
            )
        ops = reinstated_scope_ops
    if _target_version_binding_pass_is_stable(
        ops,
        target_version_binding_product,
    ):
        final_target_version_findings = []
    else:
        ops, final_target_version_findings = _attach_target_version_selectors(
            ops,
            parse_result=parse_result_local,
            amendment_id=amendment_id,
            source_language_witness=tree_metadata.source_language_witness,
            binding_product=target_version_binding_product,
        )
    extend_target_version_findings(final_target_version_findings)
    ops = _retime_ops_from_cited_version_effective_dates(
        ops,
        findings_out=frontend_findings_out,
    )
    if not ops:
        frontend_findings_out.append(
            Finding(
                kind="PARSE.EXTRACTION_EMPTY",
                role="observation",
                stage="frontend_compile",
                detail={
                    "message": "PEG and fallback extraction produced no legal operations",
                    "source_statute": amendment_id,
                    "parent_statute": parent_id,
                    "used_preamble_body_fallback": used_preamble_body_fallback,
                    "peg_skip_for_sec1_repeal_list": peg_skip_for_sec1_repeal_list,
                },
                source_statute=amendment_id,
                blocking=False,
            )
        )
    if ops:
        frontend_findings_out.extend(
            _duplicate_frontend_target_observations(
                ops,
                amendment_id,
                stage="frontend_ops",
            )
        )

    temporary_event_coalescence = coalesce_temporary_expiry_emissions(
        temporary_event_emissions
    )
    if temporary_event_coalescence_out is not None:
        temporary_event_coalescence_out.append(temporary_event_coalescence)
    frontend_findings_out.extend(
        _temporary_expiry_coalescence_finding(
            account,
            amendment_id=amendment_id,
        )
        for account in temporary_event_coalescence.accounts
    )
    frontend_findings_out.extend(
        _temporary_expiry_representative_residual_finding(
            residual,
            amendment_id=amendment_id,
        )
        for residual in temporary_event_coalescence.representative_residuals
    )

    return PhaseResult(
        output=ops,
        findings=tuple(frontend_findings_out),
        temporal_events=temporary_event_coalescence.events,
    )


# ---------------------------------------------------------------------------
# normalize_and_compile_ops_staged — WAIST #6 canonical-op StageResult adapter
# ---------------------------------------------------------------------------


def phase_result_to_canonical_op_stage(
    phase_result: "PhaseResult[list[AmendmentOp]]",
) -> "StageResult[list[AmendmentOp]]":
    """Adapt the canonical-op ``PhaseResult`` onto the typed ``StageResult`` account.

    WAIST #6 (canonical-operation / normalize / effect-lowering). The existing
    ``normalize_and_compile_ops`` producer already returns the rich typed
    ``PhaseResult`` carrier; this is an ADAPTER, not a from-scratch carrier — it
    PROJECTS that carrier onto the canonical ``StageResult[list[AmendmentOp]]``:

      * ``value``     — ``phase_result.output`` (the emitted ops, unchanged).
      * ``findings``  — the OBSERVATION-role findings (informational; they do not
        block). The blocking OBLIGATION/VIOLATION findings become typed
        ``Residual`` records instead, so blocking lives in exactly one typed
        account (the §LEDGER's "incompleteness can block a clean claim" home).
      * ``residuals`` — one ``Residual(kind="unowned_violation", blocking=True)``
        per blocking obligation/violation finding (a strict-rejected candidate op
        / source pathology that must block). The reason/scope are sourced verbatim
        from the finding so the residual is self-evidencing.
      * ``coverage``  — ESCALATE-3D RESOLVED: ``total = #emitted ops + #rejected
        candidate ops`` where the rejected lane is the producer's own typed
        rejection findings (each blocking obligation = one rejected candidate op),
        i.e. reuse the existing typed partition rather than a synthetic source
        recount. ``owned`` = emitted ops; ``violation`` = rejected (blocking)
        candidates. ``is_partition()`` holds.
      * ``evidence``  — typed source-expression-language witnesses for any
        language-admitted selector; otherwise empty. Operation source anchors
        remain owned downstream by apply receipts.
      * ``authority`` — ``NEUTRAL_AUTHORITY`` (Pro §8): a canonical op is NOT yet
        execution-authorized; authorization attaches at the apply waist (#7).
    """
    from lawvm.core.stage_result import (
        NEUTRAL_AUTHORITY,
        CoverageCertificate,
        EvidenceBundle,
        Residual,
        StageResult,
    )

    ops = phase_result.output
    observations: list[Finding] = []
    residuals: list[Residual] = []
    evidence_witnesses = []
    for finding in phase_result.findings():
        if finding.role == "observation":
            observations.append(finding)
            source_witness = language_admission_source_witness(finding)
            if source_witness is not None:
                evidence_witnesses.append(source_witness)
            continue
        # obligation / violation — the blocking decline channel. Project each
        # onto a typed blocking residual; the reason/scope are self-evidencing.
        detail = finding.detail
        message = str(detail.get("message", "") or "")
        target = str(
            detail.get("target_section", "")
            or detail.get("reason", "")
            or ""
        )
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason=(
                    message
                    or f"{finding.kind}: strict-rejected canonical operation"
                ),
                scope=finding.kind,
                source_unit_id=finding.source_statute,
                text=target,
                blocking=bool(finding.blocking),
            )
        )

    emitted = len(ops)
    rejected = len(residuals)
    coverage = CoverageCertificate(
        unit="candidate_ops",
        total=emitted + rejected,
        owned=emitted,
        violation=rejected,
        totality_claimed=True,
    )
    return StageResult(
        value=ops,
        evidence=EvidenceBundle(witnesses=tuple(evidence_witnesses)),
        residuals=tuple(residuals),
        findings=tuple(observations),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def normalize_and_compile_ops_staged(
    johto: str,
    muutos_tree: "etree._Element",
    master: "ReplayState",
    amendment_id: str,
    source_title: str,
    used_preamble_body_fallback: bool,
    parent_id: str = "",
    strict_profile: StrictProfile | None = None,
    parse_result: ClauseParseResult | None = None,
    regex_recognition_coverage_out: list[RegexRecognitionCoverage] | None = None,
    base_ir: IRNode | None = None,
    amendment_metadata: "_AmendmentTreeMetadata | None" = None,
    source_model: "AmendmentSourceModel | None" = None,
    parse_totality_policy: ParseTotalityPolicy | None = None,
) -> "StageResult[list[AmendmentOp]]":
    """StageResult-carried form of :func:`normalize_and_compile_ops` (WAIST #6).

    Calls the existing producer and adapts its ``PhaseResult`` onto the typed
    ``StageResult`` account via :func:`phase_result_to_canonical_op_stage`. The
    ops + observation findings are byte-identical; the blocking decline becomes a
    typed ``Residual`` (the single load-bearing blocking channel).
    """
    phase_result = normalize_and_compile_ops(
        johto,
        muutos_tree,
        master,
        amendment_id,
        source_title,
        used_preamble_body_fallback,
        parent_id=parent_id,
        strict_profile=strict_profile,
        parse_result=parse_result,
        regex_recognition_coverage_out=regex_recognition_coverage_out,
        base_ir=base_ir,
        amendment_metadata=amendment_metadata,
        source_model=source_model,
        parse_totality_policy=parse_totality_policy,
    )
    return phase_result_to_canonical_op_stage(phase_result)


if TYPE_CHECKING:
    from lawvm.finland.statute import ReplayState
    from lawvm.core.phase_result import PhaseResult
    from lawvm.core.stage_result import StageResult
