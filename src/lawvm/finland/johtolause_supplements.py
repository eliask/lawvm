"""Johtolause supplement and tagging functions.

Pure ``(ops, johto) -> ops`` transforms that enrich ``List[AmendmentOp]``
with typed carriers and supplementary ops derived from johtolause text.
No master state, no corpus access, no lxml.

These transforms run AFTER the grammar pipeline as a recovery layer: they
re-scan the johtolause for explicit amendment targets the PEG flattens or drops
in long mixed ``muutetaan``/``lisätään`` lists (item/momentti/table replace and
insert ops, bare whole-section targets, sparse office-row omission repeals). The
grammar's insertion family declines these enumeration-continuation shapes by
design (see ``johtolause/grammar/insertions.py`` "Out of scope" list), so this is
the registered typed-residue lane for them: every supplemented op carries a
``witness_rule_id`` and ``extraction_provenance_tags`` so the recovery is
witnessed, never silently invented. The structural regexes here are bounded
anchors over that residue, not a competing primary parser.

Item-shift (``jolloin … muuttuvat kohdiksi``) and named-row table parsing are NOT
re-implemented here: they delegate to the canonical grammar-package recognizers
``johtolause.clause_surface.parse_item_shift_clauses`` /
``parse_item_shift_after_repeal_clauses`` and
``johtolause.clause_patterns.parse_named_table_row_*`` (one canonical parser per
family — no rival regex copy).

Extracted from grafter.py (Phase A, lines 125–334 in the original file).
Clause-waist parsers consolidated here from clause_waist.py.
"""

import hashlib
import re
from dataclasses import dataclass, field, replace as dc_replace
from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from lawvm.core.frontend_phase_surface import (
    FrontendDiagnostic,
    frontend_diagnostic_findings,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.phase_result import Finding
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.tree_ops import normalized_label_key
from lawvm.core.clause_ast import ItemShiftClause, NamedRowClause
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.johtolause.clause_patterns import (
    parse_named_table_row_mixed_clauses,
    parse_named_table_row_single_clauses,
)
from lawvm.finland.johtolause.api import (
    ClauseParserEvidenceTape,
    prepare_clause_parser_evidence,
)
from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.johtolause.clause_surface import (
    parse_item_shift_after_repeal_clauses,
    parse_item_shift_clauses,
)
from lawvm.finland.johtolause.lexer import tokenize, witness_char_span
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.scan import apply_annotations_with_jolloin_pairs
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.helpers import canonical_structural_address
from lawvm.finland.johto_scope_mentions import (
    collect_johto_numbered_table_targets,
    expand_johto_section_label_range,
)
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    POST_REPEAL_ITEM_SHIFT_RULE_ID,
    PostRepealItemShiftEffect,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    _lo_with_path_update,
)
from lawvm.finland.target_selector_facades import fi_section_target, replace_target
from lawvm.core.quirks_disposition import QuirksDisposition

if TYPE_CHECKING:
    from lawvm.finland.source_model import SourcePayloadLookupResult

_SPARSE_OSALTA_ROW_OMISSION_RULE_ID = "fi.sparse_osalta_row_omission_repeal.v1"
_SPARSE_OSALTA_ROW_OMISSION_TAG = "sparse_osalta_row_omission_repeal"
_NUMBERED_TABLE_TARGET_RULE_ID = "fi.numbered_table_target.v1"
_NUMBERED_TABLE_TARGET_TAG = "numbered_table_target"
_ITEM_AND_MOMENT_TARGET_RULE_ID = "fi.item_and_moment_target_supplement.v1"
_ITEM_AND_MOMENT_TARGET_TAG = "item_and_moment_target_supplement"
_MIXED_EXPLICIT_TARGET_RULE_ID = "fi.mixed_explicit_target_supplement.v1"
_MIXED_EXPLICIT_TARGET_TAG = "mixed_explicit_target_supplement"
_JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG = "jolloin_moment_renumber_supplement"
_ITEM_SHIFT_BINDING_RULE_ID = POST_REPEAL_ITEM_SHIFT_RULE_ID
_ITEM_SHIFT_EXTRA_REPEAL_RULE_ID = "fi.item_shift_extra_repeal_supplement.v1"
_ITEM_SHIFT_UNBOUND_REASON_CODE = "item_shift_clause_has_no_matching_repeal"
_ITEM_SHIFT_AMBIGUOUS_REASON_CODE = "item_shift_clause_has_ambiguous_matching_repeals"
_ITEM_SHIFT_INEXACT_REASON_CODE = "item_shift_clause_matching_repeal_has_inexact_granularity"
_ITEM_SHIFT_CONFLICT_REASON_CODE = "item_shift_clause_binding_conflict"
_ITEM_SHIFT_DUPLICATE_REASON_CODE = "item_shift_clause_duplicate_claim_deduplicated"
_EXPLICIT_CHAPTER_SCOPE_TAG = "chapter_scope_from_explicit_chunk"
_NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID = (
    "fi.named_table_row_single_recovery.v1"
)
_NAMED_TABLE_ROW_SINGLE_RECOVERY_TAG = "named_table_row_single_recovery"
_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID = (
    "fi.named_table_row_mixed_recovery.v1"
)
_NAMED_TABLE_ROW_MIXED_RECOVERY_TAG = "named_table_row_mixed_recovery"
_SECTION_LABEL_PATTERN = r"\d{1,4}(?:[a-zäöå]|\s[a-zäöå])?"
_CHAPTER_LABEL_PATTERN = _SECTION_LABEL_PATTERN
_OPTIONAL_CHAPTER_SECTION_PREFIX = rf"(?:(?P<chapter>{_CHAPTER_LABEL_PATTERN})\s{{1,10}}luvun\s{{1,20}})?"
_ITEM_LABEL_PATTERN = r"\d{1,3}(?:[a-zäöå]|\s[a-zäöå])?"
_REPLACE_ITEMS_AND_MOMENT_RE = re.compile(
    _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}n\s+"
    r"(?P<moment>\d{1,3})\s+momentin\s+kohdat\s+"
    r"(?P<items>\d{1,3}(?:\s{0,20}(?:,|ja)\s{0,20}\d{1,3}){0,12})\s+"
    r"sekä\s+(?P<extra_moment>\d{1,3})\s+momentti\b",
    flags=re.I,
)
_INSERT_ITEM_RE = re.compile(
    r"\blisätään\b[\s\S]{0,800}?"
    + _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}n\s+"
    r"(?P<moment>\d{1,3})\s+momenttiin"
    r"(?:\s*,\s*(?:(?!\buusi\b).){0,500}?)?\s+uusi\s+"
    rf"(?:(?:näin\s+kuuluva\s+)?(?P<item_before>{_ITEM_LABEL_PATTERN})\s+kohta|kohta\s+(?P<item_after>{_ITEM_LABEL_PATTERN}))\b",
    flags=re.I,
)
_ITEM_REPLACE_RE = re.compile(
    _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}n\s+"
    r"(?P<moment>\d{1,3})\s+momentin\s+kohta\s+"
    rf"(?P<item>{_ITEM_LABEL_PATTERN})\b",
    flags=re.I,
)
_TABLE_AND_MOMENT_RE = re.compile(
    _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}n\s+"
    rf"taulukko\s+{_SECTION_LABEL_PATTERN}\s+ja\s+"
    r"(?P<moment>\d{1,3})\s+momentti\b",
    flags=re.I,
)
_MOMENT_REPLACE_RE = re.compile(
    _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}n\s+"
    r"(?P<moment>\d{1,3})\s+momentti\b",
    flags=re.I,
)
_INSERT_MOMENT_RE = re.compile(
    _OPTIONAL_CHAPTER_SECTION_PREFIX
    + rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§\s{{0,10}}:\s{{0,10}}ään\s+uusi\s+"
    r"(?P<moment>\d{1,3})\s+momentti\b",
    flags=re.I,
)
_BARE_REPLACE_SECTION_RE = re.compile(
    rf"(?<![/\d]){_OPTIONAL_CHAPTER_SECTION_PREFIX}"
    rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§"
    r"(?!\s{0,10}:)(?!\s{0,10}n\b)(?!\s{0,20}\d{1,3}\s+moment)",
    flags=re.I,
)
_BARE_SECTION_LIST_RE = re.compile(
    r"(?:(?<=^)|(?<=[,;]))\s{0,20}"
    r"(?P<run>(?:\d{1,4}\s{0,3}[a-zäöå]?\s*[–—―-]\s*\d{1,4}\s{0,3}[a-zäöå]?|\d{1,4}\s{0,3}[a-zäöå]?)(?:\s{0,20}(?:,|\bja\b|\bsekä\b)\s{0,20}(?:\d{1,4}\s{0,3}[a-zäöå]?\s*[–—―-]\s*\d{1,4}\s{0,3}[a-zäöå]?|\d{1,4}\s{0,3}[a-zäöå]?)){1,40})"
    r"\s{0,10}§(?!\s{0,10}:)(?!\s{0,10}n\b)(?!\s{0,20}\d{1,3}\s+moment)",
    flags=re.I,
)
_SECTION_LIST_SPLIT_RE = re.compile(
    r"\s*(?:,|\bja\b|\bsekä\b)\s*",
    flags=re.I,
)
_SECTION_RANGE_RE = re.compile(
    r"(?P<start>\d{1,4}\s{0,3}[a-zäöå]?)\s*[–—―-]\s*(?P<end>\d{1,4}\s{0,3}[a-zäöå]?)",
    flags=re.I,
)
_CHAPTER_HEADING_PAIR_PREFIX_RE = re.compile(
    r"\d{1,4}\s*(?:luku|luvun)\s+nimike\s+ja\s*$",
    flags=re.I,
)
_SPARSE_OSALTA_ROW_OMISSION_RE = re.compile(
    r"\bmuut[a-zäöå]{0,12}\b.{0,500}?"
    rf"(?P<section>{_SECTION_LABEL_PATTERN})\s{{0,10}}§(?::[a-zäöå]{{1,6}})?.{{0,300}}?"
    r"\boikeusaputoimiston\s+"
    r"(?P<row>[a-zåäö][a-zåäö-]{1,80})\s+sivutoimiston\s+osalta\s+seuraavasti\b",
    flags=re.I,
)

