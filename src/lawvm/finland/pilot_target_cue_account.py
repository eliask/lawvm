"""Minimal source-coordinate account for the pinned FI ``2000/1021`` pilot.

This evidence-only sidecar banks one fact: every character and canonical lexer
token in the exact 227-codepoint source occurrence has an original-source
coordinate, and the observed token ledger reconciles with a literal pinned
machine manifest. It does not parse targets or operations, prove the candidate
population complete, authorize replay, or replace the canonical FI clause
parser.

Scaffold lifecycle (AGENTS.md §2.6a): bank the exact span/cue ledger and its
production-path falsifiers; stop before generic ontology or public schema; once
the canonical lexer emits original-coordinate traces, replace this adapter and
retain only its fixture and full-path regressions.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias, cast

from lxml import etree

from lawvm.core.promotion_chain_carriers.hashing import content_address
from lawvm.core.text_instruction_scope import SourceUnitCharSpan, canonical_text_hash
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_AMENDING_WORK_ID,
    FI_PILOT_STRUCTURAL_LOCATOR,
    FI_PILOT_SUBSTITUTIONS_TEXT_HASH,
    FI_PILOT_XML_ROOT,
    FiPilotOccurrenceRejection,
    FiPilotOccurrenceScope,
)

_MAX_DIAGNOSTIC = 400
_SPAN_DOMAIN = "lawvm.fi.pilot_cue.span.v2"
_CUE_DOMAIN = "lawvm.fi.pilot_cue.row.v2"
_RESIDUAL_DOMAIN = "lawvm.fi.pilot_cue.residual.v2"
_ACCOUNT_DOMAIN = "lawvm.fi.pilot_cue.account.v2"

FI_PILOT_CUE_DECLARATION_RULE_ID = "fi_2000_1021_pinned_machine_cue_manifest"
FI_PILOT_CUE_OBSERVER_RULE_ID = "fi_canonical_lexer_pinned_source_crosswalk"
FI_PILOT_CUE_TAXONOMY_VERSION = "v2-pinned"
FI_PILOT_HUMAN_ATTESTATION_MISSING = (
    "fi_pilot_human_target_cue_attestation_missing"
)
FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED = (
    "fi_candidate_population_completeness_unproved"
)


class FiPilotCueAccountError(ValueError):
    """The pinned cue account is malformed or internally inconsistent."""


class FiPilotSpanKind(StrEnum):
    LEXICAL = "lexical"
    WHITESPACE = "whitespace"


class FiPilotCueFamily(StrEnum):
    """Closed surface taxonomy for this exact witness; never legal authority."""

    ACTION_SURFACE = "action_surface"
    NUMERAL_SURFACE = "numeral_surface"
    DOCUMENT_CITATION_SURFACE = "document_citation_surface"
    DOCUMENT_KIND_SURFACE = "document_kind_surface"
    STRUCTURAL_MARKER_SURFACE = "structural_marker_surface"
    SUBPROVISION_MARKER_SURFACE = "subprovision_marker_surface"
    COORDINATOR_SURFACE = "coordinator_surface"
    RANGE_SEPARATOR_SURFACE = "range_separator_surface"
    CLAUSE_TERMINATOR_SURFACE = "clause_terminator_surface"
    CONTEXT_SURFACE = "context_surface"


@dataclass(frozen=True, slots=True)
class FiPilotSourceSpanRow:
    origin: str
    span: SourceUnitCharSpan
    text: str
    kind: FiPilotSpanKind
    row_id: str = field(init=False)

    def __post_init__(self) -> None:
        _required(self.origin, "origin")
        if type(self.span) is not SourceUnitCharSpan:
            raise FiPilotCueAccountError("span row requires exact SourceUnitCharSpan")
        if type(self.text) is not str or not self.text:
            raise FiPilotCueAccountError("span row text must be exact non-empty text")
        if len(self.text) != self.span.end - self.span.start:
            raise FiPilotCueAccountError("span row length differs from its coordinates")
        if type(self.kind) is not FiPilotSpanKind:
            raise FiPilotCueAccountError("span row kind is unregistered")
        if (self.kind is FiPilotSpanKind.WHITESPACE) != self.text.isspace():
            raise FiPilotCueAccountError("span row kind disagrees with its text")
        object.__setattr__(self, "row_id", self.recompute_id())

    def recompute_id(self) -> str:
        return content_address(
            _SPAN_DOMAIN,
            {
                "origin": self.origin,
                "span": self.span.to_canonical_dict(),
                "text": self.text,
                "kind": self.kind.value,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotCueRow:
    source_span: SourceUnitCharSpan
    normalized_span: SourceUnitCharSpan
    surface: str
    normalized_surface: str
    lexical_category: str
    lemma: str
    gram_case: str
    semantic_code: str
    family: FiPilotCueFamily
    cue_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source_span) is not SourceUnitCharSpan or type(
            self.normalized_span
        ) is not SourceUnitCharSpan:
            raise FiPilotCueAccountError("cue spans require exact SourceUnitCharSpan")
        for name in ("surface", "normalized_surface", "lexical_category", "lemma"):
            _required(getattr(self, name), name)
        for name in ("gram_case", "semantic_code"):
            if type(getattr(self, name)) is not str:
                raise FiPilotCueAccountError(f"{name} must be exact text")
        if type(self.family) is not FiPilotCueFamily:
            raise FiPilotCueAccountError("cue family is unregistered")
        object.__setattr__(self, "cue_id", self.recompute_id())

    def recompute_id(self) -> str:
        return _cue_id(
            self.source_span.start,
            self.source_span.end,
            self.normalized_span.start,
            self.normalized_span.end,
            self.surface,
            self.normalized_surface,
            self.lexical_category,
            self.lemma,
            self.gram_case,
            self.semantic_code,
            self.family,
        )


@dataclass(frozen=True, slots=True)
class FiPilotCueResidual:
    code: str
    subject_id: str
    reason: str
    source_snippet: str
    residual_id: str = field(init=False)

    blocking: ClassVar[bool] = True

    def __post_init__(self) -> None:
        for name in ("code", "subject_id", "reason"):
            _required(getattr(self, name), name)
        if type(self.source_snippet) is not str or len(self.source_snippet) > _MAX_DIAGNOSTIC:
            raise FiPilotCueAccountError("residual snippet must be bounded exact text")
        object.__setattr__(self, "residual_id", self.recompute_id())

    def recompute_id(self) -> str:
        return content_address(
            _RESIDUAL_DOMAIN,
            {
                "code": self.code,
                "subject_id": self.subject_id,
                "reason": self.reason,
                "source_snippet": self.source_snippet,
                "blocking": True,
            },
        )


@dataclass(frozen=True, slots=True)
class FiPilotCueAccountRejection:
    code: str
    source_ref: str
    source_root: str
    message: str
    source_snippet: str

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("code", "source_ref", "source_root", "message"):
            _required(getattr(self, name), name)
        if type(self.source_snippet) is not str or len(self.source_snippet) > _MAX_DIAGNOSTIC:
            raise FiPilotCueAccountError("rejection snippet must be bounded exact text")


@dataclass(frozen=True, slots=True)
class FiPilotMachineCueAccount:
    source_scope_id: str
    source_unit_id: str
    source_root: str
    source_text: str
    source_text_hash: str
    spans: tuple[FiPilotSourceSpanRow, ...]
    cues: tuple[FiPilotCueRow, ...]
    residuals: tuple[FiPilotCueResidual, ...]
    declared_cue_ids: tuple[str, ...] = field(init=False)
    shortfall_cue_ids: tuple[str, ...] = field(init=False)
    surplus_cue_ids: tuple[str, ...] = field(init=False)
    family_counts: tuple[tuple[str, int], ...] = field(init=False)
    issues: tuple[str, ...] = field(init=False)
    cue_account_root: str = field(init=False)

    declaration_rule_id: ClassVar[str] = FI_PILOT_CUE_DECLARATION_RULE_ID
    observer_rule_id: ClassVar[str] = FI_PILOT_CUE_OBSERVER_RULE_ID
    taxonomy_version: ClassVar[str] = FI_PILOT_CUE_TAXONOMY_VERSION
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    effect_execution_authorization: ClassVar[bool] = False
    proves_candidate_population_complete: ClassVar[bool] = False
    reliance_denominator_eligible: ClassVar[bool] = False

    def __post_init__(self) -> None:
        evaluation = _evaluate(self)
        object.__setattr__(self, "spans", evaluation.spans)
        object.__setattr__(self, "cues", evaluation.cues)
        object.__setattr__(self, "residuals", evaluation.residuals)
        object.__setattr__(self, "declared_cue_ids", evaluation.declared_cue_ids)
        object.__setattr__(self, "shortfall_cue_ids", evaluation.shortfall_cue_ids)
        object.__setattr__(self, "surplus_cue_ids", evaluation.surplus_cue_ids)
        object.__setattr__(self, "family_counts", evaluation.family_counts)
        object.__setattr__(self, "issues", evaluation.issues)
        object.__setattr__(self, "cue_account_root", evaluation.account_root)

    @property
    def supplied_machine_cue_inventory_reconciled(self) -> bool:
        try:
            evaluation = _evaluate(self)
        except (FiPilotCueAccountError, TypeError, ValueError):
            return False
        return (
            not evaluation.issues
            and not evaluation.shortfall_cue_ids
            and not evaluation.surplus_cue_ids
            and self.cue_account_root == evaluation.account_root
            and self.declared_cue_ids == evaluation.declared_cue_ids
            and self.shortfall_cue_ids == evaluation.shortfall_cue_ids
            and self.surplus_cue_ids == evaluation.surplus_cue_ids
            and self.family_counts == evaluation.family_counts
            and self.issues == evaluation.issues
        )

    def recompute_account_root(self) -> str:
        return _evaluate(self).account_root


FiPilotCueAccountResult: TypeAlias = FiPilotMachineCueAccount | FiPilotCueAccountRejection


@dataclass(frozen=True, slots=True)
class _CueEvaluation:
    spans: tuple[FiPilotSourceSpanRow, ...]
    cues: tuple[FiPilotCueRow, ...]
    residuals: tuple[FiPilotCueResidual, ...]
    declared_cue_ids: tuple[str, ...]
    shortfall_cue_ids: tuple[str, ...]
    surplus_cue_ids: tuple[str, ...]
    family_counts: tuple[tuple[str, int], ...]
    issues: tuple[str, ...]
    account_root: str


def build_fi_2000_1021_machine_cue_account(
    xml_bytes: bytes,
    occurrence_result: FiPilotOccurrenceScope | FiPilotOccurrenceRejection,
) -> FiPilotCueAccountResult:
    """Build the minimal inert ledger behind the verified occurrence boundary."""

    if type(xml_bytes) is not bytes:
        raise TypeError("xml_bytes must be exactly bytes")
    supplied_root = f"sha256:{hashlib.sha256(xml_bytes).hexdigest()}"
    if type(occurrence_result) is not FiPilotOccurrenceScope:
        return _rejection(
            "fi_pilot_cue_occurrence_unavailable",
            "cue account requires a reconciled exact pilot occurrence",
            occurrence_result.source_snippet
            if type(occurrence_result) is FiPilotOccurrenceRejection
            else type(occurrence_result).__name__,
            supplied_root,
        )
    if not occurrence_result.supplied_occurrence_account_reconciled:
        return _rejection(
            "fi_pilot_cue_occurrence_unreconciled",
            "supplied occurrence failed live reconciliation",
            occurrence_result.source_unit.canonical_text,
            supplied_root,
        )
    if supplied_root != occurrence_result.extraction.raw_xml_root:
        return _rejection(
            "fi_pilot_cue_xml_occurrence_root_mismatch",
            "cue XML bytes differ from the manifestation owned by the occurrence",
            xml_bytes.decode("utf-8", errors="replace"),
            supplied_root,
        )
    if supplied_root != FI_PILOT_XML_ROOT:
        return _rejection(
            "fi_pilot_cue_source_root_mismatch",
            "cue account is pinned to the exact 2000/1021 XML manifestation",
            occurrence_result.source_unit.canonical_text,
            supplied_root,
        )
    source_text = occurrence_result.source_unit.canonical_text
    if canonical_text_hash(source_text) != FI_PILOT_SUBSTITUTIONS_TEXT_HASH:
        return _rejection(
            "fi_pilot_cue_source_text_mismatch",
            "cue account is pinned to the exact source-unit quote",
            source_text,
            supplied_root,
        )
    try:
        fragments = _extract_xml_fragments(xml_bytes)
        if "".join(text for _, text in fragments) != source_text:
            raise FiPilotCueAccountError(
                "XML fragment projection differs from the occurrence source text"
            )
        spans = _span_rows(fragments)
        cues = _observe_pinned_cues(source_text)
        residuals = (
            FiPilotCueResidual(
                code=FI_PILOT_HUMAN_ATTESTATION_MISSING,
                subject_id=occurrence_result.occurrence_account_root,
                reason="machine cue reconciliation is not independent target attestation",
                source_snippet=source_text[:_MAX_DIAGNOSTIC],
            ),
            FiPilotCueResidual(
                code=FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED,
                subject_id=occurrence_result.occurrence_account_root,
                reason=(
                    "cue evidence does not close payload, time, extent, branch, or "
                    "operation-materiality alternatives"
                ),
                source_snippet=source_text[:_MAX_DIAGNOSTIC],
            ),
        )
        return FiPilotMachineCueAccount(
            source_scope_id=occurrence_result.occurrence_account_root,
            source_unit_id=occurrence_result.source_unit.source_unit_id,
            source_root=supplied_root,
            source_text=source_text,
            source_text_hash=canonical_text_hash(source_text),
            spans=spans,
            cues=cues,
            residuals=residuals,
        )
    except (FiPilotCueAccountError, etree.XMLSyntaxError) as exc:
        return _rejection(
            "fi_pilot_cue_account_build_failed",
            str(exc),
            source_text,
            supplied_root,
        )


def _observe_pinned_cues(source_text: str) -> tuple[FiPilotCueRow, ...]:
    if canonical_text_hash(source_text) != FI_PILOT_SUBSTITUTIONS_TEXT_HASH:
        raise FiPilotCueAccountError(
            "source-coordinate observer accepts only the pinned source text"
        )
    normalized, crosswalk = _whitespace_crosswalk(source_text)
    rows: list[FiPilotCueRow] = []
    for index, token in enumerate(tokenize(source_text)):
        if type(token.char_start) is not int or type(token.char_end) is not int:
            raise FiPilotCueAccountError(f"lexer token {index} has untyped offsets")
        if not (0 <= token.char_start < token.char_end <= len(normalized)):
            raise FiPilotCueAccountError(f"lexer token {index} is outside normalized text")
        raw_start = crosswalk[token.char_start][0]
        raw_end = crosswalk[token.char_end - 1][1]
        normalized_surface = normalized[token.char_start : token.char_end]
        surface = source_text[raw_start:raw_end]
        if " ".join(surface.split()) != normalized_surface:
            raise FiPilotCueAccountError(
                f"lexer token {index} does not round-trip through source coordinates"
            )
        rows.append(
            FiPilotCueRow(
                source_span=SourceUnitCharSpan(raw_start, raw_end),
                normalized_span=SourceUnitCharSpan(token.char_start, token.char_end),
                surface=surface,
                normalized_surface=normalized_surface,
                lexical_category=token.cat,
                lemma=token.lemma,
                gram_case=token.case,
                semantic_code=token.verb_code.value if token.verb_code is not None else "",
                family=_cue_family(token.cat),
            )
        )
    return tuple(rows)


def _extract_xml_fragments(xml_bytes: bytes) -> tuple[tuple[str, str], ...]:
    tree = parse_corpus_xml(xml_bytes)
    selected = cast(list[etree._Element], tree.xpath(FI_PILOT_STRUCTURAL_LOCATOR))
    if len(selected) != 1 or type(selected[0]) is not etree._Element:
        raise FiPilotCueAccountError("pinned substitutions block cardinality changed")
    block = selected[0]
    if len(block) != 2:
        raise FiPilotCueAccountError("pinned substitutions child inventory changed")
    italic, affected = block[0], block[1]
    if etree.QName(italic).localname != "i" or etree.QName(affected).localname != "affectedDocument":
        raise FiPilotCueAccountError("pinned substitutions child kinds changed")
    fragments = (
        ("block.text", block.text or ""),
        ("i[0].text", italic.text or ""),
        ("i[0].tail", italic.tail or ""),
        ("affectedDocument[1].text", affected.text or ""),
        ("affectedDocument[1].tail", affected.tail or ""),
    )
    if any(not text for _, text in fragments):
        raise FiPilotCueAccountError("pinned XML text fragment is empty")
    return fragments


def _span_rows(fragments: tuple[tuple[str, str], ...]) -> tuple[FiPilotSourceSpanRow, ...]:
    rows: list[FiPilotSourceSpanRow] = []
    offset = 0
    for origin, text in fragments:
        local = 0
        while local < len(text):
            whitespace = text[local].isspace()
            end = local + 1
            while end < len(text) and text[end].isspace() == whitespace:
                end += 1
            surface = text[local:end]
            rows.append(
                FiPilotSourceSpanRow(
                    origin=origin,
                    span=SourceUnitCharSpan(offset + local, offset + end),
                    text=surface,
                    kind=(
                        FiPilotSpanKind.WHITESPACE
                        if whitespace
                        else FiPilotSpanKind.LEXICAL
                    ),
                )
            )
            local = end
        offset += len(text)
    return tuple(rows)


def _evaluate(account: FiPilotMachineCueAccount) -> _CueEvaluation:
    for name in ("source_scope_id", "source_unit_id", "source_root", "source_text"):
        _required(getattr(account, name), name)
    _hash(account.source_scope_id, "source_scope_id")
    _hash(account.source_root, "source_root")
    _hash(account.source_text_hash, "source_text_hash")
    if account.source_root != FI_PILOT_XML_ROOT:
        raise FiPilotCueAccountError("account source root differs from the pinned root")
    if account.source_text_hash != FI_PILOT_SUBSTITUTIONS_TEXT_HASH:
        raise FiPilotCueAccountError("account source text differs from the pinned text")
    if canonical_text_hash(account.source_text) != account.source_text_hash:
        raise FiPilotCueAccountError("source_text_hash is stale")

    spans = _fresh_spans(account.spans)
    cues = _fresh_cues(account.cues)
    residuals = _fresh_residuals(account.residuals)
    issues: list[str] = []

    cursor = 0
    for index, row in enumerate(spans):
        if row.span.start != cursor:
            issues.append(f"span_partition[{index}]_expected_{cursor}_got_{row.span.start}")
        if account.source_text[row.span.start : row.span.end] != row.text:
            issues.append(f"span_slice_mismatch:{row.row_id}")
        cursor = row.span.end
    if cursor != len(account.source_text):
        issues.append(f"span_partition_terminal_expected_{len(account.source_text)}_got_{cursor}")

    for row in cues:
        if account.source_text[row.source_span.start : row.source_span.end] != row.surface:
            issues.append(f"cue_slice_mismatch:{row.cue_id}")
    lexical_spans = Counter(
        (row.span.start, row.span.end, row.text)
        for row in spans
        if row.kind is FiPilotSpanKind.LEXICAL
    )
    cue_spans = Counter(
        (row.source_span.start, row.source_span.end, row.surface) for row in cues
    )
    if lexical_spans != cue_spans:
        issues.append("cue_span_ledger_differs_from_total_source_span_ledger")

    declared = tuple(sorted(_declared_cue_ids()))
    observed = tuple(sorted(row.cue_id for row in cues))
    declared_counts = Counter(declared)
    observed_counts = Counter(observed)
    shortfall: list[str] = []
    surplus: list[str] = []
    for cue_id in sorted(declared_counts.keys() | observed_counts.keys()):
        common = min(declared_counts[cue_id], observed_counts[cue_id])
        shortfall.extend([cue_id] * (declared_counts[cue_id] - common))
        surplus.extend([cue_id] * (observed_counts[cue_id] - common))

    mandatory = {
        FI_PILOT_HUMAN_ATTESTATION_MISSING,
        FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED,
    }
    if mandatory != {row.code for row in residuals if row.blocking}:
        raise FiPilotCueAccountError("mandatory blocking residual set changed")
    family_counts = tuple(
        (family.value, sum(row.family is family for row in cues))
        for family in FiPilotCueFamily
    )
    account_root = content_address(
        _ACCOUNT_DOMAIN,
        {
            "source_scope_id": account.source_scope_id,
            "source_unit_id": account.source_unit_id,
            "source_root": account.source_root,
            "source_text_hash": account.source_text_hash,
            "span_ids": [row.row_id for row in spans],
            "declared_cue_ids": list(declared),
            "observed_cue_ids": list(observed),
            "shortfall_cue_ids": shortfall,
            "surplus_cue_ids": surplus,
            "family_counts": family_counts,
            "residual_ids": [row.residual_id for row in residuals],
            "issues": issues,
            "declaration_rule_id": FI_PILOT_CUE_DECLARATION_RULE_ID,
            "observer_rule_id": FI_PILOT_CUE_OBSERVER_RULE_ID,
            "taxonomy_version": FI_PILOT_CUE_TAXONOMY_VERSION,
            "authority": {
                "authorizes_mutation": False,
                "grants_execution_permit": False,
                "effect_execution_authorization": False,
                "proves_candidate_population_complete": False,
                "reliance_denominator_eligible": False,
            },
        },
    )
    return _CueEvaluation(
        spans=spans,
        cues=cues,
        residuals=residuals,
        declared_cue_ids=declared,
        shortfall_cue_ids=tuple(shortfall),
        surplus_cue_ids=tuple(surplus),
        family_counts=family_counts,
        issues=tuple(issues),
        account_root=account_root,
    )


def _fresh_spans(
    values: tuple[FiPilotSourceSpanRow, ...],
) -> tuple[FiPilotSourceSpanRow, ...]:
    if type(values) is not tuple:
        raise FiPilotCueAccountError("spans must be exact tuple")
    rows: list[FiPilotSourceSpanRow] = []
    for value in values:
        if type(value) is not FiPilotSourceSpanRow:
            raise FiPilotCueAccountError("span ledger contains a non-exact row")
        fresh = FiPilotSourceSpanRow(value.origin, value.span, value.text, value.kind)
        if fresh.row_id != value.row_id:
            raise FiPilotCueAccountError("span row cached identity is stale")
        rows.append(fresh)
    return tuple(rows)


def _fresh_cues(values: tuple[FiPilotCueRow, ...]) -> tuple[FiPilotCueRow, ...]:
    if type(values) is not tuple:
        raise FiPilotCueAccountError("cues must be exact tuple")
    rows: list[FiPilotCueRow] = []
    for value in values:
        if type(value) is not FiPilotCueRow:
            raise FiPilotCueAccountError("cue ledger contains a non-exact row")
        fresh = FiPilotCueRow(
            value.source_span,
            value.normalized_span,
            value.surface,
            value.normalized_surface,
            value.lexical_category,
            value.lemma,
            value.gram_case,
            value.semantic_code,
            value.family,
        )
        if fresh.cue_id != value.cue_id:
            raise FiPilotCueAccountError("cue row cached identity is stale")
        rows.append(fresh)
    return tuple(rows)


def _fresh_residuals(
    values: tuple[FiPilotCueResidual, ...],
) -> tuple[FiPilotCueResidual, ...]:
    if type(values) is not tuple:
        raise FiPilotCueAccountError("residuals must be exact tuple")
    rows: list[FiPilotCueResidual] = []
    for value in values:
        if type(value) is not FiPilotCueResidual:
            raise FiPilotCueAccountError("residual ledger contains a non-exact row")
        fresh = FiPilotCueResidual(
            value.code,
            value.subject_id,
            value.reason,
            value.source_snippet,
        )
        if fresh.residual_id != value.residual_id:
            raise FiPilotCueAccountError("residual cached identity is stale")
        rows.append(fresh)
    return tuple(rows)


def _whitespace_crosswalk(source_text: str) -> tuple[str, tuple[tuple[int, int], ...]]:
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    index = 0
    pending: tuple[int, int] | None = None
    while index < len(source_text):
        if source_text[index].isspace():
            end = index + 1
            while end < len(source_text) and source_text[end].isspace():
                end += 1
            if chars:
                pending = (index, end)
            index = end
            continue
        if pending is not None:
            chars.append(" ")
            spans.append(pending)
            pending = None
        chars.append(source_text[index])
        spans.append((index, index + 1))
        index += 1
    return "".join(chars), tuple(spans)


def _cue_family(category: str) -> FiPilotCueFamily:
    mapping = {
        "VERB": FiPilotCueFamily.ACTION_SURFACE,
        "NUM": FiPilotCueFamily.NUMERAL_SURFACE,
        "CITE": FiPilotCueFamily.DOCUMENT_CITATION_SURFACE,
        "DOC": FiPilotCueFamily.DOCUMENT_KIND_SURFACE,
        "PYKALA": FiPilotCueFamily.STRUCTURAL_MARKER_SURFACE,
        "MOMENTTI": FiPilotCueFamily.SUBPROVISION_MARKER_SURFACE,
        "KOHTA": FiPilotCueFamily.SUBPROVISION_MARKER_SURFACE,
        "CONJ": FiPilotCueFamily.COORDINATOR_SURFACE,
        "SEKA": FiPilotCueFamily.COORDINATOR_SURFACE,
        "DASH": FiPilotCueFamily.RANGE_SEPARATOR_SURFACE,
        "END": FiPilotCueFamily.CLAUSE_TERMINATOR_SURFACE,
        "WORD": FiPilotCueFamily.CONTEXT_SURFACE,
        "PUNCT": FiPilotCueFamily.CONTEXT_SURFACE,
    }
    family = mapping.get(category)
    if family is None:
        raise FiPilotCueAccountError(
            f"unregistered pinned cue lexical category: {category}"
        )
    return family


_PINNED_CUE_MANIFEST: tuple[
    tuple[int, int, int, int, str, str, str, str, str, str, FiPilotCueFamily], ...
] = (
    (25, 34, 0, 9, "muutetaan", "muutetaan", "VERB", "muuttaa", "", "muuttaa", FiPilotCueFamily.ACTION_SURFACE),
    (60, 83, 10, 33, "Ratahallintokeskuksesta", "Ratahallintokeskuksesta", "WORD", "ratahallintokeskuksesta", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (84, 85, 34, 35, "3", "3", "NUM", "3", "", "", FiPilotCueFamily.NUMERAL_SURFACE),
    (86, 93, 36, 43, "päivänä", "päivänä", "WORD", "päivänä", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (94, 105, 44, 55, "maaliskuuta", "maaliskuuta", "WORD", "maaliskuuta", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (106, 110, 56, 60, "1995", "1995", "NUM", "1995", "", "", FiPilotCueFamily.NUMERAL_SURFACE),
    (111, 118, 61, 68, "annetun", "annetun", "WORD", "annetun", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (119, 128, 69, 78, "asetuksen", "asetuksen", "DOC", "asetus", "GEN", "muuttaa", FiPilotCueFamily.DOCUMENT_KIND_SURFACE),
    (129, 130, 79, 80, "(", "(", "PUNCT", "(", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (155, 163, 81, 89, "283/1995", "283/1995", "CITE", "283/1995", "", "", FiPilotCueFamily.DOCUMENT_CITATION_SURFACE),
    (188, 189, 90, 91, ")", ")", "PUNCT", ")", "", "", FiPilotCueFamily.CONTEXT_SURFACE),
    (190, 191, 92, 93, "2", "2", "NUM", "2", "", "", FiPilotCueFamily.NUMERAL_SURFACE),
    (192, 193, 94, 95, "§", "§", "PYKALA", "§", "NOM", "muuttaa", FiPilotCueFamily.STRUCTURAL_MARKER_SURFACE),
    (194, 206, 96, 108, "seuraavasti:", "seuraavasti:", "END", "seuraavasti", "", "muuttaa", FiPilotCueFamily.CLAUSE_TERMINATOR_SURFACE),
)


def _declared_cue_ids() -> tuple[str, ...]:
    return tuple(_cue_id(*row) for row in _PINNED_CUE_MANIFEST)


def _cue_id(
    source_start: int,
    source_end: int,
    normalized_start: int,
    normalized_end: int,
    surface: str,
    normalized_surface: str,
    category: str,
    lemma: str,
    gram_case: str,
    semantic_code: str,
    family: FiPilotCueFamily,
) -> str:
    return content_address(
        _CUE_DOMAIN,
        {
            "source_span": {"start": source_start, "end": source_end},
            "normalized_span": {"start": normalized_start, "end": normalized_end},
            "surface": surface,
            "normalized_surface": normalized_surface,
            "lexical_category": category,
            "lemma": lemma,
            "gram_case": gram_case,
            "semantic_code": semantic_code,
            "family": family.value,
        },
    )


def _required(value: object, name: str) -> str:
    if type(value) is not str or not value:
        raise FiPilotCueAccountError(f"{name} must be exact non-empty text")
    return value


def _hash(value: object, name: str) -> str:
    text = _required(value, name)
    if not text.startswith("sha256:") or len(text) != 71 or not all(
        char in "0123456789abcdef" for char in text[7:]
    ):
        raise FiPilotCueAccountError(f"{name} must be canonical sha256")
    return text


def _rejection(
    code: str,
    message: str,
    snippet: str,
    source_root: str,
) -> FiPilotCueAccountRejection:
    return FiPilotCueAccountRejection(
        code=code,
        source_ref=FI_PILOT_AMENDING_WORK_ID,
        source_root=source_root,
        message=message,
        source_snippet=snippet[:_MAX_DIAGNOSTIC],
    )


__all__ = [
    "FI_CANDIDATE_POPULATION_COMPLETENESS_UNPROVED",
    "FI_PILOT_HUMAN_ATTESTATION_MISSING",
    "FiPilotCueAccountError",
    "FiPilotCueAccountRejection",
    "FiPilotCueAccountResult",
    "FiPilotCueFamily",
    "FiPilotCueRow",
    "FiPilotMachineCueAccount",
    "FiPilotSourceSpanRow",
    "FiPilotSpanKind",
    "build_fi_2000_1021_machine_cue_account",
]