@dataclass(frozen=True, slots=True)
class _SupplementTargetView:
    """Typed target fields used by the supplement binding lane."""

    target_unit_kind: TargetUnitKind
    target_part: str | None
    target_chapter: str | None
    target_section: str
    target_paragraph: int | None
    target_item: str | None
    target_subitem: str | None
    target_special: str | None


def _supplement_target_view(op: AmendmentOp) -> _SupplementTargetView:
    """Read supplement target fields from the owned typed selector."""

    selector = op.target_selector
    focus = selector.relative_path[0]
    paragraph_label = next(
        (
            segment.label
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    return _SupplementTargetView(
        target_unit_kind=cast(TargetUnitKind, selector.major_kind),
        target_part=next(
            (segment.label for segment in selector.scope.path if segment.kind == "part"),
            None,
        ),
        target_chapter=next(
            (
                segment.label
                for segment in selector.scope.path
                if segment.kind == "chapter"
            ),
            None,
        ),
        target_section=focus.label,
        target_paragraph=(
            int(paragraph_label) if paragraph_label is not None else None
        ),
        target_item=next(
            (segment.label for segment in selector.relative_path if segment.kind == "item"),
            None,
        ),
        target_subitem=next(
            (
                segment.label
                for segment in selector.relative_path
                if segment.kind == "subitem"
            ),
            None,
        ),
        target_special=selector.special_raw,
    )


# ---------------------------------------------------------------------------
# Item-shift clause types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SparseOsaltaRowOmissionClause:
    """Typed recovery for sparse ``osalta`` paragraph-list row omissions.

    Historical administrative decisions sometimes say the section is amended
    "as regards" a named branch office, while the published source payload
    omits that branch row from an omission-bracketed excerpt.  The source verb
    is ``muutetaan`` but the executable row effect is a deletion; that action
    family recovery must be witnessed explicitly.
    """

    section: str
    row_target: str
    raw_text: str


@dataclass(frozen=True, slots=True)
class ItemAndMomentReplaceClause:
    """Typed supplement for ``N momentin kohdat ... sekä M momentti`` clauses."""

    section: str
    chapter: str | None
    moment: int
    item_labels: tuple[str, ...]
    extra_moment: int
    raw_text: str


@dataclass(frozen=True, slots=True)
class ItemInsertClause:
    """Typed supplement for ``N momenttiin uusi kohta M`` clauses."""

    section: str
    chapter: str | None
    moment: int
    item_label: str
    raw_text: str


@dataclass(frozen=True, slots=True)
class ItemReplaceClause:
    """Typed supplement for ``N §:n K momentin kohta M`` clauses."""

    section: str
    chapter: str | None
    moment: int
    item_label: str
    raw_text: str


@dataclass(frozen=True, slots=True)
class BareSectionReplaceClause:
    """Typed supplement for bare whole-section targets inside ``muutetaan``."""

    section: str
    chapter: str | None
    raw_text: str


@dataclass(frozen=True, slots=True)
class MomentTargetClause:
    """Typed supplement for explicit moment targets skipped in mixed lists."""

    section: str
    chapter: str | None
    moment: int
    op_type: str
    raw_text: str
    table_labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FiSupplementedEffectTargetEvidence:
    """One target emitted by the registered FI supplement lane.

    This is source/evidence-plane output only.  It lets an acquisition-side
    source model account for targets that the canonical ClauseAST lowering
    deliberately leaves as typed residue (for example a mixed ``19 §:ään uusi
    3 momentti`` clause) without promoting the supplement into replay
    authority or inventing a Swedish target resolver.
    """

    address: LegalAddress
    proof_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class JolloinMomentRenumberClause:
    """Typed supplement for dropped ``jolloin`` subsection renumber pairs."""

    section: str
    source_moment: int
    destination_moment: int
    inserted_moments: tuple[int, ...]


# ---------------------------------------------------------------------------
# Clause-waist parsers (inlined from former clause_waist.py)
# ---------------------------------------------------------------------------


def _parse_named_row_clauses(johto: str) -> list[NamedRowClause]:
    """Parse named-row table clauses from johtolause text."""
    clauses: list[NamedRowClause] = []

    mixed = parse_named_table_row_mixed_clauses(johto)
    for clause in mixed:
        repeal_rows = clause.repeal_rows.targets
        replace_rows = clause.replace_rows.targets
        if repeal_rows:
            clauses.append(
                NamedRowClause(
                    action=StructuralAction.REPEAL,
                    named_targets=tuple(repeal_rows),
                    target_section=clause.repeal_section,
                )
            )
        if replace_rows:
            clauses.append(
                NamedRowClause(
                    action=StructuralAction.REPLACE,
                    named_targets=tuple(replace_rows),
                    target_section=clause.replace_section,
                )
            )

    single = parse_named_table_row_single_clauses(johto)
    for clause in single:
        action_enum = StructuralAction(clause.action)
        clauses.append(
            NamedRowClause(
                action=action_enum,
                named_targets=tuple(clause.rows.targets),
                target_section=clause.section,
            )
        )

    return clauses


@dataclass(frozen=True, slots=True)
class ItemShiftExtraRepealBinding:
    """One parser-owned trailing-moment repeal and its exact operation candidate."""

    clause: ItemShiftClause
    operation: AmendmentOp
    extra_repeal_target_paragraph: int
    source_clause: str
    source_span: tuple[int, int]
    rule_id: str = _ITEM_SHIFT_EXTRA_REPEAL_RULE_ID


def _parse_item_shift_with_extra_repeal(
    johto: str,
    *,
    scope_id: str,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> tuple[ItemShiftExtraRepealBinding, ...]:
    """Parse item-shift clauses that also carry a trailing ``ja N momentin`` repeal.

    The canonical parser owns both the semantic clause and its exact source
    witness.  This bridge only lowers its typed trailing-repeal result; it does
    not rescan raw prose.
    """
    results: list[ItemShiftExtraRepealBinding] = []
    if parser_evidence is None:
        parser_evidence = prepare_clause_parser_evidence(johto)
    for match in parse_item_shift_after_repeal_clauses(
        parser_evidence.parser_text
    ):
        clause = match.clause
        span = match.source_span
        if span is None:
            raise ValueError(
                "canonical item-shift trailing-repeal clause lacks its exact source span"
            )
        target_section = clause.target_section or ""
        if not target_section:
            raise ValueError(
                "canonical item-shift trailing-repeal clause lacks its target section"
            )
        token_indices = tuple(
            index
            for index, token in enumerate(parser_evidence.parser_tokens)
            if token.char_end > span[0] and token.char_start < span[1]
        )
        if not token_indices:
            raise ValueError(
                "canonical item-shift trailing-repeal clause lacks token-span evidence"
            )
        token_span = (token_indices[0], token_indices[-1] + 1)
        discriminator = hashlib.sha256(
            f"{scope_id}:{span[0]}:{span[1]}:{match.source_clause}".encode()
        ).hexdigest()[:16]
        op_id = f"explicit_repeal_after_item_shift_{discriminator}"
        extra_repeal_target_paragraph = match.extra_repeal_target_paragraph
        if extra_repeal_target_paragraph is None:
            raise ValueError(
                "canonical item-shift trailing-repeal projection lacks its paragraph"
            )
        extra_lo = LegalOperation(
            op_id=op_id,
            sequence=span[0],
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("section", target_section),
                    ("subsection", str(extra_repeal_target_paragraph)),
                )
            ),
            witness_rule_id=_ITEM_SHIFT_EXTRA_REPEAL_RULE_ID,
            parse_witness=ParseWitness(
                rule_id=_ITEM_SHIFT_EXTRA_REPEAL_RULE_ID,
                source_span=token_span,
            ),
            raw_text=match.source_clause,
        )
        extra_op = AmendmentOp(
            op_id=op_id,
            op_type=OpType.REPEAL,
            lo=extra_lo,
            extraction_provenance_tags=(_ITEM_AND_MOMENT_TARGET_TAG,),
            witness_rule_id=_ITEM_SHIFT_EXTRA_REPEAL_RULE_ID,
        )
        results.append(
            ItemShiftExtraRepealBinding(
                clause=clause,
                operation=extra_op,
                extra_repeal_target_paragraph=extra_repeal_target_paragraph,
                source_clause=match.source_clause,
                source_span=span,
            )
        )
    return tuple(results)


@dataclass(frozen=True, slots=True)
class ItemShiftClauseBinding:
    """One canonical item-shift clause bound to its exact repeal operation."""

    clause: ItemShiftClause
    candidate: "ItemShiftBindingCandidate"
    source_clause: str
    source_span: tuple[int, int]
    rule_id: str = _ITEM_SHIFT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class ItemShiftBindingCandidate:
    """One exact repeal operation considered for an item-shift binding."""

    op_id: str
    target_unit_kind: TargetUnitKind
    target_part: str
    target_chapter: str
    target_section: str
    target_paragraph: int | None
    target_item: str
    target_subitem: str
    target_special: str


@dataclass(frozen=True, slots=True)
class ItemShiftTaggingResidual:
    """A parsed or parse-declined item-shift candidate that authorized no op."""

    clause: ItemShiftClause | None
    reason_code: str
    source_clause: str
    source_span: tuple[int, int]
    candidates: tuple[ItemShiftBindingCandidate, ...] = ()
    rule_id: str = _ITEM_SHIFT_BINDING_RULE_ID


@dataclass(frozen=True, slots=True)
class ItemShiftTaggingResult:
    """Total account of canonical item-shift clauses considered for tagging."""

    ops: tuple[AmendmentOp, ...]
    bindings: tuple[ItemShiftClauseBinding, ...]
    residuals: tuple[ItemShiftTaggingResidual, ...]


@dataclass(frozen=True, slots=True)
class _PendingItemShiftClaim:
    """One parsed shift claim awaiting conflict-free binding to an op."""

    op_position: int
    clause: ItemShiftClause
    candidate: ItemShiftBindingCandidate
    source_clause: str
    source_span: tuple[int, int]
    effect: PostRepealItemShiftEffect


def _item_shift_clause_binding_finding(
    binding: ItemShiftClauseBinding,
    *,
    amendment_id: str,
) -> Finding:
    """Project one accepted marker binding onto the governed evidence ledger."""

    candidate = binding.candidate
    diagnostic = FrontendDiagnostic(
        diagnostic_id="fi-item-shift-clause-binding-authorized",
        jurisdiction="fi",
        frontend="finland.normalize_and_compile_ops",
        phase="elaborate",
        severity="info",
        rule_id=binding.rule_id,
        message=(
            "A canonical typed item-shift clause bound exactly one item-level "
            "REPEAL op and authorized only its post-repeal item-shift rider."
        ),
        blocking=False,
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        safe_default=(
            "apply_only_the_exact_bound_item_shift_rider_and_keep_the_downstream_"
            "execution_authorization_gate"
        ),
        forbidden_shortcuts=(
            "finding_as_execution_authorization",
            "raw_source_clause_as_replay_instruction",
            "broaden_binding_beyond_exact_repeal_target",
        ),
        detail={
            "binding_kind": "post_repeal_item_shift",
            "authorized_effect": "post_repeal_item_shift_label",
            "execution_authorization_minted": False,
            "op_id": candidate.op_id,
            "target_unit_kind": candidate.target_unit_kind,
            "target_part": candidate.target_part,
            "target_chapter": candidate.target_chapter,
            "target_section": candidate.target_section,
            "target_paragraph": candidate.target_paragraph,
            "target_item": candidate.target_item,
            "target_subitem": candidate.target_subitem,
            "target_special": candidate.target_special,
            "source_items": binding.clause.source_items,
            "target_items": binding.clause.target_items,
            "source_clause": binding.source_clause,
            "source_span": binding.source_span,
        },
    )
    projected = frontend_diagnostic_findings((diagnostic,))[0]
    return dc_replace(projected, source_statute=amendment_id)


def _item_shift_extra_repeal_binding_finding(
    binding: ItemShiftExtraRepealBinding,
    *,
    amendment_id: str,
    synthesized: bool,
    bound_op_ids: tuple[str, ...],
) -> Finding:
    """Project one exact trailing-repeal binding onto the governed evidence ledger."""

    op = binding.operation
    target = _supplement_target_view(op)
    disposition = (
        "synthesized_operation"
        if synthesized
        else "already_present_exact_operation"
    )
    diagnostic = FrontendDiagnostic(
        diagnostic_id="fi-item-shift-extra-repeal-binding-authorized",
        jurisdiction="fi",
        frontend="finland.normalize_and_compile_ops",
        phase="elaborate",
        severity="info",
        rule_id=binding.rule_id,
        message=(
            "A canonical typed item-shift clause supplied an exact trailing-moment "
            "REPEAL target; the frontend either retained an exact existing op or "
            "synthesized only that operation."
        ),
        blocking=False,
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        safe_default=(
            "retain_only_the_exact_typed_trailing_repeal_and_keep_the_downstream_"
            "execution_authorization_gate"
        ),
        forbidden_shortcuts=(
            "finding_as_execution_authorization",
            "raw_source_clause_as_replay_instruction",
            "synthesize_any_unparsed_trailing_target",
        ),
        detail={
            "binding_kind": "trailing_moment_repeal",
            "supplement_disposition": disposition,
            "synthesized": synthesized,
            "authorized_effect": "repeal_subsection",
            "execution_authorization_minted": False,
            "op_ids": bound_op_ids,
            "op_type": op.op_type,
            "target_unit_kind": target.target_unit_kind,
            "target_part": target.target_part or "",
            "target_chapter": target.target_chapter or "",
            "target_section": target.target_section,
            "target_paragraph": binding.extra_repeal_target_paragraph,
            "source_clause": binding.source_clause,
            "source_span": binding.source_span,
        },
    )
    projected = frontend_diagnostic_findings((diagnostic,))[0]
    return dc_replace(projected, source_statute=amendment_id)


def _tag_explicit_item_shift_after_repeal_hints(
    ops: list[AmendmentOp],
    johto: str,
    *,
    amendment_id: str = "",
    findings_out: list[Finding] | None = None,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> ItemShiftTaggingResult:
    """Attach narrow post-repeal item-renumber hints from explicit jolloin clauses.

    Delegates to the canonical ``clause_surface.parse_item_shift_clauses`` for
    parsing; every recognized clause is either bound to an exact repeal op or
    returned as a typed residual.
    """
    if parser_evidence is None:
        parser_evidence = prepare_clause_parser_evidence(johto)
    parsed = parse_item_shift_clauses(parser_evidence.parser_text)
    if not parsed.clauses and not parsed.residuals:
        return ItemShiftTaggingResult(
            ops=tuple(ops),
            bindings=(),
            residuals=(),
        )

    tagged_ops = list(ops)
    bindings: list[ItemShiftClauseBinding] = []
    pending_claims: list[_PendingItemShiftClaim] = []
    residuals: list[ItemShiftTaggingResidual] = [
        ItemShiftTaggingResidual(
            clause=None,
            reason_code=declined.reason_code,
            source_clause=declined.source_clause,
            source_span=declined.source_span,
        )
        for declined in parsed.residuals
    ]
    for parsed_clause in parsed.clauses:
        clause = parsed_clause.clause
        if not clause.source_items or not clause.target_items:
            residuals.append(
                ItemShiftTaggingResidual(
                    clause=clause,
                    reason_code=_ITEM_SHIFT_UNBOUND_REASON_CODE,
                    source_clause=parsed_clause.source_clause,
                    source_span=parsed_clause.source_span,
                )
            )
            continue
        repealed = clause.target_items[0]
        coarse_candidate_pairs_list: list[
            tuple[int, AmendmentOp, ItemShiftBindingCandidate]
        ] = []
        for position, op in enumerate(tagged_ops):
            target = _supplement_target_view(op)
            if not (
                op.op_type == OpType.REPEAL
                and target.target_section == clause.target_section
                and target.target_paragraph == clause.target_paragraph
                and normalized_label_key(target.target_item or "") == repealed
            ):
                continue
            coarse_candidate_pairs_list.append(
                (
                    position,
                    op,
                    ItemShiftBindingCandidate(
                        op_id=op.op_id,
                        target_unit_kind=target.target_unit_kind,
                        target_part=target.target_part or "",
                        target_chapter=target.target_chapter or "",
                        target_section=target.target_section,
                        target_paragraph=target.target_paragraph,
                        target_item=target.target_item or "",
                        target_subitem=target.target_subitem or "",
                        target_special=target.target_special or "",
                    ),
                )
            )
        coarse_candidate_pairs = tuple(coarse_candidate_pairs_list)
        candidate_pairs = tuple(
            (position, op, candidate)
            for position, op, candidate in coarse_candidate_pairs
            if candidate.target_unit_kind == "section"
            and candidate.target_paragraph is not None
            and bool(candidate.target_item)
            and not candidate.target_subitem
            and not candidate.target_special
        )
        candidates = tuple(
            candidate for _position, _op, candidate in candidate_pairs
        )
        if len(candidate_pairs) == 1:
            position, _op, candidate = candidate_pairs[0]
            token_indices = tuple(
                index
                for index, token in enumerate(parser_evidence.parser_tokens)
                if token.char_end > parsed_clause.source_span[0]
                and token.char_start < parsed_clause.source_span[1]
            )
            if not token_indices:
                residuals.append(
                    ItemShiftTaggingResidual(
                        clause=clause,
                        reason_code="item_shift_clause_token_witness_missing",
                        source_clause=parsed_clause.source_clause,
                        source_span=parsed_clause.source_span,
                        candidates=(candidate,),
                    )
                )
                continue
            pending_claims.append(
                _PendingItemShiftClaim(
                    op_position=position,
                    clause=clause,
                    candidate=candidate,
                    source_clause=parsed_clause.source_clause,
                    source_span=parsed_clause.source_span,
                    effect=PostRepealItemShiftEffect(
                        source_items=tuple(clause.source_items),
                        target_items=tuple(clause.target_items),
                        source_clause=parsed_clause.source_clause,
                        source_span=parsed_clause.source_span,
                        parse_witness=ParseWitness(
                            rule_id=_ITEM_SHIFT_BINDING_RULE_ID,
                            source_span=(
                                token_indices[0],
                                token_indices[-1] + 1,
                            ),
                        ),
                        rule_id=_ITEM_SHIFT_BINDING_RULE_ID,
                    ),
                )
            )
        else:
            inexact_candidates = tuple(
                candidate
                for _position, _op, candidate in coarse_candidate_pairs
                if candidate not in candidates
            )
            residuals.append(
                ItemShiftTaggingResidual(
                    clause=clause,
                    reason_code=(
                        _ITEM_SHIFT_UNBOUND_REASON_CODE
                        if not coarse_candidate_pairs
                        else _ITEM_SHIFT_INEXACT_REASON_CODE
                        if inexact_candidates and not candidates
                        else _ITEM_SHIFT_AMBIGUOUS_REASON_CODE
                    ),
                    source_clause=parsed_clause.source_clause,
                    source_span=parsed_clause.source_span,
                    candidates=candidates or inexact_candidates,
                )
            )

    claims_by_position: dict[int, list[_PendingItemShiftClaim]] = {}
    for claim in pending_claims:
        claims_by_position.setdefault(claim.op_position, []).append(claim)
    for position, claims in claims_by_position.items():
        op = tagged_ops[position]
        existing = op.post_repeal_item_shift_effect
        canonical = claims[0]
        canonical_semantics = (
            canonical.effect.source_items,
            canonical.effect.target_items,
        )
        claims_agree = all(
            (
                claim.effect.source_items,
                claim.effect.target_items,
            )
            == canonical_semantics
            for claim in claims
        )
        existing_agrees = existing is None or (
            existing.source_items,
            existing.target_items,
        ) == canonical_semantics
        if not claims_agree or not existing_agrees:
            residuals.extend(
                ItemShiftTaggingResidual(
                    clause=claim.clause,
                    reason_code=_ITEM_SHIFT_CONFLICT_REASON_CODE,
                    source_clause=claim.source_clause,
                    source_span=claim.source_span,
                    candidates=(claim.candidate,),
                )
                for claim in claims
            )
            continue
        if existing is not None:
            op.post_repeal_item_shift_label = canonical.clause.target_items[0]
            residuals.extend(
                ItemShiftTaggingResidual(
                    clause=claim.clause,
                    reason_code=_ITEM_SHIFT_DUPLICATE_REASON_CODE,
                    source_clause=claim.source_clause,
                    source_span=claim.source_span,
                    candidates=(claim.candidate,),
                )
                for claim in claims
            )
            continue

        op.post_repeal_item_shift_label = canonical.clause.target_items[0]
        op.post_repeal_item_shift_effect = canonical.effect
        # Preserve the owning repeal parser witness. The item-shift rule is
        # composable evidence, not a replacement parser or recovery stamp.
        if not op.witness_rule_id:
            op.witness_rule_id = _ITEM_SHIFT_BINDING_RULE_ID
        if op.lo is not None:
            op.lo = dc_replace(op.lo, raw_text=canonical.source_clause)
        binding = ItemShiftClauseBinding(
            clause=canonical.clause,
            candidate=canonical.candidate,
            source_clause=canonical.source_clause,
            source_span=canonical.source_span,
        )
        bindings.append(binding)
        if findings_out is not None:
            findings_out.append(
                _item_shift_clause_binding_finding(
                    binding,
                    amendment_id=amendment_id,
                )
            )
        residuals.extend(
            ItemShiftTaggingResidual(
                clause=claim.clause,
                reason_code=_ITEM_SHIFT_DUPLICATE_REASON_CODE,
                source_clause=claim.source_clause,
                source_span=claim.source_span,
                candidates=(claim.candidate,),
            )
            for claim in claims[1:]
        )
    return ItemShiftTaggingResult(
        ops=tuple(tagged_ops),
        bindings=tuple(bindings),
        residuals=tuple(residuals),
    )


def _supplement_missing_repeals_after_item_shift_clause(
    ops: list[AmendmentOp],
    johto: str,
    *,
    scope_id: str,
    findings_out: list[Finding] | None = None,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> list[AmendmentOp]:
    """Recover coordinated repeal targets that PEG drops after a jolloin side-effect clause.

    Delegates to ``_parse_item_shift_with_extra_repeal`` for parsing; only
    appends the synthesized REPEAL op when not already present.
    """
    results = _parse_item_shift_with_extra_repeal(
        johto,
        scope_id=scope_id,
        parser_evidence=parser_evidence,
    )
    if not results:
        return ops

    supplemented = list(ops)
    for binding in results:
        extra_op = binding.operation
        extra_target = _supplement_target_view(extra_op)
        already_present = tuple(
            op
            for op in supplemented
            if (
                op.op_type == OpType.REPEAL
                and (
                    target := _supplement_target_view(op)
                ).target_unit_kind
                == "section"
                and target.target_part == extra_target.target_part
                and target.target_chapter == extra_target.target_chapter
                and target.target_section == extra_target.target_section
                and target.target_paragraph == extra_target.target_paragraph
                and not target.target_item
                and not target.target_subitem
                and not target.target_special
            )
        )
        if already_present:
            if findings_out is not None:
                findings_out.append(
                    _item_shift_extra_repeal_binding_finding(
                        binding,
                        amendment_id=scope_id,
                        synthesized=False,
                        bound_op_ids=tuple(op.op_id for op in already_present),
                    )
                )
            continue
        supplemented.append(extra_op)
        if findings_out is not None:
            findings_out.append(
                _item_shift_extra_repeal_binding_finding(
                    binding,
                    amendment_id=scope_id,
                    synthesized=True,
                    bound_op_ids=(extra_op.op_id,),
                )
            )
    return supplemented


def _jolloin_moment_renumber_anchor(
    tokens: Sequence[Token],
    jolloin_pos: int,
) -> tuple[str, tuple[int, ...]] | None:
    """Return the section and inserted moments owning a dropped ``jolloin`` renumber.

    The evidence comes from the token scanner, not a prose regex: only a
    preceding ``N §:ään ... uusi ... momentti`` insertion span immediately before
    the ``JOLLOIN_MOVE`` sentinel can anchor the consequence renumber.
    """

    pykala_pos = None
    for idx in range(jolloin_pos - 1, -1, -1):
        token = tokens[idx]
        cat = token.cat
        if cat == "PYKALA":
            pykala_pos = idx
            break
        if cat == "VERB":
            break
    if pykala_pos is None or pykala_pos == 0:
        return None
    section_token = tokens[pykala_pos - 1]
    if section_token.cat != "NUM":
        return None
    between = tokens[pykala_pos + 1 : jolloin_pos]
    if not any(token.cat == "UUSI" for token in between):
        return None
    if not any(token.cat == "MOMENTTI" for token in between):
        return None
    inserted: list[int] = []
    seen_uusi = False
    for token in between:
        cat = token.cat
        if cat == "UUSI":
            seen_uusi = True
            continue
        if not seen_uusi:
            continue
        if cat == "MOMENTTI":
            break
        if cat == "NUM":
            text = str(token.text or "")
            if text.isdigit():
                inserted.append(int(text))
    return _norm_num_token(str(section_token.text or "")), tuple(inserted)


def _parse_jolloin_moment_renumber_clauses(
    johto: str,
) -> tuple[JolloinMomentRenumberClause, ...]:
    tokens, jolloin_pairs = apply_annotations_with_jolloin_pairs(tokenize(johto))
    if not jolloin_pairs:
        return ()
    clauses: list[JolloinMomentRenumberClause] = []
    for jolloin_pos, pairs in sorted(jolloin_pairs.items()):
        anchor = _jolloin_moment_renumber_anchor(tokens, jolloin_pos)
        if anchor is None:
            continue
        section, inserted_moments = anchor
        for pair in pairs:
            if pair.kind != "M":
                continue
            if not pair.source_label.isdigit() or not pair.destination_label.isdigit():
                continue
            clauses.append(
                JolloinMomentRenumberClause(
                    section=section,
                    source_moment=int(pair.source_label),
                    destination_moment=int(pair.destination_label),
                    inserted_moments=inserted_moments,
                )
            )
    return tuple(clauses)


def _supplement_jolloin_moment_renumber_ops(
    ops: list[AmendmentOp],
    johto: str,
) -> list[AmendmentOp]:
    """Recover scanner-owned ``jolloin`` subsection renumbers dropped by fallback parsing."""

    clauses = _parse_jolloin_moment_renumber_clauses(johto)
    if not clauses:
        return ops
    supplemented = list(ops)
    for idx, clause in enumerate(clauses):
        already_present = False
        for op in supplemented:
            if op.op_type != OpType.RENUMBER:
                continue
            target_view = _supplement_target_view(op)
            if _norm_num_token(target_view.target_section or "") != clause.section:
                continue
            if target_view.target_paragraph != clause.source_moment:
                continue
            destination = op.lo.destination if op.lo is not None else None
            if destination is None:
                continue
            dest_path = {kind: label for kind, label in destination.path}
            if dest_path.get("subsection") == str(clause.destination_moment):
                already_present = True
                break
        if already_present:
            continue
        target = LegalAddress(
            path=(
                ("section", clause.section),
                ("subsection", str(clause.source_moment)),
            )
        )
        destination = LegalAddress(
            path=(
                ("section", clause.section),
                ("subsection", str(clause.destination_moment)),
            )
        )
        renumber_ops = AmendmentOp.from_lo(
            LegalOperation(
                op_id=(
                    "jolloin_moment_renumber_"
                    f"{clause.section}_{clause.source_moment}_to_{clause.destination_moment}_{idx}"
                ),
                sequence=0,
                action=StructuralAction.RENUMBER,
                target=target,
                destination=destination,
                provenance_tags=(_JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG,),
                witness_rule_id="fi.jolloin_renumber",
                # The scanner-owned clause names the exact section and both
                # moment endpoints.  Preserve that source witness without
                # inventing an enclosing chapter that the clause did not
                # carry.
                scope_confidence=ScopeConfidence(
                    tag=_JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG,
                    source=ScopeResolutionSource.EXPLICIT_CHUNK,
                    confidence=ScopeResolutionConfidence.EXPLICIT,
                    resolved_chapter=None,
                ),
            ),
            len(supplemented),
        )
        for op in renumber_ops:
            op.extraction_provenance_tags = (
                *(
                    tag
                    for tag in op.extraction_provenance_tags
                    if tag != _JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG
                ),
                _JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG,
            )
            op.restamp_provenance()
        supplemented.extend(renumber_ops)
        for moment in clause.inserted_moments:
            insert_already_present = False
            for op in supplemented:
                target_view = _supplement_target_view(op)
                if (
                    op.op_type == OpType.INSERT
                    and _norm_num_token(target_view.target_section or "") == clause.section
                    and target_view.target_paragraph == moment
                    and not target_view.target_item
                    and not target_view.target_special
                ):
                    insert_already_present = True
                    break
            if insert_already_present:
                continue
            supplemented.append(
                AmendmentOp(
                    op_id=f"jolloin_moment_insert_{clause.section}_{moment}_{idx}",
                    op_type=OpType.INSERT,
                    **fi_section_target(
                        clause.section,
                        subsection=moment,
                    ),
                    extraction_provenance_tags=(_JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG,),
                    witness_rule_id="fi.jolloin_renumber",
                    scope_confidence=ScopeConfidence(
                        tag=_JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT_TAG,
                        source=ScopeResolutionSource.EXPLICIT_CHUNK,
                        confidence=ScopeResolutionConfidence.EXPLICIT,
                        resolved_chapter=None,
                    ),
                )
            )
    return supplemented


def _supplemented_op_target_address(op: AmendmentOp) -> LegalAddress | None:
    """Project one supplement op's typed selector into source evidence.

    ``AmendmentOp`` deliberately keeps an unresolved selector when the source
    did not declare an enclosing chapter/part.  The source-model projection
    still needs the unscoped relative path as evidence; it must not pretend
    that path is a live resolved identity.  Explicit scopes use the selector's
    own typed projection unchanged.
    """

    selector = op.target_selector
    address = selector.to_legal_address_if_complete()
    if address is None:
        address = LegalAddress(
            path=tuple(
                (segment.kind, _norm_num_token(segment.label))
                for segment in selector.relative_path
            ),
            special=selector.special,
        )
    return canonical_structural_address(address) or address


def supplemented_fi_effect_target_evidence(
    johto: str,
) -> tuple[FiSupplementedEffectTargetEvidence, ...]:
    """Return registered FI recovery targets as evidence-only carriers.

    The canonical ClauseAST/LegalOperation projection remains the primary
    target owner.  This helper runs only the existing, named supplement lane
    over an empty op list so it discovers the explicit residual constructions
    that the primary lowering intentionally leaves for recovery.  It does not
    emit legal operations, resolve live nodes, inspect payload text, or grant
    replay authority.  Callers must union these carriers with canonical
    parser-owned targets and retain their ``proof_refs``.
    """

    if not str(johto or "").strip():
        return ()
    supplemented: list[AmendmentOp] = []
    supplemented = _supplement_item_and_moment_clause_ops(supplemented, johto)
    supplemented = _supplement_mixed_explicit_clause_ops(supplemented, johto)
    supplemented = _supplement_jolloin_moment_renumber_ops(supplemented, johto)

    proof_by_address: dict[LegalAddress, list[str]] = {}
    for op in supplemented:
        address = _supplemented_op_target_address(op)
        if address is None:
            continue
        proof_ref = op.witness_rule_id or "fi.supplemented_effect_target.v1"
        refs = proof_by_address.setdefault(address, [])
        if proof_ref not in refs:
            refs.append(proof_ref)
    return tuple(
        FiSupplementedEffectTargetEvidence(
            address=address,
            proof_refs=tuple(refs),
        )
        for address, refs in proof_by_address.items()
    )


def _supplement_named_table_row_mixed_clause_ops(
    ops: list[AmendmentOp],
    johto: str,
    *,
    sectionless_body_payload: "SourcePayloadLookupResult | None" = None,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> list[AmendmentOp]:
    """Recover mixed repeal+replace row-table clauses that PEG flattens.

    Consumes the canonical mixed carrier directly so each action retains its
    own target section and source span.
    """
    if parser_evidence is None:
        parser_evidence = prepare_clause_parser_evidence(johto)
    clauses = parse_named_table_row_mixed_clauses(
        parser_evidence.parser_text
    )
    if not clauses:
        return ops

    supplemented = list(ops)

    def _op_source_span(op: AmendmentOp) -> tuple[int, int] | None:
        witness = op.lo.parse_witness if op.lo is not None else None
        if witness is None:
            return None
        return witness_char_span(witness, parser_evidence.parser_tokens)

    def _in_action_span(
        op: AmendmentOp,
        *,
        start: int,
        end: int,
    ) -> bool:
        span = _op_source_span(op)
        return span is not None and start <= span[0] < end

    def _with_mixed_rows(
        op: AmendmentOp,
        rows: tuple[str, ...],
    ) -> AmendmentOp:
        return dc_replace(
            op,
            named_row_targets=tuple(
                dict.fromkeys((*op.named_row_targets, *rows))
            ),
            extraction_provenance_tags=tuple(
                dict.fromkeys(
                    (
                        *op.extraction_provenance_tags,
                        _NAMED_TABLE_ROW_MIXED_RECOVERY_TAG,
                    )
                )
            ),
            witness_rule_id=(
                op.witness_rule_id
                or _NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID
            ),
        )

    def _token_span_for_chars(start: int, end: int) -> tuple[int, int] | None:
        covered = [
            index
            for index, token in enumerate(parser_evidence.parser_tokens)
            if token.char_end > start and token.char_start < end
        ]
        if covered:
            return min(covered), max(covered) + 1
        # Citation/name transport tokens may intentionally carry no character
        # coordinates (their source text was folded into a typed placeholder).
        # Bind the witness to the nearest canonical token interval instead of
        # pretending the placeholder has a source span of its own.
        tokens = parser_evidence.parser_tokens
        before = [
            index
            for index, token in enumerate(tokens)
            if token.char_start >= 0 and token.char_end <= start
        ]
        after = [
            index
            for index, token in enumerate(tokens)
            if token.char_start >= 0 and token.char_start >= end
        ]
        token_start = before[-1] + 1 if before else 0
        token_end = after[0] if after else len(tokens)
        if token_start > 0 and tokens[token_start - 1].char_end == start:
            token_start -= 1
        return (
            (token_start, token_end)
            if token_end > token_start
            else None
        )

    def _with_action_witness(
        op: AmendmentOp,
        *,
        action: StructuralAction,
        action_start: int,
        action_end: int,
        op_id: str | None = None,
    ) -> AmendmentOp:
        """Carry the canonical clause span onto a recovered action.

        The grammar's broad section operation can be witnessed by the trailing
        ``1 §`` token, while the mixed recognizer owns the preceding named-row
        action.  Replacing that span with the parser-token span of the canonical
        mixed carrier keeps the derived repeal/replace pair auditable without
        introducing a second surface parser.
        """
        token_span = _token_span_for_chars(action_start, action_end)
        if op.lo is None or token_span is None:
            return dc_replace(
                op,
                op_id=op_id or op.op_id,
                witness_rule_id=_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID,
            )
        return dc_replace(
            op,
            op_id=op_id or op.op_id,
            witness_rule_id=_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID,
            lo=dc_replace(
                op.lo,
                op_id=op_id or op.lo.op_id,
                action=action,
                witness_rule_id=_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID,
                parse_witness=ParseWitness(
                    rule_id=_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID,
                    source_span=token_span,
                ),
            ),
        )

    # A sectionless body root is a source-topology witness, not permission to
    # apply a broad section replacement.  When the canonical parser emitted one
    # broad section op for a mixed named-row clause, split that op into the
    # source-owned row repeal and row replacement before the payload stage.  The
    # source-model result is deliberately required here: the same prose shape
    # without the sectionless-body witness retains the ordinary parser output.
    def _has_named_row_table_payload(payload_ir: object) -> bool:
        if not isinstance(payload_ir, IRNode) or payload_ir.kind is not IRNodeKind.SECTION:
            return False
        subsections = [
            child for child in payload_ir.children if child.kind is IRNodeKind.SUBSECTION
        ]
        if len(subsections) != 1:
            return False
        paragraphs = [
            child for child in subsections[0].children if child.kind is IRNodeKind.PARAGRAPH
        ]
        return bool(paragraphs) and all(
            str(child.attrs.get("row_anchor", "")).strip() for child in paragraphs
        )

    sectionless_shape_is_admissible = (
        sectionless_body_payload is not None
        and sectionless_body_payload.payload_basis
        in {"body_inventory", "coverage_payload_ref", "sectionless_body_root"}
        and sectionless_body_payload.payload_ir is not None
        and _has_named_row_table_payload(sectionless_body_payload.payload_ir)
        and sectionless_body_payload.query.unit_kind == "section"
        and len(supplemented) == 1
        and supplemented[0].op_type in {OpType.REPLACE, OpType.INSERT}
        and (
            (supplemented_target := _supplement_target_view(supplemented[0])).target_unit_kind
            == "section"
        )
        and supplemented_target.target_paragraph is None
        and supplemented_target.target_item is None
        and not supplemented_target.target_special
    )
    if sectionless_shape_is_admissible:
        broad = supplemented[0]
        for clause in clauses:
            if (
                clause.repeal_section != clause.replace_section
                or clause.repeal_section
                != sectionless_body_payload.query.label
            ):
                continue
            if _supplement_target_view(broad).target_section != clause.replace_section:
                continue
            replacement = _with_mixed_rows(
                broad,
                clause.replace_rows.targets,
            )
            replacement = _with_action_witness(
                replacement,
                action=StructuralAction.REPLACE,
                action_start=clause.replace_source_start,
                action_end=clause.source_end,
            )
            repeal = _with_action_witness(
                dc_replace(
                    replacement,
                    op_id=f"{broad.op_id}:named_repeal",
                    op_type=OpType.REPEAL,
                    named_row_targets=tuple(clause.repeal_rows.targets),
                ),
                action=StructuralAction.REPEAL,
                action_start=clause.source_start,
                action_end=clause.replace_source_start,
                op_id=f"{broad.op_id}:named_repeal",
            )
            return [repeal, replacement]

    for idx, clause in enumerate(clauses):
        tagged_repeal = False
        for pos, op in enumerate(supplemented):
            target = _supplement_target_view(op)
            if (
                op.op_type == OpType.REPEAL
                and target.target_section
                == clause.repeal_section
                and target.target_unit_kind == "section"
                and target.target_paragraph is None
                and target.target_item is None
                and not target.target_special
                and _in_action_span(
                    op,
                    start=clause.source_start,
                    end=clause.replace_source_start,
                )
            ):
                supplemented[pos] = _with_mixed_rows(
                    op,
                    clause.repeal_rows.targets,
                )
                tagged_repeal = True
                break
        if not tagged_repeal:
            continue

        tagged_replace = False
        for pos, op in enumerate(supplemented):
            target = _supplement_target_view(op)
            if (
                op.op_type == OpType.REPLACE
                and target.target_section
                == clause.replace_section
                and target.target_unit_kind == "section"
                and target.target_paragraph is None
                and target.target_item is None
                and not target.target_special
                and _in_action_span(
                    op,
                    start=clause.replace_source_start,
                    end=clause.source_end,
                )
            ):
                supplemented[pos] = _with_mixed_rows(
                    op,
                    clause.replace_rows.targets,
                )
                tagged_replace = True
                break
        if tagged_replace:
            continue

        recovered = AmendmentOp(
            op_id=f"named_table_row_replace_{idx}",
            op_type=OpType.REPLACE,
            **fi_section_target(clause.replace_section),
            named_row_targets=tuple(clause.replace_rows.targets),
            extraction_provenance_tags=(
                _NAMED_TABLE_ROW_MIXED_RECOVERY_TAG,
            ),
            witness_rule_id=_NAMED_TABLE_ROW_MIXED_RECOVERY_RULE_ID,
        )
        insert_at = len(supplemented)
        for pos, existing in enumerate(supplemented):
            span = _op_source_span(existing)
            if (
                span is not None
                and span[0] > clause.replace_source_start
            ):
                insert_at = pos
                break
        supplemented.insert(
            insert_at,
            recovered,
        )
    return supplemented


def _tag_named_table_row_single_clause_ops(
    ops: list[AmendmentOp],
    johto: str,
    *,
    amendment_id: str = "",
    findings_out: list[Finding] | None = None,
    parser_evidence: ClauseParserEvidenceTape | None = None,
) -> list[AmendmentOp]:
    """Tag broad single-row table clauses so normalization can resolve them.

    Delegates to ``_parse_named_row_clauses`` for parsing; only performs the
    typed row-target tagging side-effect.
    """
    if parser_evidence is None:
        parser_evidence = prepare_clause_parser_evidence(johto)
    clauses = sorted(
        parse_named_table_row_single_clauses(parser_evidence.parser_text),
        key=lambda clause: clause.source_start,
    )
    if not clauses:
        return ops

    supplemented = list(ops)

    def _source_char_span(op: AmendmentOp) -> tuple[int, int] | None:
        witness = op.lo.parse_witness if op.lo is not None else None
        if witness is None:
            return None
        return witness_char_span(witness, parser_evidence.parser_tokens)

    def _source_char_start(op: AmendmentOp) -> int | None:
        char_span = _source_char_span(op)
        return char_span[0] if char_span is not None else None

    def _belongs_to_clause(
        op: AmendmentOp,
        clause_source_start: int,
        clause_source_end: int,
    ) -> bool:
        if has_recognizer(
            op.provenance,
            RecognizerId.NAMED_TABLE_ROW_SINGLE_RECOVERY,
        ):
            return True
        char_span = _source_char_span(op)
        return (
            char_span is not None
            and clause_source_start <= char_span[0] < clause_source_end
        )

    for idx, clause in enumerate(clauses):
        action = StructuralAction(clause.action)
        tagged = False
        for pos, op in enumerate(supplemented):
            target = _supplement_target_view(op)
            if (
                op.op_type.lower() == action.value
                and target.target_section == clause.section
                and target.target_unit_kind == "section"
                and target.target_paragraph is None
                and target.target_item is None
                and not target.target_special
                and _belongs_to_clause(
                    op,
                    clause.source_start,
                    clause.source_end,
                )
            ):
                if tuple(op.named_row_targets) == tuple(clause.rows.targets):
                    supplemented[pos] = dc_replace(
                        op,
                        extraction_provenance_tags=tuple(
                            dict.fromkeys(
                                (
                                    *op.extraction_provenance_tags,
                                    _NAMED_TABLE_ROW_SINGLE_RECOVERY_TAG,
                                )
                            )
                        ),
                        witness_rule_id=(
                            op.witness_rule_id
                            or _NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID
                        ),
                    )
                    tagged = True
                    break
                merged = tuple(
                    dict.fromkeys(
                        (*op.named_row_targets, *clause.rows.targets)
                    )
                )
                supplemented[pos] = dc_replace(
                    op,
                    named_row_targets=merged,
                    extraction_provenance_tags=tuple(
                        dict.fromkeys(
                            (
                                *op.extraction_provenance_tags,
                                _NAMED_TABLE_ROW_SINGLE_RECOVERY_TAG,
                            )
                        )
                    ),
                    witness_rule_id=(
                        op.witness_rule_id
                        or _NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID
                    ),
                )
                tagged = True
                break
        if tagged:
            continue
        if action is StructuralAction.REPEAL:
            if findings_out is not None:
                findings_out.append(
                    Finding(
                        kind="ELAB.REJECTED_OPERATION",
                        role="observation",
                        stage="frontend_extraction",
                        source_statute=amendment_id,
                        blocking=False,
                        detail={
                            "reason_code": (
                                "ELAB.UNSUPPORTED_NAMED_REGIONAL_ROW_REPEAL"
                            ),
                            "rule_id": (
                                _NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID
                            ),
                            "target_section": clause.section,
                            "named_row_targets": clause.rows.targets,
                            "clause_text": clause.raw_text[:400],
                            "strict_disposition": "block",
                            "quirks_disposition": (
                                QuirksDisposition.RECORD_UNSUPPORTED
                            ),
                        },
                    )
                )
            continue
        recovered_op_type = (
            OpType.REPLACE
            if action is StructuralAction.REPLACE
            else OpType.REPEAL
        )
        recovered = AmendmentOp(
            op_id=f"named_table_row_single_{action.value}_{idx}",
            op_type=recovered_op_type,
            **fi_section_target(clause.section or ""),
            named_row_targets=tuple(clause.rows.targets),
            extraction_provenance_tags=(_NAMED_TABLE_ROW_SINGLE_RECOVERY_TAG,),
            witness_rule_id=_NAMED_TABLE_ROW_SINGLE_RECOVERY_RULE_ID,
        )
        insert_at = len(supplemented)
        for pos, existing in enumerate(supplemented):
            existing_start = _source_char_start(existing)
            if existing_start is not None and existing_start > clause.source_start:
                insert_at = pos
                break
        supplemented.insert(insert_at, recovered)
    return supplemented


def _numbered_table_targets_by_section(johto: str) -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for target in collect_johto_numbered_table_targets(johto):
        labels = out.setdefault(target.section_label, [])
        if target.table_label not in labels:
            labels.append(target.table_label)
    return {section: tuple(labels) for section, labels in out.items()}


def _with_numbered_table_targets(op: AmendmentOp, labels: tuple[str, ...]) -> AmendmentOp:
    merged = tuple(dict.fromkeys((*op.numbered_table_targets, *labels)))
    tags = tuple(dict.fromkeys((*op.extraction_provenance_tags, _NUMBERED_TABLE_TARGET_TAG)))
    return dc_replace(
        op,
        numbered_table_targets=merged,
        extraction_provenance_tags=tags,
        witness_rule_id=op.witness_rule_id or _NUMBERED_TABLE_TARGET_RULE_ID,
    )


def _tag_numbered_table_target_clause_ops(
    ops: list[AmendmentOp],
    johto: str,
) -> list[AmendmentOp]:
    """Attach explicit ``N §:n taulukko M`` targets to section replace ops."""
    targets_by_section = _numbered_table_targets_by_section(johto)
    if not targets_by_section:
        return ops

    supplemented = list(ops)
    for idx, (section, table_labels) in enumerate(targets_by_section.items()):
        tagged = False
        for pos, op in enumerate(supplemented):
            target = _supplement_target_view(op)
            if (
                op.op_type == OpType.REPLACE
                and target.target_section == section
                and target.target_unit_kind == "section"
                and target.target_paragraph is None
                and target.target_item is None
                and not target.target_special
            ):
                supplemented[pos] = _with_numbered_table_targets(op, table_labels)
                tagged = True
                break
        if tagged:
            continue
        supplemented.append(
            AmendmentOp(
                op_id=f"numbered_table_target_replace_{idx}",
                op_type=OpType.REPLACE,
                **fi_section_target(section),
                numbered_table_targets=table_labels,
                extraction_provenance_tags=(_NUMBERED_TABLE_TARGET_TAG,),
                witness_rule_id=_NUMBERED_TABLE_TARGET_RULE_ID,
            )
        )
    return supplemented


def _parse_item_labels(raw_items: str) -> tuple[str, ...]:
    labels: list[str] = []
    for raw_label in re.findall(r"\d{1,3}", raw_items or ""):
        label = _norm_num_token(raw_label)
        if label and label not in labels:
            labels.append(label)
    return tuple(labels)


def _match_chapter(match: re.Match[str]) -> str | None:
    return _norm_num_token(match.group("chapter") or "") or None


def _parse_item_and_moment_replace_clauses(johto: str) -> tuple[ItemAndMomentReplaceClause, ...]:
    clauses: list[ItemAndMomentReplaceClause] = []
    for match in _REPLACE_ITEMS_AND_MOMENT_RE.finditer(johto or ""):
        section = _norm_num_token(match.group("section"))
        item_labels = _parse_item_labels(match.group("items"))
        if not section or not item_labels:
            continue
        clauses.append(
            ItemAndMomentReplaceClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                item_labels=item_labels,
                extra_moment=int(match.group("extra_moment")),
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


def _parse_item_insert_clauses(johto: str) -> tuple[ItemInsertClause, ...]:
    clauses: list[ItemInsertClause] = []
    for match in _INSERT_ITEM_RE.finditer(johto or ""):
        section = _norm_num_token(match.group("section"))
        item_label = _norm_num_token(match.group("item_before") or match.group("item_after") or "")
        if not section or not item_label:
            continue
        clauses.append(
            ItemInsertClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                item_label=item_label,
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


_ANY_CHAPTER: object = object()


@dataclass(slots=True)
class _MixedExplicitOpIndex:
    """Call-local presence index for the mixed-explicit supplement lane."""

    exact_scoped: set[tuple[str, str, str | None, int, str | None]] = field(
        default_factory=set
    )
    exact_any_chapter: set[tuple[str, str, int, str | None]] = field(
        default_factory=set
    )
    whole_scoped: set[tuple[str, str, str | None]] = field(default_factory=set)
    whole_any_chapter: set[tuple[str, str]] = field(default_factory=set)

    @classmethod
    def from_ops(cls, ops: Sequence[AmendmentOp]) -> "_MixedExplicitOpIndex":
        index = cls()
        for op in ops:
            index.add(op)
        return index

    def add(self, op: AmendmentOp) -> None:
        target = _supplement_target_view(op)
        section = target.target_section
        if (
            target.target_unit_kind != "section"
            or not section
            or target.target_special
        ):
            return
        op_type = op.op_type.value
        chapter = target.target_chapter
        moment = target.target_paragraph or 0
        item = target.target_item or None
        self.exact_scoped.add((op_type, section, chapter, moment, item))
        self.exact_any_chapter.add((op_type, section, moment, item))
        if target.target_paragraph is None and item is None:
            self.whole_scoped.add((op_type, section, chapter))
            self.whole_any_chapter.add((op_type, section))

    def has_exact(
        self,
        *,
        op_type: str,
        section: str,
        moment: int,
        item: str | None,
        chapter: str | None | object,
    ) -> bool:
        if chapter is _ANY_CHAPTER:
            return (op_type, section, moment, item) in self.exact_any_chapter
        return (op_type, section, chapter, moment, item) in self.exact_scoped

    def has_whole(
        self,
        *,
        op_type: str,
        section: str,
        chapter: str | None | object,
    ) -> bool:
        if chapter is _ANY_CHAPTER:
            return (op_type, section) in self.whole_any_chapter
        return (op_type, section, chapter) in self.whole_scoped


def _chapter_matches(op_chapter: str | None, chapter: str | None | object) -> bool:
    return chapter is _ANY_CHAPTER or op_chapter == chapter


def _scope_tags_for_chapter(chapter: str | None) -> tuple[str, ...]:
    return (_EXPLICIT_CHAPTER_SCOPE_TAG,) if chapter else ()


def _has_op(
    ops: list[AmendmentOp],
    *,
    op_type: str,
    section: str,
    moment: int,
    item: str | None,
    chapter: str | None | object = _ANY_CHAPTER,
) -> bool:
    for op in ops:
        target = _supplement_target_view(op)
        if (
            op.op_type == op_type
            and target.target_unit_kind == "section"
            and target.target_section == section
            and _chapter_matches(target.target_chapter, chapter)
            and target.target_paragraph == moment
            and (target.target_item or None) == item
            and not target.target_special
        ):
            return True
    return False


def _blocks_moment_supplement(
    ops: list[AmendmentOp],
    *,
    section: str,
    chapter: str | None,
) -> bool:
    chapter_filter: str | None | object = chapter if chapter is not None else _ANY_CHAPTER
    for op in ops:
        target = _supplement_target_view(op)
        if (
            target.target_unit_kind == "section"
            and target.target_section == section
            and _chapter_matches(target.target_chapter, chapter_filter)
            and (
                target.target_paragraph is not None
                or bool(target.target_item)
                or bool(target.target_special)
                or not op.numbered_table_targets
            )
        ):
            return True
    return False


def _append_unique_op(
    ops: list[AmendmentOp],
    *,
    op_id: str,
    op_type: str,
    section: str,
    moment: int | None = None,
    item: str | None = None,
    chapter: str | None = None,
    numbered_table_targets: tuple[str, ...] = (),
    index: _MixedExplicitOpIndex | None = None,
) -> None:
    chapter_filter: str | None | object = chapter if chapter is not None else _ANY_CHAPTER
    if index is not None:
        already_present = index.has_exact(
            op_type=op_type,
            section=section,
            moment=moment or 0,
            item=item,
            chapter=chapter_filter,
        )
    else:
        already_present = _has_op(
            ops,
            op_type=op_type,
            section=section,
            moment=moment or 0,
            item=item,
            chapter=chapter_filter,
        )
    if already_present:
        return
    if index is not None:
        whole_section_present = index.has_whole(
            op_type=op_type,
            section=section,
            chapter=chapter_filter,
        )
    else:
        whole_section_present = False
        if moment is None:
            for op in ops:
                target = _supplement_target_view(op)
                if (
                    op.op_type == op_type
                    and target.target_unit_kind == "section"
                    and target.target_section == section
                    and _chapter_matches(target.target_chapter, chapter_filter)
                    and target.target_paragraph is None
                    and not target.target_item
                    and not target.target_special
                ):
                    whole_section_present = True
                    break
    if moment is None and whole_section_present:
        return
    op = AmendmentOp(
        op_id=op_id,
        op_type=OpType(op_type),
        **fi_section_target(
            section,
            chapter=chapter,
            subsection=moment,
            item=item,
        ),
        numbered_table_targets=numbered_table_targets,
        extraction_provenance_tags=(_MIXED_EXPLICIT_TARGET_TAG,),
        scope_provenance_tags=_scope_tags_for_chapter(chapter),
        scope_confidence=ScopeConfidence(
            tag="target_scope_from_mixed_explicit_clause",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter=chapter,
        ),
        witness_rule_id=_MIXED_EXPLICIT_TARGET_RULE_ID,
    )
    ops.append(op)
    if index is not None:
        index.add(op)


def _parse_item_replace_clauses(johto: str) -> tuple[ItemReplaceClause, ...]:
    clauses: list[ItemReplaceClause] = []
    for match in _ITEM_REPLACE_RE.finditer(johto or ""):
        section = _norm_num_token(match.group("section"))
        item_label = _norm_num_token(match.group("item"))
        if not section or not item_label:
            continue
        clauses.append(
            ItemReplaceClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                item_label=item_label,
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


def _parse_bare_section_replace_clauses(johto: str) -> tuple[BareSectionReplaceClause, ...]:
    muutetaan_match = re.search(r"\bmuutetaan\b", johto or "", flags=re.I)
    if muutetaan_match is None:
        return ()
    muutetaan_segment = (johto or "")[muutetaan_match.end() :]
    stop_matches = [
        match.start()
        for match in re.finditer(
            r"\b(?:lisätään|kumotaan|seuraavasti)\b",
            muutetaan_segment,
            flags=re.I,
        )
    ]
    if stop_matches:
        muutetaan_segment = muutetaan_segment[: min(stop_matches)]
    clauses: list[BareSectionReplaceClause] = []
    seen: set[tuple[str | None, str]] = set()

    def append_clause(section: str, chapter: str | None, raw_text: str) -> None:
        key = (chapter, section)
        if not section or key in seen:
            return
        seen.add(key)
        clauses.append(
            BareSectionReplaceClause(
                section=section,
                chapter=chapter,
                raw_text=raw_text,
            )
        )

    for match in _BARE_SECTION_LIST_RE.finditer(muutetaan_segment):
        prefix = " ".join(muutetaan_segment[: match.start()].split())
        if _CHAPTER_HEADING_PAIR_PREFIX_RE.search(prefix):
            continue
        for section in _parse_bare_section_list_run(match.group("run")):
            append_clause(section, None, match.group(0))

    for match in _BARE_REPLACE_SECTION_RE.finditer(muutetaan_segment):
        prefix = " ".join(muutetaan_segment[: match.start()].split())
        if _CHAPTER_HEADING_PAIR_PREFIX_RE.search(prefix):
            continue
        section = _norm_num_token(match.group("section"))
        chapter = _match_chapter(match)
        append_clause(section, chapter, match.group(0))
    return tuple(clauses)


def _parse_bare_section_list_run(run: str) -> tuple[str, ...]:
    """Expand a terminal-section-sign list such as ``6-9, 11 ja 12 §``."""
    labels: list[str] = []
    for raw_part in _SECTION_LIST_SPLIT_RE.split(run or ""):
        part = raw_part.strip()
        if not part:
            continue
        range_match = _SECTION_RANGE_RE.fullmatch(part)
        if range_match is not None:
            expanded = expand_johto_section_label_range(
                range_match.group("start"),
                range_match.group("end"),
            )
        else:
            expanded = (_norm_num_token(part),)
        for label in expanded:
            if label and label not in labels:
                labels.append(label)
    return tuple(labels)


def _parse_moment_replace_clauses(johto: str) -> tuple[MomentTargetClause, ...]:
    clauses: list[MomentTargetClause] = []
    muutetaan_match = re.search(r"\bmuutetaan\b", johto or "", flags=re.I)
    if muutetaan_match is None:
        return ()
    muutetaan_segment = (johto or "")[muutetaan_match.end() :]
    stop_matches = [
        match.start()
        for match in re.finditer(
            r"\b(?:lisätään|kumotaan|seuraavasti)\b",
            muutetaan_segment,
            flags=re.I,
        )
    ]
    if stop_matches:
        muutetaan_segment = muutetaan_segment[: min(stop_matches)]
    for match in _MOMENT_REPLACE_RE.finditer(muutetaan_segment):
        section = _norm_num_token(match.group("section"))
        if not section:
            continue
        clauses.append(
            MomentTargetClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                op_type=OpType.REPLACE,
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


def _parse_table_and_moment_replace_clauses(johto: str) -> tuple[MomentTargetClause, ...]:
    clauses: list[MomentTargetClause] = []
    table_targets_by_section = _numbered_table_targets_by_section(johto)
    for match in _TABLE_AND_MOMENT_RE.finditer(johto or ""):
        section = _norm_num_token(match.group("section"))
        if not section:
            continue
        clauses.append(
            MomentTargetClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                op_type=OpType.REPLACE,
                raw_text=match.group(0),
                table_labels=(
                    table_targets_by_section[section]
                    if section in table_targets_by_section
                    else ()
                ),
            )
        )
    return tuple(clauses)


def _parse_moment_insert_clauses(johto: str) -> tuple[MomentTargetClause, ...]:
    lisataan_segment = ""
    parts = re.split(r"\blisätään\b", johto or "", maxsplit=1, flags=re.I)
    if len(parts) == 2:
        lisataan_segment = parts[1]
    clauses: list[MomentTargetClause] = []
    for match in _INSERT_MOMENT_RE.finditer(lisataan_segment):
        section = _norm_num_token(match.group("section"))
        if not section:
            continue
        clauses.append(
            MomentTargetClause(
                section=section,
                chapter=_match_chapter(match),
                moment=int(match.group("moment")),
                op_type=OpType.INSERT,
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


def _supplement_mixed_explicit_clause_ops(
    ops: list[AmendmentOp],
    johto: str,
) -> list[AmendmentOp]:
    """Recover explicit targets skipped by long mixed ``muutetaan`` lists."""
    item_clauses = _parse_item_replace_clauses(johto)
    bare_sections = _parse_bare_section_replace_clauses(johto)
    moment_clauses = (
        *_parse_moment_replace_clauses(johto),
        *_parse_table_and_moment_replace_clauses(johto),
        *_parse_moment_insert_clauses(johto),
    )
    if not item_clauses and not bare_sections and not moment_clauses:
        return ops

    supplemented = list(ops)
    index = _MixedExplicitOpIndex.from_ops(supplemented)
    table_targets_by_section = _numbered_table_targets_by_section(johto)
    for idx, clause in enumerate(item_clauses):
        _append_unique_op(
            supplemented,
            op_id=f"mixed_item_replace_{idx}_{clause.section}_{clause.moment}_{clause.item_label}",
            op_type=OpType.REPLACE,
            section=clause.section,
            chapter=clause.chapter,
            moment=clause.moment,
            item=clause.item_label,
            index=index,
        )
    for idx, clause in enumerate(moment_clauses):
        if clause.op_type == "REPLACE" and _blocks_moment_supplement(
            ops,
            section=clause.section,
            chapter=clause.chapter,
        ):
            continue
        _append_unique_op(
            supplemented,
            op_id=f"mixed_moment_{clause.op_type.lower()}_{idx}_{clause.section}_{clause.moment}",
            op_type=clause.op_type,
            section=clause.section,
            chapter=clause.chapter,
            moment=clause.moment,
            numbered_table_targets=clause.table_labels or (table_targets_by_section[clause.section] if clause.section in table_targets_by_section else ()),
            index=index,
        )
    for idx, clause in enumerate(bare_sections):
        _append_unique_op(
            supplemented,
            op_id=f"mixed_bare_section_replace_{idx}_{clause.section}",
            op_type=OpType.REPLACE,
            section=clause.section,
            chapter=clause.chapter,
            index=index,
        )
    return supplemented


def _supplement_item_and_moment_clause_ops(
    ops: list[AmendmentOp],
    johto: str,
) -> list[AmendmentOp]:
    """Recover explicit item and sparse moment targets flattened by PEG."""
    replace_clauses = _parse_item_and_moment_replace_clauses(johto)
    insert_clauses = _parse_item_insert_clauses(johto)
    if not replace_clauses and not insert_clauses:
        return ops

    supplemented = list(ops)
    for clause_index, clause in enumerate(replace_clauses):
        for item_label in clause.item_labels:
            if _has_op(
                supplemented,
                op_type=OpType.REPLACE,
                section=clause.section,
                moment=clause.moment,
                item=item_label,
                chapter=clause.chapter if clause.chapter is not None else _ANY_CHAPTER,
            ):
                continue
            supplemented.append(
                AmendmentOp(
                    op_id=f"item_and_moment_replace_item_{clause_index}_{item_label}",
                    op_type=OpType.REPLACE,
                    **fi_section_target(
                        clause.section,
                        chapter=clause.chapter,
                        subsection=clause.moment,
                        item=item_label,
                    ),
                    extraction_provenance_tags=(_ITEM_AND_MOMENT_TARGET_TAG,),
                    scope_provenance_tags=_scope_tags_for_chapter(clause.chapter),
                    witness_rule_id=_ITEM_AND_MOMENT_TARGET_RULE_ID,
                )
            )
        if not _has_op(
            supplemented,
            op_type=OpType.REPLACE,
            section=clause.section,
            moment=clause.extra_moment,
            item=None,
            chapter=clause.chapter if clause.chapter is not None else _ANY_CHAPTER,
        ):
            supplemented.append(
                AmendmentOp(
                    op_id=f"item_and_moment_replace_moment_{clause_index}_{clause.extra_moment}",
                    op_type=OpType.REPLACE,
                    **fi_section_target(
                        clause.section,
                        chapter=clause.chapter,
                        subsection=clause.extra_moment,
                    ),
                    extraction_provenance_tags=(_ITEM_AND_MOMENT_TARGET_TAG,),
                    scope_provenance_tags=_scope_tags_for_chapter(clause.chapter),
                    witness_rule_id=_ITEM_AND_MOMENT_TARGET_RULE_ID,
                )
            )

    for clause_index, clause in enumerate(insert_clauses):
        if _has_op(
            supplemented,
            op_type=OpType.INSERT,
            section=clause.section,
            moment=clause.moment,
            item=clause.item_label,
            chapter=clause.chapter if clause.chapter is not None else _ANY_CHAPTER,
        ):
            continue
        converted = False
        for pos, op in enumerate(supplemented):
            target = _supplement_target_view(op)
            if (
                op.op_type == OpType.INSERT
                and target.target_unit_kind == "section"
                and (not target.target_section or target.target_section == clause.section)
                and (
                    clause.chapter is None
                    or not target.target_chapter
                    or target.target_chapter == clause.chapter
                )
                and target.target_paragraph == clause.moment
                and not target.target_item
                and not target.target_special
            ):
                supplemented[pos] = dc_replace(
                    op,
                    **replace_target(
                        op,
                        target_section=clause.section,
                        target_chapter=clause.chapter or target.target_chapter,
                        target_item=clause.item_label,
                    ),
                    lo=(
                        _lo_with_path_update(
                            op.lo,
                            chapter=clause.chapter or target.target_chapter,
                            section=clause.section,
                            subsection=str(clause.moment),
                            item=clause.item_label,
                        )
                        if op.lo is not None
                        else op.lo
                    ),
                    extraction_provenance_tags=tuple(
                        dict.fromkeys((*op.extraction_provenance_tags, _ITEM_AND_MOMENT_TARGET_TAG))
                    ),
                    scope_provenance_tags=tuple(
                        dict.fromkeys((*op.scope_provenance_tags, *_scope_tags_for_chapter(clause.chapter)))
                    ),
                    witness_rule_id=op.witness_rule_id or _ITEM_AND_MOMENT_TARGET_RULE_ID,
                )
                converted = True
                break
        if converted:
            continue
        supplemented.append(
            AmendmentOp(
                op_id=f"item_and_moment_insert_item_{clause_index}_{clause.item_label}",
                op_type=OpType.INSERT,
                **fi_section_target(
                    clause.section,
                    chapter=clause.chapter,
                    subsection=clause.moment,
                    item=clause.item_label,
                ),
                extraction_provenance_tags=(_ITEM_AND_MOMENT_TARGET_TAG,),
                scope_provenance_tags=_scope_tags_for_chapter(clause.chapter),
                witness_rule_id=_ITEM_AND_MOMENT_TARGET_RULE_ID,
            )
        )
    return supplemented


def _parse_sparse_osalta_row_omission_clauses(johto: str) -> tuple[SparseOsaltaRowOmissionClause, ...]:
    """Parse office-branch ``osalta`` clauses that publish omission excerpts."""
    text = re.sub(r"\s+", " ", johto or "").strip()
    lowered = text.lower()
    if (
        "osalta" not in lowered
        or "sivutoimiston" not in lowered
        or "oikeusaputoimiston" not in lowered
        or "seuraavasti" not in lowered
    ):
        return ()

    clauses: list[SparseOsaltaRowOmissionClause] = []
    for match in _SPARSE_OSALTA_ROW_OMISSION_RE.finditer(text):
        section = re.sub(r"\s+", "", match.group("section")).lower()
        row_target = match.group("row").strip()
        if not section or not row_target:
            continue
        clauses.append(
            SparseOsaltaRowOmissionClause(
                section=section,
                row_target=row_target,
                raw_text=match.group(0),
            )
        )
    return tuple(clauses)


def _sparse_osalta_recovery_finding(
    clause: SparseOsaltaRowOmissionClause,
    *,
    amendment_id: str,
) -> Finding:
    return Finding(
        kind="ELAB.SPARSE_PARTIAL_SCOPE_ROW_OMISSION_REPEAL",
        role="observation",
        stage="frontend_extraction",
        source_statute=amendment_id,
        blocking=False,
        detail={
            "kind": "ELAB.SPARSE_PARTIAL_SCOPE_ROW_OMISSION_REPEAL",
            "rule_id": _SPARSE_OSALTA_ROW_OMISSION_RULE_ID,
            "source_statute": amendment_id,
            "source_verb": "muutetaan",
            "lowered_action": "REPEAL",
            "target_unit_kind": "paragraph_row",
            "target_section": clause.section,
            "named_row_targets": (clause.row_target,),
            "raw_text": clause.raw_text,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.RECORD,
        },
    )


def _supplement_sparse_osalta_row_omission_repeals(
    ops: list[AmendmentOp],
    johto: str,
    *,
    amendment_id: str = "",
) -> tuple[list[AmendmentOp], tuple[Finding, ...]]:
    """Add witnessed row-level repeals for sparse office-branch omissions."""
    clauses = _parse_sparse_osalta_row_omission_clauses(johto)
    if not clauses:
        return ops, ()

    supplemented = list(ops)
    findings: list[Finding] = []
    for idx, clause in enumerate(clauses):
        duplicate = False
        for op in supplemented:
            target = _supplement_target_view(op)
            if (
                op.op_type == OpType.REPEAL
                and target.target_unit_kind == "section"
                and target.target_section == clause.section
                and tuple(op.named_row_targets) == (clause.row_target,)
            ):
                duplicate = True
                break
        if duplicate:
            continue
        supplemented_op = AmendmentOp(
            op_id=f"sparse_osalta_row_omission_repeal_{idx}",
            op_type=OpType.REPEAL,
            **fi_section_target(clause.section),
            named_row_targets=(clause.row_target,),
            extraction_provenance_tags=(_SPARSE_OSALTA_ROW_OMISSION_TAG,),
            witness_rule_id=_SPARSE_OSALTA_ROW_OMISSION_RULE_ID,
        )
        supplemented_op.lo = LegalOperation(
            op_id=supplemented_op.op_id,
            sequence=idx,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=(("section", clause.section),)),
            source=OperationSource(
                statute_id=amendment_id,
                raw_text=clause.raw_text,
            ),
            witness_rule_id=_SPARSE_OSALTA_ROW_OMISSION_RULE_ID,
            parse_witness=ParseWitness(
                rule_id=_SPARSE_OSALTA_ROW_OMISSION_RULE_ID,
            ),
        )
        supplemented.append(supplemented_op)
        findings.append(_sparse_osalta_recovery_finding(clause, amendment_id=amendment_id))
    return supplemented, tuple(findings)
