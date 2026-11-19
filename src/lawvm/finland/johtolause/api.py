"""api — Canonical public API for the Finnish amendment clause parser.

This module owns:
  - parse_clause()      — canonical public API (structural + meta)
  - ClauseParseResult   — result type
  - derive_features()   — feature-tag derivation for curated test tracking

Authority path:
  tokens → surface_parse.parse() → SurfaceClause
    → surface_resolve.resolve_surface_clause() → ResolvedSurfaceClause
    → lower_clause_ast.lower_to_clause_ast() → ClauseAST

ParsedOps are derived from ClauseAST via clause_ast_to_legal_ops.
"""

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal, assert_never
from collections.abc import Sequence

from lawvm.core.frontend_contract import (
    DerivedCompatibilityArtifact,
    FrontendCapability,
    SurfaceParseResult,
)
from lawvm.core.frontend_phase_surface import (
    FrontendDiagnostic,
    FrontendPhaseRow,
    FrontendPhaseSurface,
    freeze_evidence_surface_detail,
    frontend_diagnostic_findings,
)
from lawvm.core.ir import LegalAddress
from lawvm.core.phase_result import Finding
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.token_tape import TokenLexeme, TokenTape
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.jolloin_pair import JolloinRenumberPair
from lawvm.finland.johtolause.types import ParsedOp
from lawvm.finland.johtolause.surface_model import (
    SurfaceTargetVersionBinding,
    TargetKind,
)
from lawvm.core.clause_ast import ClauseAST
from lawvm.core.semantic_types import FacetKind, LabelAction
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.finland.johtolause.totality import (
    PARSE_TOTALITY_OFF,
    ParseTotalityCoverageRow,
    ParseTotalityPolicy,
    ParseTotalityResidualKind,
    ParseTotalityResidualRow,
    evaluate_parse_totality,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorError,
    SourceExpressionDenominatorRecorder,
    SourceExpressionParseObserver,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
    SourceExpressionSourceHashBinding,
    check_source_expression_denominator,
)
from lawvm.finland.source_verb import SourceVerb
if TYPE_CHECKING:
    from lawvm.finland.johtolause.surface_model import (
        SurfaceClause as _SurfaceClauseType,
        SurfaceNode as _SurfaceNodeType,
    )
    from lawvm.finland.johtolause.surface_resolve import ResolvedSurfaceClause as _ResolvedSurfaceClauseType
    from lawvm.finland.parser_facade import GrammarDeclineEvidence
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulation,
        SourceExpressionPopulationRequest,
    )

FINLAND_JOHTOLAUSE_FRONTEND_ID = "finland.johtolause.parse_clause"
FINLAND_JOHTOLAUSE_FRONTEND_CAPABILITY = FrontendCapability(
    frontend_id=FINLAND_JOHTOLAUSE_FRONTEND_ID,
    jurisdiction="fi",
    scope="clause_compiler_spine",
    capability_status="reference_clause_compiler",
    has_token_tape=True,
    has_annotation_overlay=True,
    has_surface_clause=True,
    has_enriched_surface=True,
    has_resolved_surface=True,
    has_clause_ast=True,
    has_payload_surface=False,
    has_payload_elaboration=False,
    has_canonical_effects=False,
    has_replay_apply=False,
    has_materialization=False,
    has_agreement_surface=False,
    compatibility_outputs=("ParsedOp",),
    phase_names=(
        "tokenize",
        "scan_annotations",
        "surface_parse",
        "surface_enrichment",
        "surface_resolve",
        "clause_ast_lowering",
        "parsed_ops_compat",
        "parse_totality",
        "residual_collection",
    ),
    caveats=(
        "capability_is_scoped_to_clause_parsing_not_full_finland_replay",
        "parsed_ops_are_compatibility_output_not_primary_authority",
        "capability_declaration_does_not_authorize_replay",
    ),
)

_HISTORICAL_PASSIVE_REPLACE_RULE_ID = (
    "fi.johtolause.historical_passive_preverbal_replace.v1"
)
_MOMENTTI_LABEL_RE = compile_classifier_regex(
    r"^(?P<base>\d+)(?P<suffix>[a-z]*)$",
    classifier_id="fi.johtolause.momentti_label_split_re",
)


def _split_momentti_label(label: str) -> tuple[int, str]:
    """Split a canonical subsection label without discarding a letter suffix."""
    if not label:
        return 0, ""
    match = _MOMENTTI_LABEL_RE.fullmatch(label.lower())
    if match is None:
        raise ValueError(f"Unparseable canonical subsection label: {label!r}")
    return int(match.group("base")), match.group("suffix")


_TRANSPORT_GLUED_VERB_NUMERIC_TARGET_SPACE_RULE_ID = (
    "fi.johtolause.transport_glued_verb_numeric_target_space.v1"
)
_TRANSPORT_OCR_GLUED_LISATAAN_RULE_ID = (
    "fi.johtolause.transport_ocr_glued_lisataan.v1"
)
_TRANSPORT_DROPPED_PYKALA_BEFORE_BOUNDARY_RULE_ID = (
    "fi.johtolause.transport_dropped_pykala_before_boundary.v1"
)
_TRANSPORT_GLUED_STRUCTURAL_NOUN_NAIN_SPACE_RULE_ID = (
    "fi.johtolause.transport_glued_structural_noun_nain_space.v1"
)
_TRANSPORT_ROMAN_ONE_MOMENTTI_RULE_ID = (
    "fi.johtolause.transport_roman_one_momentti.v1"
)
_TRANSPORT_GLUED_SECTION_SUFFIX_CONJUNCTION_RULE_ID = (
    "fi.johtolause.transport_glued_section_suffix_conjunction.v1"
)
_TRANSPORT_GLUED_VERB_NUMERIC_TARGET_RE = re.compile(
    r"\b(?P<verb>kumotaan|muutetaan|lisätään|siirretään|korvataan)"
    r"(?P<label>\d{1,4}[a-z]?)"
    r"(?=\s*(?:§|luku\b|luvun\b|osa\b|osan\b))",
    re.I,
)
_TRANSPORT_OCR_GLUED_LISATAAN_RE = re.compile(r"\b1isätään\b", re.I)
_TRANSPORT_DROPPED_PYKALA_BEFORE_BOUNDARY_RE = re.compile(
    r"(?P<section_list>[^)]{1,120})"
    r"\)\s{1,12}"
    r"(?P<boundary>sekä|ja)\s+"
    r"(?=(?:1isätään|lisätään|muutetaan|kumotaan|siirretään|korvataan)\b)",
    re.I,
)
_TRANSPORT_GLUED_STRUCTURAL_NOUN_NAIN_RE = compile_classifier_regex(
    r"(?P<noun>\b(?:momentti|kohta|alakohta))(?P<boundary>näin\b)",
    re.I,
    classifier_id="fi.johtolause.transport_glued_structural_noun_nain_re",
    enable_prefilter=False,
)
_TRANSPORT_ROMAN_ONE_MOMENTTI_RE = compile_classifier_regex(
    r"(?P<prefix>§\s{0,4}:\s{0,4}n\s{1,8})I(?=\s{1,8}momentti\b)",
    classifier_id="fi.johtolause.transport_roman_one_momentti_re",
    enable_prefilter=False,
)
_TRANSPORT_GLUED_VERB_LITERALS = (
    "kumotaan",
    "muutetaan",
    "lisätään",
    "siirretään",
    "korvataan",
)
_TRANSPORT_DROPPED_PYKALA_VERB_LITERALS = (
    *_TRANSPORT_GLUED_VERB_LITERALS,
    "1isätään",
)
_HISTORICAL_PASSIVE_ANAPHORS = frozenset({"näistä", "niistä", "joista"})
_PREVERBAL_REPLACE_ENUM_CATS = frozenset(
    {
        "NUM",
        "LETTER",
        "COMMA",
        "CONJ",
        "SEKA",
        "DASH",
        "PYKALA",
        "LUKU",
        "OSA",
        "MOMENTTI",
        "KOHTA",
    }
)


@lru_cache(maxsize=2048)
def _normalize_transport_glued_verb_numeric_target(
    text: str,
) -> tuple[str, tuple[str, ...]]:
    rule_ids: list[str] = []
    normalized = text
    # These are parser-owned transport repairs, not semantic classifiers.  A
    # case-folded literal prefilter only decides whether a corresponding regex
    # can possibly match; it never changes the accepted shape.  Keeping the
    # prefilter conservative avoids five full substitutions on ordinary
    # clauses while preserving re.I coverage (including mixed-case source).
    folded = normalized.casefold()
    if any(token in folded for token in _TRANSPORT_GLUED_VERB_LITERALS):
        normalized = _TRANSPORT_GLUED_VERB_NUMERIC_TARGET_RE.sub(
            r"\g<verb> \g<label>",
            normalized,
        )
    if normalized != text:
        rule_ids.append(_TRANSPORT_GLUED_VERB_NUMERIC_TARGET_SPACE_RULE_ID)
        folded = normalized.casefold()
    if (
        ")" in normalized
        and (" sekä " in folded or " ja " in folded)
        and any(token in folded for token in _TRANSPORT_DROPPED_PYKALA_VERB_LITERALS)
    ):
        dropped_pykala_normalized = _TRANSPORT_DROPPED_PYKALA_BEFORE_BOUNDARY_RE.sub(
            _restore_dropped_section_mark_before_boundary,
            normalized,
        )
    else:
        dropped_pykala_normalized = normalized
    if dropped_pykala_normalized != normalized:
        rule_ids.append(_TRANSPORT_DROPPED_PYKALA_BEFORE_BOUNDARY_RULE_ID)
        folded = dropped_pykala_normalized.casefold()
    if "1isätään" in folded:
        glued_lisataan_normalized = _TRANSPORT_OCR_GLUED_LISATAAN_RE.sub(
            "lisätään",
            dropped_pykala_normalized,
        )
    else:
        glued_lisataan_normalized = dropped_pykala_normalized
    if glued_lisataan_normalized != dropped_pykala_normalized:
        rule_ids.append(_TRANSPORT_OCR_GLUED_LISATAAN_RULE_ID)
        folded = glued_lisataan_normalized.casefold()
    if "näin" in folded and any(
        token in folded for token in ("momentti", "kohta", "alakohta")
    ):
        glued_structural_noun_normalized = (
            _TRANSPORT_GLUED_STRUCTURAL_NOUN_NAIN_RE.sub(
                r"\g<noun> \g<boundary>",
                glued_lisataan_normalized,
            )
        )
    else:
        glued_structural_noun_normalized = glued_lisataan_normalized
    if glued_structural_noun_normalized != glued_lisataan_normalized:
        rule_ids.append(_TRANSPORT_GLUED_STRUCTURAL_NOUN_NAIN_SPACE_RULE_ID)
        folded = glued_structural_noun_normalized.casefold()
    if (
        "§" in glued_structural_noun_normalized
        and "momentti" in folded
        and "i" in folded
    ):
        roman_one_normalized = _TRANSPORT_ROMAN_ONE_MOMENTTI_RE.sub(
            r"\g<prefix>1",
            glued_structural_noun_normalized,
        )
    else:
        roman_one_normalized = glued_structural_noun_normalized
    if roman_one_normalized != glued_structural_noun_normalized:
        rule_ids.append(_TRANSPORT_ROMAN_ONE_MOMENTTI_RULE_ID)
    return roman_one_normalized, tuple(rule_ids)


def _restore_dropped_section_mark_before_boundary(match: re.Match[str]) -> str:
    section_list = match.group("section_list")
    boundary = match.group("boundary")
    if not _looks_like_section_label_enumeration(section_list):
        return match.group(0)
    return f"{section_list} § {boundary} "


def _looks_like_section_label_enumeration(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    labels: list[str] = []
    for comma_part in stripped.split(","):
        labels.extend(comma_part.split(" ja "))
    return all(_looks_like_section_label_fragment(label) for label in labels)


def _looks_like_section_label_fragment(text: str) -> bool:
    compact = "".join(text.split())
    if not compact:
        return False
    if compact[-1:].isalpha():
        number_part = compact[:-1]
    else:
        number_part = compact
    return 1 <= len(number_part) <= 4 and number_part.isdigit()


def infer_move_clause_target_unit_kind(
    destination: LegalAddress | None,
) -> Literal["chapter", "part"] | None:
    """Infer the move-tail container kind from a destination address.

    The bridge keeps move-tail state at the Finland boundary. Core ClauseAST
    nodes stay field-free; only the Finland ParsedOp bridge carries the typed
    move-tail destination kind.
    """
    if destination is None:
        return None
    destination_parts = dict(destination.path)
    if destination_parts.get("part"):
        return "part"
    if destination_parts.get("chapter"):
        return "chapter"
    return None


def _normalize_historical_passive_preverbal_replace(
    tokens: list["Token"],
) -> tuple[list["Token"], tuple[str, ...]]:
    """Parse archaic ``N § ... on muutettava`` formulas as replace targets.

    Some early Finnish acts place the full target enumeration before the
    predicate, e.g. ``kielilain 2, 3 ... 21 § ... on muutettava näin
    kuuluviksi``. The structural parser is verb-led, so this source-local rule
    moves only the witnessed structural enumeration in front of ``muutettava``.
    Provenance re-mentions such as ``näistä 20 § sellaisena ...`` stay outside
    the operative target set.
    """
    for verb_idx, token in enumerate(tokens):
        if (
            token.cat != "VERB"
            or token.lemma != "muuttaa"
            or (token.text or "").lower() != "muutettava"
        ):
            continue
        if verb_idx == 0:
            continue
        previous = tokens[verb_idx - 1]
        if (previous.text or "").lower() != "on" and previous.cat != "PROVENANCE_SPAN":
            continue

        end_token = next(
            (
                candidate
                for candidate in tokens[verb_idx + 1 :]
                if candidate.cat in {"END", "END_SENTINEL_SPAN"}
            ),
            None,
        )
        if end_token is None:
            continue

        predicate_lead_idx = verb_idx - 1
        target_stop = predicate_lead_idx
        for idx, candidate in enumerate(tokens[:predicate_lead_idx]):
            if (
                candidate.cat == "WORD"
                and (candidate.text or "").lower() in _HISTORICAL_PASSIVE_ANAPHORS
            ):
                target_stop = idx
                break

        pykala_idx = None
        for idx in range(target_stop - 1, -1, -1):
            if tokens[idx].cat == "PYKALA":
                pykala_idx = idx
                break
        if pykala_idx is None:
            continue

        target_start = pykala_idx
        while (
            target_start > 0
            and tokens[target_start - 1].cat in _PREVERBAL_REPLACE_ENUM_CATS
        ):
            target_start -= 1

        target_tokens = list(tokens[target_start:target_stop])
        while target_tokens and target_tokens[-1].cat in {"COMMA", "CONJ", "SEKA", "DASH"}:
            target_tokens.pop()
        if not target_tokens:
            continue
        if not any(candidate.cat == "PYKALA" for candidate in target_tokens):
            continue
        if not any(candidate.cat == "NUM" for candidate in target_tokens):
            continue

        return (
            [token, *target_tokens, end_token],
            (_HISTORICAL_PASSIVE_REPLACE_RULE_ID,),
        )

    return tokens, ()


@dataclass(frozen=True, slots=True)
class ClauseParserEvidenceTape:
    """Exact normalized token tape used by the canonical clause parser."""

    parser_text: str
    raw_tokens: list[Token]
    parser_tokens: list[Token]
    jolloin_renumber_pairs: dict[int, list[JolloinRenumberPair]]
    normalization_rule_ids: tuple[str, ...]


def prepare_clause_parser_evidence(text: str) -> ClauseParserEvidenceTape:
    """Build the one evidence tape shared by parsing and witness projection."""
    from lawvm.finland.johtolause.lexer import (
        normalize_tokenizer_text,
        repair_transport_glued_section_suffix_conjunction,
        _tokenize_tuple,
    )
    from lawvm.finland.johtolause.scan import apply_annotations_with_jolloin_pairs

    transport_text, text_rule_ids = _normalize_transport_glued_verb_numeric_target(text)
    parser_text = normalize_tokenizer_text(transport_text)
    raw_tokens = _tokenize_tuple(parser_text)
    repaired_tokens, repaired_section_suffix = (
        repair_transport_glued_section_suffix_conjunction(raw_tokens)
    )
    tokens, jolloin_pairs = apply_annotations_with_jolloin_pairs(repaired_tokens)
    parser_tokens, token_rule_ids = (
        _normalize_historical_passive_preverbal_replace(tokens)
        if not jolloin_pairs
        else (tokens, ())
    )
    return ClauseParserEvidenceTape(
        parser_text=parser_text,
        raw_tokens=repaired_tokens,
        parser_tokens=parser_tokens,
        jolloin_renumber_pairs=jolloin_pairs,
        normalization_rule_ids=(
            *text_rule_ids,
            *(
                (_TRANSPORT_GLUED_SECTION_SUFFIX_CONJUNCTION_RULE_ID,)
                if repaired_section_suffix
                else ()
            ),
            *token_rule_ids,
        ),
    )


# ═══════════════════════════════════════════════════════════════════════
# ClauseParseResult — canonical public parse output
# ═══════════════════════════════════════════════════════════════════════


@dataclass
class ClauseParseResult:
    """Result of parsing a Finnish johtolause through the full pipeline.

    The resolver and lowerer are total functions — they never raise on valid
    input.  If they crash, that is a programming bug and propagates to the
    caller rather than being silently swallowed.

    Fields:
        clause_ast:              The ClauseAST produced by native lowering from
                                 ResolvedSurfaceClause.  This is the PRIMARY output.
        surface_clause:          The ORIGINAL parser-emitted SurfaceClause, exactly
                                 as produced by surface_parse().  No post-parse
                                 enrichment (jolloin renumber, meta clauses, text
                                 amend clauses) has been applied.
        enriched_surface_clause: The SurfaceClause after all post-parse enrichment
                                 (jolloin renumber pairs, meta clauses, text amend
                                 clauses).  This is what was actually passed to the
                                 resolver and lowered to ClauseAST.  None when no
                                 enrichment was needed (i.e. identical to
                                 surface_clause).
        resolved:                The ResolvedSurfaceClause after source-local resolution.
        parsed_ops:              Flat ParsedOp list derived from ClauseAST (compat).
        residuals:               Unconsumed tokens / unresolved nodes from the parse.
        diagnostics:             Human-readable diagnostic strings.
        meta_clauses:            Meta/effect clauses extracted from the same text.
        supplementary_clauses:   SurfaceMetaClause and SurfaceTextAmend instances that
                                 are NOT part of any structural verb group.
        target_version_bindings: Finland-local cited-version selector sidecars
                                 preserved from provenance text.
        phase_surface:          Typed report-facing phase surface.  It names
                                 the compiler waists and marks ParsedOps as a
                                 compatibility projection, not semantic authority.
        surface_result:         Shared surface-parse waist projection recording
                                 original/enriched/resolved status.
        compatibility_artifacts:
                                Typed certificates for derived compatibility
                                artifacts such as ParsedOps.
        findings:               Governed core Finding projection of typed
                                 frontend diagnostics.
        typed_diagnostics:      Typed diagnostic rows backing phase_surface.
        source_expression_population:
                                 Optional detached observation of a source-
                                 expression shape.  An explicit caller request
                                 still profiles that observation; the maintained
                                 parse may also retain a producer-derived whole-
                                 clause observation when unique footing exists.
                                 It is never replay authority and remains
                                 ``None`` when no justified population is closed.
        source_expression_denominator:
                                 Request-free, non-authorizing account over every
                                 section expression the grammar recognized and
                                 every parser/API residual event of this parse.
                                 ``parse_clause`` always emits it; a result
                                 constructed outside the maintained parse carries
                                 the typed ``SourceExpressionDenominatorAbsence``.
    """

    clause_ast: ClauseAST
    surface_clause: "_SurfaceClauseType | None" = None
    enriched_surface_clause: "_SurfaceClauseType | None" = None
    resolved: "_ResolvedSurfaceClauseType | None" = None
    parsed_ops: list[ParsedOp] = field(default_factory=list)
    residuals: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    meta_clauses: tuple[Any, ...] = ()
    supplementary_clauses: tuple[Any, ...] = ()
    target_version_bindings: tuple[SurfaceTargetVersionBinding, ...] = ()
    parse_error: str | None = None
    lowering_diagnostics: tuple[Any, ...] = ()
    phase_surface: FrontendPhaseSurface | None = None
    surface_result: SurfaceParseResult | None = None
    compatibility_artifacts: tuple[DerivedCompatibilityArtifact, ...] = ()
    findings: tuple[Finding, ...] = ()
    typed_diagnostics: tuple[FrontendDiagnostic, ...] = ()
    parse_totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF
    parse_totality_coverage: ParseTotalityCoverageRow | None = None
    parse_totality_residuals: tuple[ParseTotalityResidualRow, ...] = ()
    parser_lane: str = "grammar_owned"
    grammar_decline_reason: str | None = None
    grammar_decline_evidence: "GrammarDeclineEvidence | None" = None
    # The parser-owned evidence tape is carried through the canonical parse
    # result so downstream frontend normalization can consume the exact tape
    # that produced this result.  ``parser_input_text`` binds the tape to its
    # source input; a caller that supplies a result for different text must
    # rebuild the tape rather than silently reusing it.
    parser_evidence: ClauseParserEvidenceTape | None = None
    parser_input_text: str = ""
    source_expression_population: "SourceExpressionPopulation | None" = None
    source_expression_denominator: (
        SourceExpressionDenominatorAccount | SourceExpressionDenominatorAbsence
    ) = SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE

    def __post_init__(self) -> None:
        denominator = self.source_expression_denominator
        if type(denominator) is SourceExpressionDenominatorAccount:
            return
        if (
            denominator
            is SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE
        ):
            return
        raise TypeError(
            "source_expression_denominator must be exactly "
            "SourceExpressionDenominatorAccount or the typed "
            "RESULT_NOT_FROM_MAINTAINED_PARSE absence"
        )

    @property
    def used_legacy_fallback(self) -> bool:
        """True when the new grammar parser declined and the OLD parser produced
        this clause. Such output carries NONE of the new parser's no-silent-drop
        guarantee — consumers must not treat it as grammar-owned."""
        return self.parser_lane != "grammar_owned"

    @property
    def is_failed(self) -> bool:
        """True when the resolver or lowerer crashed and parse_error is set."""
        return self.parse_error is not None


# ═══════════════════════════════════════════════════════════════════════
# parse_clause — canonical public API
# ═══════════════════════════════════════════════════════════════════════


def parse_clause(
    text: str,
    *,
    statute_id: str = "",
    totality_policy: ParseTotalityPolicy = PARSE_TOTALITY_OFF,
    source_expression_request: "SourceExpressionPopulationRequest | None" = None,
) -> ClauseParseResult:
    """Parse a Finnish amendment johtolause to ClauseAST.

    Authority path:
        text
          -> tokenize + apply_annotations
          -> surface_parse.parse()               -> SurfaceClause (real)
          -> resolve_surface_clause()             -> ResolvedSurfaceClause (real)
          -> lower_to_clause_ast()                -> ClauseAST (native)
          -> _derive_parsed_ops_from_ast()        -> list[ParsedOp] (compat)

    No legacy bridge modules.  No hidden middle authority.

    ``source_expression_request`` is an explicit, call-local observation opt-in.
    It profiles one observation through the same parse-frame recorder.  Without
    it, the maintained parse may still close a producer-derived whole-clause
    observation when unique retained footing exists; ordinary AST/ops and the
    request-free denominator stay independently conserved either way.

    ``totality_policy`` is an explicit typed control. The low-level parser
    defaults to OFF; the production frontend compiler carries SAMPLED, and FULL
    reproduces the historical all-clauses predicate behavior. No environment
    variable is read inside the parser.
    """
    if not isinstance(totality_policy, ParseTotalityPolicy):
        raise TypeError("totality_policy must be ParseTotalityPolicy")
    from lawvm.finland.parser_facade import parse_tokens_production
    from lawvm.finland.johtolause.surface_resolve import resolve_surface_clause
    from lawvm.finland.johtolause.lower_clause_ast import lower_to_clause_ast_with_diagnostics
    from lawvm.finland.johtolause.meta_parse import extract_meta_surface_clauses
    from lawvm.finland.johtolause.scan import (
        extract_target_version_bindings,
    )
    from lawvm.finland.johtolause.surface_model import (
        SurfaceClause as SurfaceClauseModel,
    )

    parser_evidence = prepare_clause_parser_evidence(text)
    raw_tokens = parser_evidence.raw_tokens
    core_token_tape = _core_token_tape_from_finland_tokens(text, raw_tokens)
    target_version_bindings = extract_target_version_bindings(raw_tokens)
    parser_tokens = parser_evidence.parser_tokens
    _jolloin_pairs = parser_evidence.jolloin_renumber_pairs
    parser_normalization_rule_ids = parser_evidence.normalization_rule_ids

    # -- Phase 1: Parse -> real SurfaceClause --
    # This is the ORIGINAL parser output — preserved unmodified, except that
    # we correct source_text to be the verbatim original text passed to us.
    # surface_parse() reconstructs source_text from filtered tokens which
    # loses hidden spans, punctuation, and exact source identity (Pro audit d-#3).
    #
    # Jolloin renumber pairs are passed natively to the parser (e-#1/#2 fix):
    # when the parser encounters a JOLLOIN_MOVE sentinel with renumber data,
    # it emits SurfaceTargetRef + SurfaceRenumberTail nodes directly in a
    # SIIRTAA verb group, prepended to the clause's verb groups.
    # Swap wiring: the rewritten grammar parser is the production PRIMARY. It
    # returns the same SurfaceClause shape as the old surface_parse for the
    # in-scope subset and raises OutOfScope for any clause outside its wired
    # families; on OutOfScope we fall back to the old surface_parse so declined
    # clauses stay byte-identical to the legacy behaviour.
    #
    # Default is ON (new parser primary). Over the full corpus the new parser is
    # byte-identical to the old on ~97% of amendment johtolauses and declines the
    # remainder to the fallback; the new parser has no remaining silent drops
    # (every shape it cannot model declines loudly rather than dropping content),
    # the curated contract suite is green under both settings, and the FI replay
    # bench is net-positive (smoke structural 96.18% -> 96.24%, Levenshtein flat).
    # Set LAWVM_FI_NEW_PARSER=0 to force the old surface_parse as primary.
    _jolloin_arg = _jolloin_pairs if _jolloin_pairs else None
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulationRecorder,
        SourceExpressionPopulationRequest,
    )

    # The population recorder collects the same bounded parser events whether or
    # not a caller supplied a profile.  Explicit requests bind at construction;
    # request-free evidence defers binding until unique whole-clause footing is
    # known after the denominator closes.
    source_expression_recorder = SourceExpressionPopulationRecorder(
        source_expression_request
    )
    # The request-free denominator is recorded on every maintained parse; the
    # observer forwards the same parser events, unchanged and in order, to the
    # population recorder so explicit-request observation stays byte-identical.
    denominator_recorder = SourceExpressionDenominatorRecorder(
        source_hash=core_token_tape.source_hash,
        parser_token_count=len(parser_tokens),
    )
    source_expression_observer = SourceExpressionParseObserver(
        denominator=denominator_recorder,
        population=source_expression_recorder,
    )
    _production = parse_tokens_production(
        parser_tokens,
        jolloin_renumber_pairs=_jolloin_arg,
        source_text=parser_evidence.parser_text,
        source_expression_recorder=source_expression_observer,
    )
    _parsed = _production.clause
    parser_lane = _production.parser_lane
    grammar_decline_reason = _production.grammar_decline_reason
    grammar_decline_evidence = _production.grammar_decline_evidence
    if _parsed.source_text != text:
        original_surface_clause = SurfaceClauseModel(
            verb_groups=_parsed.verb_groups,
            meta_clauses=_parsed.meta_clauses,
            text_amend_clauses=_parsed.text_amend_clauses,
            target_version_bindings=target_version_bindings,
            source_text=text,
            consumed_count=_parsed.consumed_count,
        )
    else:
        original_surface_clause = SurfaceClauseModel(
            verb_groups=_parsed.verb_groups,
            meta_clauses=_parsed.meta_clauses,
            text_amend_clauses=_parsed.text_amend_clauses,
            target_version_bindings=target_version_bindings,
            source_text=_parsed.source_text,
            consumed_count=_parsed.consumed_count,
        )

    # -- Phase 1b–1d: Build enriched SurfaceClause --
    # Post-parse enrichment adds meta clauses and text amend clauses.  The
    # enriched version is what flows to the resolver and downstream pipeline.
    # The original is preserved for architectural honesty: consumers can see
    # exactly what the parser produced vs. what was injected later.
    enriched = original_surface_clause
    was_enriched = False

    # Phase 1b: Jolloin renumber pairs are now emitted natively by the parser
    # (e-#1/#2 Pro audit fix).  surface_parse() receives the renumber pair map
    # from apply_annotations_with_jolloin_pairs() and prepends a SIIRTAA verb
    # group with SurfaceTargetRef + SurfaceRenumberTail nodes when it encounters
    # a JOLLOIN_MOVE sentinel with renumber data.  No post-hoc enrichment needed.

    # Phase 1c: Set meta clauses on the SurfaceClause top-level field.
    # Meta clauses are supplementary — they are NOT part of any structural verb
    # group.  They are placed in meta_clauses on SurfaceClause (not mixed into
    # verb_groups.nodes) so the resolver and lowerer can process them as a
    # separate plane alongside the structural verb groups.
    from lawvm.finland.johtolause.surface_model import SurfaceMetaClause

    meta_nodes = extract_meta_surface_clauses(text)
    if meta_nodes:
        enriched = SurfaceClauseModel(
            verb_groups=enriched.verb_groups,
            meta_clauses=tuple(meta_nodes),
            text_amend_clauses=enriched.text_amend_clauses,
            target_version_bindings=enriched.target_version_bindings,
            source_text=enriched.source_text,
            consumed_count=enriched.consumed_count,
        )
        was_enriched = True

    # Phase 1d: Set text amend clauses on the SurfaceClause top-level field.
    # Same separation contract as meta clauses: supplementary, not structural.
    text_amend_nodes = _extract_text_amend_clauses(text)
    if text_amend_nodes:
        enriched = SurfaceClauseModel(
            verb_groups=enriched.verb_groups,
            meta_clauses=enriched.meta_clauses,
            text_amend_clauses=tuple(text_amend_nodes),
            target_version_bindings=enriched.target_version_bindings,
            source_text=enriched.source_text,
            consumed_count=enriched.consumed_count,
        )
        was_enriched = True

    # Collect all supplementary nodes — these are the meta + text-amend nodes
    # that are NOT part of any structural verb group.
    supplementary_nodes: tuple[Any, ...] = tuple(list(meta_nodes) + list(text_amend_nodes))

    enriched_surface_clause = enriched if was_enriched else None

    # -- Collect diagnostics (initialized early for error paths) --
    diagnostics: list[str] = []
    for rule_id in parser_normalization_rule_ids:
        diagnostics.append(f"parser_normalization={rule_id}")

    # -- Phase 2: Resolve -> ResolvedSurfaceClause --
    # RuntimeError is a known internal pipeline error — caught and reported
    # as a diagnostic.  Programming bugs (TypeError, AttributeError, etc.)
    # propagate to the caller so they are not silently swallowed.
    resolve_input = enriched_surface_clause if enriched_surface_clause is not None else original_surface_clause
    parse_error: str | None = None
    internal_error_phase: str | None = None
    try:
        resolved = resolve_surface_clause(resolve_input)
    except RuntimeError as exc:
        resolved = None
        _err = f"resolve_error: {type(exc).__name__}: {exc}"
        parse_error = _err
        internal_error_phase = "surface_resolve"
        diagnostics.append(f"internal_error: resolve: {type(exc).__name__}: {exc}")

    # -- Phase 3: Lower -> ClauseAST (native) --
    # Same contract: RuntimeError is caught and reported; other exceptions propagate.
    if resolved is not None:
        try:
            clause_ast, lowering_diagnostics = lower_to_clause_ast_with_diagnostics(resolved)
        except RuntimeError as exc:
            clause_ast = ClauseAST(verb_groups=(), source_text=text)
            lowering_diagnostics = ()
            _err = f"lower_error: {type(exc).__name__}: {exc}"
            parse_error = _err
            internal_error_phase = "clause_ast_lowering"
            diagnostics.append(f"internal_error: lower: {type(exc).__name__}: {exc}")
    else:
        clause_ast = ClauseAST(verb_groups=(), source_text=text)
        lowering_diagnostics = ()

    # -- Derive ParsedOps from ClauseAST --
    ops = _project_move_fields_from_resolved(
        _derive_parsed_ops_from_ast(clause_ast), resolved
    )
    compatibility_artifacts = (
        _build_parsed_ops_compatibility_artifact(
            source_hash=core_token_tape.source_hash,
            parsed_ops=ops,
            clause_ast=clause_ast,
        ),
    )

    residuals: list[dict[str, Any]] = []

    # -- Collect token residuals (tokens beyond consumed_count) --
    # consumed_count is set on the ORIGINAL surface clause (not the enriched one,
    # which may have injected synthetic nodes that don't correspond to input tokens).
    if original_surface_clause.consumed_count < len(parser_tokens):
        leftover_tokens = list(parser_tokens[original_surface_clause.consumed_count :])
        residuals.append({"kind": "unconsumed_tokens", "tokens": leftover_tokens})

    # -- Parse totality: explicit typed policy, coverage, and residual rows. --
    # OFF and sampled-out clauses do not invoke the expensive second parse. FULL
    # runs the exact historical predicate. Every selected production sample emits
    # a typed coverage row; any flagged drop/error also emits a typed residual row.
    totality_evaluation = evaluate_parse_totality(
        text,
        totality_policy,
        parsed_ops=ops,
    )
    for totality_residual in totality_evaluation.residuals:
        if totality_residual.residual_kind is ParseTotalityResidualKind.SILENT_DROP:
            residuals.append(
                {
                    "kind": totality_residual.residual_kind.value,
                    "tier": totality_residual.reason_code,
                    "position": (
                        totality_residual.position_start,
                        totality_residual.position_end,
                    ),
                    "unmatched_labels": list(totality_residual.unmatched_labels),
                    "source_text": totality_residual.source_text,
                }
            )
        else:
            residuals.append(
                {
                    "kind": totality_residual.residual_kind.value,
                    "tier": totality_residual.reason_code,
                    "error": totality_residual.error,
                }
            )

    # -- Collect resolver residuals (SurfaceNodes that couldn't be resolved) --
    if resolved is not None and resolved.residuals:
        residuals.append({"kind": "unresolved_nodes", "nodes": list(resolved.residuals)})
    if lowering_diagnostics:
        residuals.append({
            "kind": "lowering_diagnostics",
            "diagnostics": list(lowering_diagnostics),
        })

    # Close source-expression observation only after the parser, resolver,
    # lowerer, decline lane, and API residual facts are known.  The carrier
    # receives only residual kinds, never the mutable residual rows.
    residual_kinds = tuple(
        str(row["kind"])
        for row in residuals
        if isinstance(row, dict) and "kind" in row
    )
    source_expression_denominator = denominator_recorder.finish(
        parser_lane=parser_lane,
        parse_error=parse_error,
        residual_kinds=residual_kinds,
    )
    # The independent checker rebuilds the emitted account from its detached
    # facts on the production path.  A disagreement here is an emitter/checker
    # defect, never a domain outcome, so it fails loud instead of shipping an
    # account the receiving edge could not verify.
    denominator_verdict = check_source_expression_denominator(
        source_expression_denominator,
        parser_input_text=text,
    )
    match denominator_verdict:
        case SourceExpressionDenominatorAgreement():
            pass
        case SourceExpressionDenominatorDisagreement():
            raise SourceExpressionDenominatorError(
                "emitted source-expression denominator failed its independent "
                "reconstruction: "
                + "; ".join(
                    f"{finding.code.value}@{finding.subject}: {finding.detail}"
                    for finding in denominator_verdict.findings
                )
            )
        case _:
            assert_never(denominator_verdict)

    # Close population only after the complete denominator is finished and
    # checked.  An explicit caller request keeps its historical close path.
    # Request-free evidence may bind a producer-derived MUUTTAA proposal from
    # the sole retained draft's ordered labels when unique whole-clause footing
    # exists; otherwise population stays None beside the complete denominator.
    surface_for_population = (
        enriched_surface_clause
        if enriched_surface_clause is not None
        else original_surface_clause
    )
    source_expression_population = None
    if source_expression_request is not None:
        source_expression_population = source_expression_recorder.finish(
            parser_lane=parser_lane,
            statute_id=statute_id,
            surface_clause=surface_for_population,
            parse_error=parse_error,
            residual_kinds=residual_kinds,
        )
    elif (
        type(source_expression_denominator) is SourceExpressionDenominatorAccount
        and type(denominator_verdict) is SourceExpressionDenominatorAgreement
        and denominator_verdict.account_root == source_expression_denominator.account_root
        and denominator_verdict.source_hash_binding
        is SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
        and denominator_verdict.expression_count
        == source_expression_denominator.expression_count
        and denominator_verdict.residual_count
        == source_expression_denominator.residual_count
        and denominator_verdict.unit_count == source_expression_denominator.unit_count
        and source_expression_denominator.actions == (SourceVerb.MUUTTAA,)
        and source_expression_denominator.action_count == 1
        and len(source_expression_denominator.expressions) == 1
        and source_expression_denominator.expression_count == 1
        and source_expression_denominator.residuals == ()
        and source_expression_denominator.residual_count == 0
        and source_expression_denominator.overflows == ()
        and source_expression_denominator.unit_count == 1
        and statute_id
        and parse_error is None
        and not residual_kinds
    ):
        derived_labels = (
            source_expression_recorder.unique_whole_clause_member_labels(
                statute_id=statute_id,
            )
        )
        if derived_labels is not None:
            source_expression_recorder.bind_profile_request(
                SourceExpressionPopulationRequest.exact_whole_section_replace(
                    statute_id=statute_id,
                    labels=derived_labels,
                )
            )
            source_expression_population = source_expression_recorder.finish(
                parser_lane=parser_lane,
                statute_id=statute_id,
                surface_clause=surface_for_population,
                parse_error=parse_error,
                residual_kinds=residual_kinds,
            )

    if statute_id:
        diagnostics.append(f"statute_id={statute_id!r}")

    # Derive meta_clauses from ClauseAST (they now flow through the pipeline).
    # Fall back to direct extraction if the ClauseAST path didn't produce them.
    from lawvm.core.clause_ast import MetaClause as ClauseASTMetaClause

    ast_meta = []
    for vg in clause_ast.verb_groups:
        for node in vg.nodes:
            if isinstance(node, ClauseASTMetaClause):
                ast_meta.append(
                    SurfaceMetaClause(
                        kind=node.kind,  # MetaClauseKind enum
                        text=node.raw_text,
                    )
                )
    surface_meta = (
        tuple(enriched_surface_clause.meta_clauses)
        if enriched_surface_clause is not None
        else ()
    )
    # Preserve the already-owned enriched surface output. Re-running the meta
    # parser from raw text here would cross back behind the surface/ClauseAST
    # waist and could disagree with or silently replace its typed scope facts.
    # The legacy AST bridge remains only when the enriched owner emitted none.
    meta_clauses = surface_meta if surface_meta else tuple(ast_meta)

    phase_surface = _build_finland_clause_phase_surface(
        text=text,
        token_tape=core_token_tape,
        raw_token_count=len(raw_tokens),
        structural_token_count=len(parser_tokens),
        jolloin_pair_count=len(_jolloin_pairs),
        target_version_binding_count=len(target_version_bindings),
        original_surface_clause=original_surface_clause,
        enriched_surface_clause=enriched_surface_clause,
        resolved=resolved,
        clause_ast=clause_ast,
        parsed_ops=ops,
        compatibility_artifacts=compatibility_artifacts,
        residuals=residuals,
        diagnostics=diagnostics,
        parse_error=parse_error,
        internal_error_phase=internal_error_phase,
        lowering_diagnostics=lowering_diagnostics,
        meta_clause_count=len(meta_nodes),
        text_amend_clause_count=len(text_amend_nodes),
        supplementary_clause_count=len(supplementary_nodes),
        parser_lane=parser_lane,
        grammar_decline_reason=grammar_decline_reason,
        grammar_decline_evidence=grammar_decline_evidence,
        parser_normalization_rule_ids=parser_normalization_rule_ids,
        parse_totality_coverage=totality_evaluation.coverage,
        parse_totality_residuals=totality_evaluation.residuals,
    )
    surface_result = _build_finland_surface_parse_result(
        source_hash=core_token_tape.source_hash,
        original_surface_clause=original_surface_clause,
        enriched_surface_clause=enriched_surface_clause,
        resolved=resolved,
        meta_clause_count=len(meta_nodes),
        text_amend_clause_count=len(text_amend_nodes),
        supplementary_nodes=supplementary_nodes,
        diagnostic_ids=tuple(diagnostic.diagnostic_id for diagnostic in phase_surface.diagnostics),
    )
    findings = frontend_diagnostic_findings(phase_surface.diagnostics)

    return ClauseParseResult(
        clause_ast=clause_ast,
        parser_evidence=parser_evidence,
        parser_input_text=text,
        surface_clause=original_surface_clause,
        enriched_surface_clause=enriched_surface_clause,
        resolved=resolved,
        parsed_ops=ops,
        residuals=residuals,
        diagnostics=diagnostics,
        meta_clauses=meta_clauses,
        parse_error=parse_error,
        supplementary_clauses=supplementary_nodes,
        target_version_bindings=resolve_input.target_version_bindings,
        lowering_diagnostics=lowering_diagnostics,
        phase_surface=phase_surface,
        surface_result=surface_result,
        compatibility_artifacts=compatibility_artifacts,
        findings=findings,
        typed_diagnostics=phase_surface.diagnostics,
        parse_totality_policy=totality_policy,
        parse_totality_coverage=totality_evaluation.coverage,
        parse_totality_residuals=totality_evaluation.residuals,
        parser_lane=parser_lane,
        grammar_decline_reason=grammar_decline_reason,
        grammar_decline_evidence=grammar_decline_evidence,
        source_expression_population=source_expression_population,
        source_expression_denominator=source_expression_denominator,
    )


def _build_finland_clause_phase_surface(
    *,
    text: str,
    token_tape: TokenTape,
    raw_token_count: int,
    structural_token_count: int,
    jolloin_pair_count: int,
    target_version_binding_count: int,
    original_surface_clause: "_SurfaceClauseType",
    enriched_surface_clause: "_SurfaceClauseType | None",
    resolved: "_ResolvedSurfaceClauseType | None",
    clause_ast: ClauseAST,
    parsed_ops: list[ParsedOp],
    compatibility_artifacts: tuple[DerivedCompatibilityArtifact, ...],
    residuals: list[dict[str, Any]],
    diagnostics: list[str],
    parse_error: str | None,
    internal_error_phase: str | None,
    lowering_diagnostics: tuple[Any, ...],
    meta_clause_count: int,
    text_amend_clause_count: int,
    supplementary_clause_count: int,
    parser_lane: str,
    grammar_decline_reason: str | None,
    grammar_decline_evidence: "GrammarDeclineEvidence | None",
    parser_normalization_rule_ids: tuple[str, ...],
    parse_totality_coverage: ParseTotalityCoverageRow,
    parse_totality_residuals: tuple[ParseTotalityResidualRow, ...],
) -> FrontendPhaseSurface:
    typed_diagnostics = _build_finland_frontend_diagnostics(
        diagnostics=diagnostics,
        residuals=residuals,
        parse_error=parse_error,
        internal_error_phase=internal_error_phase,
        lowering_diagnostics=lowering_diagnostics,
        parser_lane=parser_lane,
        grammar_decline_reason=grammar_decline_reason,
        grammar_decline_evidence=grammar_decline_evidence,
        parser_normalization_rule_ids=parser_normalization_rule_ids,
        parse_totality_coverage=parse_totality_coverage,
        parse_totality_residuals=parse_totality_residuals,
    )
    diagnostic_ids_by_phase: dict[str, list[str]] = {}
    for diagnostic in typed_diagnostics:
        diagnostic_ids_by_phase.setdefault(diagnostic.phase, []).append(diagnostic.diagnostic_id)

    def row(
        phase: str,
        phase_status: str,
        artifact_kind: str,
        authority_role: str,
        produced: bool,
        *,
        input_artifacts: tuple[str, ...] = (),
        output_artifacts: tuple[str, ...] = (),
        detail: dict[str, Any] | None = None,
    ) -> FrontendPhaseRow:
        return FrontendPhaseRow(
            phase=phase,
            phase_status=phase_status,
            artifact_kind=artifact_kind,
            authority_role=authority_role,
            produced=produced,
            input_artifacts=input_artifacts,
            output_artifacts=output_artifacts,
            diagnostic_ids=tuple(diagnostic_ids_by_phase[phase] if phase in diagnostic_ids_by_phase else ()),
            detail=detail or {},
        )

    phase_rows = (
        row(
            "tokenize",
            "produced",
            "token_tape",
            "source_witness",
            True,
            input_artifacts=("source_text",),
            output_artifacts=("raw_token_tape",),
            detail={
                "token_tape_schema": token_tape.tape_schema,
                "token_tape_source_hash": token_tape.source_hash,
                "token_tape_lexeme_count": token_tape.lexeme_count,
                "raw_token_count": raw_token_count,
                "source_length": len(text),
            },
        ),
        row(
            "scan_annotations",
            "produced",
            "annotated_token_view",
            "source_preserving_annotation_overlay",
            True,
            input_artifacts=("raw_token_tape",),
            output_artifacts=("structural_token_view",),
            detail={
                "raw_token_count": raw_token_count,
                "structural_token_count": structural_token_count,
                "jolloin_pair_count": jolloin_pair_count,
                "target_version_binding_count": target_version_binding_count,
            },
        ),
        row(
            "surface_parse",
            "produced",
            "SurfaceClause",
            "original_surface_parser_output",
            original_surface_clause is not None,
            input_artifacts=("structural_token_view",),
            output_artifacts=("surface_clause",),
            detail={
                "verb_group_count": len(original_surface_clause.verb_groups),
                "consumed_count": original_surface_clause.consumed_count,
            },
        ),
        row(
            "surface_enrichment",
            "enriched" if enriched_surface_clause is not None else "identity",
            "SurfaceClause",
            "enrichment_projection_not_source_authority",
            True,
            input_artifacts=("surface_clause",),
            output_artifacts=("resolver_surface_clause",),
            detail={
                "meta_clause_count": meta_clause_count,
                "text_amend_clause_count": text_amend_clause_count,
                "supplementary_clause_count": supplementary_clause_count,
            },
        ),
        row(
            "surface_resolve",
            "resolved" if resolved is not None else "failed",
            "ResolvedSurfaceClause",
            "source_local_resolution",
            resolved is not None,
            input_artifacts=("resolver_surface_clause",),
            output_artifacts=("resolved_surface_clause",) if resolved is not None else (),
            detail={
                "residual_count": len(resolved.residuals) if resolved is not None else 0,
            },
        ),
        row(
            "clause_ast_lowering",
            "lowered" if not parse_error else "failed",
            "ClauseAST",
            "primary_semantic_authority",
            True,
            input_artifacts=("resolved_surface_clause",) if resolved is not None else (),
            output_artifacts=("clause_ast",),
            detail={
                "verb_group_count": len(clause_ast.verb_groups),
                "lowering_diagnostic_count": len(lowering_diagnostics),
            },
        ),
        row(
            "parsed_ops_compat",
            "derived",
            "ParsedOp",
            "compatibility_projection_not_authority",
            True,
            input_artifacts=("clause_ast",),
            output_artifacts=("parsed_ops",),
            detail={
                "parsed_op_count": len(parsed_ops),
                "compatibility_artifacts": tuple(
                    artifact.to_dict() for artifact in compatibility_artifacts
                ),
            },
        ),
        row(
            "parse_totality",
            parse_totality_coverage.coverage_status.value,
            "ParseTotalityCoverageRow",
            "diagnostic_coverage_not_replay_authority",
            True,
            input_artifacts=("raw_token_tape",),
            output_artifacts=(
                "parse_totality_coverage",
                *(("parse_totality_residuals",) if parse_totality_residuals else ()),
            ),
            detail=parse_totality_coverage.to_detail(),
        ),
        row(
            "residual_collection",
            "residuals_present" if residuals else "clean",
            "FrontendResiduals",
            "diagnostic_residual_surface",
            True,
            input_artifacts=("surface_clause", "resolved_surface_clause", "clause_ast"),
            output_artifacts=("residuals",),
            detail={
                "residual_count": len(residuals),
                "residual_kinds": sorted(str(entry.get("kind", "unknown")) for entry in residuals if isinstance(entry, dict)),
            },
        ),
    )

    return FrontendPhaseSurface(
        jurisdiction="fi",
        frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
        schema="lawvm.frontend_phase_surface.v1",
        truth_claim=(
            "ClauseAST is the primary semantic parser output; ParsedOps are a "
            "compatibility projection and this phase surface does not authorize replay."
        ),
        source_hash=token_tape.source_hash,
        source_length=len(text),
        authority_path=(
            "source_text",
            "raw_token_tape",
            "structural_token_view",
            "SurfaceClause",
            "ResolvedSurfaceClause",
            "ClauseAST",
        ),
        compatibility_outputs=("ParsedOp",),
        phase_rows=phase_rows,
        diagnostics=typed_diagnostics,
        replay_claims=False,
        canonical_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        detail=freeze_evidence_surface_detail(
            {
                "frontend_capability_id": FINLAND_JOHTOLAUSE_FRONTEND_CAPABILITY.frontend_id,
                "frontend_capability_status": FINLAND_JOHTOLAUSE_FRONTEND_CAPABILITY.capability_status,
                "frontend_capability_scope": FINLAND_JOHTOLAUSE_FRONTEND_CAPABILITY.scope,
                "parsed_ops_are_compatibility_output": True,
                "compatibility_artifacts": tuple(
                    artifact.to_dict() for artifact in compatibility_artifacts
                ),
                "clause_ast_is_primary_semantic_output": True,
            },
        ),
    )


def _build_parsed_ops_compatibility_artifact(
    *,
    source_hash: str,
    parsed_ops: list[ParsedOp],
    clause_ast: ClauseAST,
) -> DerivedCompatibilityArtifact:
    return DerivedCompatibilityArtifact(
        artifact_id=f"fi:johtolause:{source_hash}:parsed_ops",
        jurisdiction="fi",
        frontend_id=FINLAND_JOHTOLAUSE_FRONTEND_ID,
        artifact_kind="ParsedOp",
        source_artifact_id=f"fi:johtolause:{source_hash}:clause_ast",
        source_artifact_kind="ClauseAST",
        derivation_phase="parsed_ops_compat",
        phase_status="derived_compatibility_projection",
        lossy=True,
        preserved_fields=(
            "operation_kind",
            "target_reference",
            "verb_group_order",
            "facet",
        ),
        lost_fields=(
            "native_clause_ast_node_identity",
            "supplementary_meta_clause_authority",
            "text_amend_clause_authority",
        ),
        input_artifacts=("clause_ast",),
        output_artifacts=("parsed_ops",),
        effect_execution_authorization=False,
        semantic_authority=False,
        detail={
            "parsed_op_count": len(parsed_ops),
            "clause_ast_verb_group_count": len(clause_ast.verb_groups),
            "primary_authority": "ClauseAST",
            "compatibility_projection_only": True,
        },
    )


def _build_finland_surface_parse_result(
    *,
    source_hash: str,
    original_surface_clause: "_SurfaceClauseType",
    enriched_surface_clause: "_SurfaceClauseType | None",
    resolved: "_ResolvedSurfaceClauseType | None",
    meta_clause_count: int,
    text_amend_clause_count: int,
    supplementary_nodes: tuple[Any, ...],
    diagnostic_ids: tuple[str, ...],
) -> SurfaceParseResult:
    enrichment_rule_ids: list[str] = []
    if meta_clause_count:
        enrichment_rule_ids.append("fi.surface_enrichment.meta_clauses.v1")
    if text_amend_clause_count:
        enrichment_rule_ids.append("fi.surface_enrichment.text_amend_clauses.v1")
    status = "resolved" if resolved is not None else "unresolved"
    if enriched_surface_clause is not None:
        status = f"enriched_{status}"
    return SurfaceParseResult(
        frontend_id=FINLAND_JOHTOLAUSE_FRONTEND_ID,
        jurisdiction="fi",
        source_hash=source_hash,
        parse_status=status,
        original_surface_kind=type(original_surface_clause).__name__,
        original_produced=True,
        enriched_surface_kind=type(enriched_surface_clause).__name__ if enriched_surface_clause is not None else "",
        enriched=enriched_surface_clause is not None,
        resolved_surface_kind=type(resolved).__name__ if resolved is not None else "",
        resolved_produced=resolved is not None,
        consumed_count=original_surface_clause.consumed_count,
        enrichment_rule_ids=tuple(enrichment_rule_ids),
        supplementary_surface_kinds=tuple(type(node).__name__ for node in supplementary_nodes),
        diagnostic_ids=diagnostic_ids,
        detail={
            "meta_clause_count": meta_clause_count,
            "text_amend_clause_count": text_amend_clause_count,
            "supplementary_clause_count": len(supplementary_nodes),
            "original_surface_preserved": True,
            "resolver_consumed_enriched_surface": enriched_surface_clause is not None,
        },
    )


def _core_token_tape_from_finland_tokens(text: str, tokens: Sequence[Token]) -> TokenTape:
    lexemes: list[TokenLexeme] = []
    for token in tokens:
        verb_code = token.verb_code
        semantic_code = verb_code.value if verb_code is not None else ""
        lexemes.append(
            TokenLexeme(
                text=token.text,
                lemma=token.lemma,
                category=token.cat,
                gram_case=token.case,
                semantic_code=semantic_code,
                char_start=token.char_start,
                char_end=token.char_end,
            )
        )
    return TokenTape(source_text=text, lexemes=tuple(lexemes))


def _build_finland_frontend_diagnostics(
    *,
    diagnostics: list[str],
    residuals: list[dict[str, Any]],
    parse_error: str | None,
    internal_error_phase: str | None,
    lowering_diagnostics: tuple[Any, ...],
    parser_lane: str,
    grammar_decline_reason: str | None,
    grammar_decline_evidence: "GrammarDeclineEvidence | None",
    parser_normalization_rule_ids: tuple[str, ...],
    parse_totality_coverage: ParseTotalityCoverageRow,
    parse_totality_residuals: tuple[ParseTotalityResidualRow, ...],
) -> tuple[FrontendDiagnostic, ...]:
    out: list[FrontendDiagnostic] = []
    for rule_id in parser_normalization_rule_ids:
        (
            diagnostic_id,
            message,
            safe_default,
            forbidden_shortcuts,
        ) = _parser_normalization_diagnostic_contract(rule_id)
        out.append(
            FrontendDiagnostic(
                diagnostic_id=diagnostic_id,
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase="surface_parse",
                severity="info",
                rule_id=rule_id,
                message=message,
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default=safe_default,
                forbidden_shortcuts=forbidden_shortcuts,
                detail={"human_diagnostics": tuple(diagnostics)},
            )
        )
    if parse_totality_coverage.checked:
        out.append(
            FrontendDiagnostic(
                diagnostic_id="fi-johtolause-parse-totality-coverage",
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase="parse_totality",
                severity="warning" if parse_totality_residuals else "info",
                rule_id="fi.johtolause.parse_totality_coverage.v1",
                message=(
                    "The typed parse-totality policy selected this production clause; "
                    "coverage and any residual rows were conserved."
                ),
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default="record_parse_totality_evidence_without_authorizing_replay",
                forbidden_shortcuts=(
                    "treat_sampled_coverage_as_full_corpus_totality",
                    "drop_parse_totality_residual_rows",
                ),
                detail=freeze_evidence_surface_detail(
                    {
                        **parse_totality_coverage.to_detail(),
                        "residual_rows": tuple(
                            residual.to_detail() for residual in parse_totality_residuals
                        ),
                    },
                ),
            )
        )
    # Parser-lane provenance: when the new grammar parser DECLINED and the old
    # surface_parse produced this clause, surface a governed, non-blocking record
    # so consumers cannot mistake a legacy-reference fallback for new-parser-owned
    # output. Such output carries NONE of the new parser's no-silent-drop
    # guarantee; the safe default is to NOT claim new-parser totality. The decline
    # reason (the OutOfScope message) is carried in the payload so the record is
    # self-evidencing. Only the legacy-reference fallback is a SILENT dependence —
    # grammar_owned needs no record, and old_parser_forced is an explicit,
    # operator-selected mode (LAWVM_FI_NEW_PARSER=0), not a silent fallback.
    if parser_lane == "legacy_reference_fallback":
        _decline = grammar_decline_reason or "OutOfScope"
        decline_detail = (
            grammar_decline_evidence.to_detail()
            if grammar_decline_evidence is not None
            else {
                "reason": _decline,
                "source_snippet": "",
                "source_snippet_truncated": False,
                "token_index": None,
                "token_category": None,
                "token_text": None,
                "source_span": None,
            }
        )
        out.append(
            FrontendDiagnostic(
                diagnostic_id="fi-johtolause-legacy-reference-fallback-used",
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase="surface_parse",
                severity="warning",
                rule_id="fi.johtolause.legacy_reference_fallback_used.v1",
                message=(
                    "New grammar parser declined; the legacy reference parser "
                    f"produced this clause (decline reason: {_decline}). This "
                    "output carries none of the new parser's no-silent-drop "
                    "guarantee."
                ),
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default="do_not_claim_new_parser_totality_for_legacy_fallback",
                forbidden_shortcuts=(
                    "treat_legacy_reference_fallback_as_grammar_owned",
                    "claim_no_silent_drop_guarantee_for_legacy_fallback",
                ),
                detail=freeze_evidence_surface_detail(
                    {
                        "parser_lane": parser_lane,
                        "grammar_decline_reason": _decline,
                        "grammar_decline_evidence": decline_detail,
                    },
                ),
            )
        )
    if parse_error and internal_error_phase:
        out.append(
            FrontendDiagnostic(
                diagnostic_id=f"fi-johtolause-{internal_error_phase}-internal-error",
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase=internal_error_phase,
                severity="bug",
                rule_id=f"fi.johtolause.{internal_error_phase}.internal_error.v1",
                message=parse_error,
                blocking=True,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default="do_not_promote_failed_parse_to_authority",
                forbidden_shortcuts=(
                    "swallow_internal_parser_bug",
                    "derive_replay_from_failed_phase",
                ),
                detail={
                    "human_diagnostics": tuple(diagnostics),
                },
            )
        )
    if residuals:
        residual_kinds = tuple(
            str(entry.get("kind", "unknown"))
            for entry in residuals
            if isinstance(entry, dict)
        )
        out.append(
            FrontendDiagnostic(
                diagnostic_id="fi-johtolause-residuals-present",
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase="residual_collection",
                severity="warning",
                rule_id="fi.johtolause.residuals_present.v1",
                message="Finland clause parse produced residual material.",
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default="record_residuals_without_replay_authority",
                forbidden_shortcuts=("drop_unconsumed_or_unresolved_parse_material",),
                detail={
                    "residual_kinds": residual_kinds,
                    "residual_count": len(residuals),
                },
            )
        )
    if lowering_diagnostics:
        out.append(
            FrontendDiagnostic(
                diagnostic_id="fi-johtolause-lowering-diagnostics",
                jurisdiction="fi",
                frontend=FINLAND_JOHTOLAUSE_FRONTEND_ID,
                phase="clause_ast_lowering",
                severity="warning",
                rule_id="fi.johtolause.lowering_diagnostics_present.v1",
                message="ClauseAST lowering emitted typed diagnostics.",
                blocking=False,
                strict_disposition="record",
                quirks_disposition=QuirksDisposition.RECORD,
                safe_default="record_lowering_diagnostics_without_replay_authority",
                forbidden_shortcuts=("drop_unlowerable_surface_nodes",),
                detail={
                    "lowering_diagnostic_count": len(lowering_diagnostics),
                },
            )
        )
    return tuple(out)


def _parser_normalization_diagnostic_contract(
    rule_id: str,
) -> tuple[str, str, str, tuple[str, ...]]:
    if rule_id == _HISTORICAL_PASSIVE_REPLACE_RULE_ID:
        return (
            "fi-johtolause-parser-normalization-historical-passive-preverbal-replace",
            (
                "Historical Finnish passive replacement formula with "
                "pre-verbal targets was normalized to verb-led target order."
            ),
            "preserve_only_the_witnessed_preverbal_target_enumeration",
            (
                "treat_provenance_rementions_as_additional_targets",
                "infer_unlisted_targets_from_payload_body",
            ),
        )
    if rule_id == _TRANSPORT_GLUED_VERB_NUMERIC_TARGET_SPACE_RULE_ID:
        return (
            "fi-johtolause-parser-normalization-transport-glued-verb-numeric-target-space",
            (
                "Source transport glued an operative verb to a following numeric "
                "legal target; a single parser-only space was restored."
            ),
            "parse_only_the_witnessed_glued_numeric_target_after_the_source_verb",
            (
                "infer_unlisted_targets_from_payload_body",
                "treat_arbitrary_glued_words_as_operative_verbs",
            ),
        )
    if rule_id == _TRANSPORT_GLUED_STRUCTURAL_NOUN_NAIN_SPACE_RULE_ID:
        return (
            "fi-johtolause-parser-normalization-transport-glued-structural-noun-nain-space",
            (
                "Source transport glued a descendant structural noun to the fixed "
                "replacement boundary word 'näin'; a parser-only space was restored."
            ),
            "parse_only_the_explicit_numbered_descendant_before_nain",
            (
                "infer_a_descendant_without_an_explicit_number",
                "split_arbitrary_glued_words",
            ),
        )
    if rule_id == _TRANSPORT_ROMAN_ONE_MOMENTTI_RULE_ID:
        return (
            "fi-johtolause-parser-normalization-transport-roman-one-momentti",
            (
                "Historical source transport represented subsection one as uppercase "
                "Roman I in the exact §:n I momentti construction; the parser-only "
                "target label was normalized to Arabic 1."
            ),
            "normalize_only_uppercase_I_in_the_explicit_section_genitive_momentti_shape",
            (
                "normalize_other_roman_labels_without_a_registered_rule",
                "infer_a_subsection_outside_an_explicit_section_target",
            ),
        )
    if rule_id == _TRANSPORT_GLUED_SECTION_SUFFIX_CONJUNCTION_RULE_ID:
        return (
            (
                "fi-johtolause-parser-normalization-transport-glued-section-"
                "suffix-conjunction"
            ),
            (
                "Historical source transport glued a section label suffix to the "
                "following conjunction in an exact terminal section enumeration; "
                "parser-only token boundaries were restored."
            ),
            "split_only_the_explicit_numeric_aja_numeric_section_enumeration",
            (
                "treat_arbitrary_aja_text_as_a_section_label",
                "infer_targets_without_the_terminal_section_mark",
            ),
        )
    return (
        "fi-johtolause-parser-normalization-unknown",
        f"Parser normalization rule {rule_id} was applied.",
        "record_the_unknown_normalization_without_expanding_targets",
        ("infer_unlisted_targets_from_payload_body",),
    )


def _derive_parsed_ops_from_ast(clause_ast: ClauseAST) -> list[ParsedOp]:
    """Derive ParsedOps from ClauseAST through the Finland bridge.

    Walks the AST directly, using VerbGroup.verb (action string) to recover
    the Finnish verb code.  This preserves the governing verb from the
    original parse, even when node-level actions diverge (e.g. heading_replace
    under an 'insert' verb group stays verb='L').
    """
    from lawvm.core.clause_ast import (
        ScopedBlock,
        RefAmend,
        LabelAmend,
        MetaClause,
        TextAmend,
    )
    from lawvm.core.semantic_types import StructuralAction

    ops: list[ParsedOp] = []

    def _node_to_ops(
        node: object,
        verb: str,
        scope_chapter: str,
        scope_part: str,
    ) -> None:
        if isinstance(node, ScopedBlock):
            s_chapter = scope_chapter
            s_part = scope_part
            for kind, label in node.scope.path:
                if kind == "chapter":
                    s_chapter = label
                elif kind == "part":
                    s_part = label
            for child in node.children:
                _node_to_ops(child, verb, s_chapter, s_part)
            return

        if isinstance(node, MetaClause):
            return  # No ParsedOp equivalent

        if isinstance(node, TextAmend):
            return  # No ParsedOp equivalent

        if not isinstance(node, (RefAmend, LabelAmend)):
            return  # Unknown node type — skip

        # RefAmend or LabelAmend — extract target info
        target = node.target
        path_dict: dict[str, str] = {}
        for kind, label in target.path:
            path_dict[kind] = label

        leaf_kind = target.leaf_kind() if target.path else ""
        # An alakohta (subitem) leaf still maps onto the section family: the kohta
        # and alakohta are carried as the item/subitem ParsedOp slots under the
        # owning section, not as a target kind of their own.
        kind_leaf = (
            "appendix" if leaf_kind == "item" and "appendix" in path_dict
            else "section" if leaf_kind == "subitem"
            else leaf_kind
        )
        maybe_kind = TargetKind.for_leaf_kind(kind_leaf)
        if maybe_kind is None:
            return
        kind = maybe_kind

        part = path_dict.get("part", "") or scope_part
        chapter = path_dict.get("chapter", "") or scope_chapter
        number = ""
        momentti = 0
        momentti_suffix = ""
        item = ""
        subitem = ""

        # Map target.special to facet (keep as FacetKind enum)
        facet = target.special if target.special else None

        # The op's number is read from the path_dict slot named after the
        # canonical leaf-kind; leaf_kind() is the exhaustive lowering helper.
        number = path_dict.get(kind.leaf_kind(), "")
        match kind:
            case TargetKind.SECTION:
                momentti, momentti_suffix = _split_momentti_label(
                    path_dict.get("subsection", "") or ""
                )
                item = path_dict.get("item", "")
                subitem = path_dict.get("subitem", "")
            case TargetKind.CHAPTER:
                chapter = ""  # chapter-kind ops don't carry chapter context
            case TargetKind.PART:
                part = ""  # part-kind ops don't carry part context
            case TargetKind.NIMIKE:
                pass
            case TargetKind.APPENDIX:
                item = path_dict.get("item", "")
            case _:
                assert_never(kind)

        # Renumber destination
        renumber_dest = ""
        renumber_dest_chapter = ""
        renumber_dest_part = ""
        move_clause_target_unit_kind: Literal["section", "chapter", "part"] | None = None
        if isinstance(node, LabelAmend) and node.destination is not None:
            dest_dict: dict[str, str] = {}
            for dk, dl in node.destination.path:
                dest_dict[dk] = dl
            renumber_dest = node.destination.leaf_label() if node.destination.path else ""
            renumber_dest_chapter = dest_dict.get("chapter", "")
            renumber_dest_part = dest_dict.get("part", "")
            if node.action is not LabelAction.HEADING_REPLACE:
                move_clause_target_unit_kind = infer_move_clause_target_unit_kind(node.destination)
                is_jolloin_renumber = node.witness_rule_id == "fi.jolloin_renumber"
                if is_jolloin_renumber:
                    move_clause_target_unit_kind = None
                # ``chapter``/``part`` identify the source occupant.  Keep
                # them intact even when a move destination is present; the
                # destination is already carried by the separate
                # ``renumber_dest_*`` fields.  Replacing the source here made
                # the later transfer binder select the destination homonym.
        elif isinstance(node, LabelAmend) and node.new_label and node.action == LabelAction.RENUMBER:
            renumber_dest = node.new_label

        notes = tuple(node.notes) if node.notes else ()

        # ClauseAST amendment nodes carry explicit witness/source-token fields.
        _source_tokens = node.source_tokens
        _witness_rule_id = node.witness_rule_id
        _witness = None
        if _witness_rule_id is not None:
            from lawvm.core.parse_witness import ParseWitness

            _witness = ParseWitness(
                rule_id=_witness_rule_id,
                source_span=_source_tokens,
            )

        op = ParsedOp(
            verb=verb,
            kind=kind.value,
            chapter=chapter,
            number=number,
            momentti=momentti,
            momentti_suffix=momentti_suffix,
            item=item,
            subitem=subitem,
            raw="",
            facet=facet,
            part=part,
            notes=notes,
            source_tokens=_source_tokens,
            renumber_dest=renumber_dest,
            renumber_dest_chapter=renumber_dest_chapter,
            renumber_dest_part=renumber_dest_part,
            witness=_witness,
            move_clause_target_unit_kind=move_clause_target_unit_kind,
        )
        op.raw = op.code()
        ops.append(op)

    # Exhaustive over every StructuralAction member. The structural/text-patch
    # actions HEADING_REPLACE / META / TEXT_REPLACE / TEXT_REPEAL canonicalize to
    # the "M" (muuttaa/replace) verb code on this Finland ParsedOp bridge: their
    # meta / heading / text-patch payload rides on the op, and the downstream
    # diversion keys off that payload + target, not the verb-code axis, so "M" is
    # their established code here. An unmapped action can only be a newly added
    # StructuralAction member; fail loud with a self-evidencing diagnostic instead
    # of defaulting silently.
    verb_map: dict[StructuralAction, str] = {
        StructuralAction.REPLACE: "M",
        StructuralAction.REPEAL: "K",
        StructuralAction.INSERT: "L",
        StructuralAction.RENUMBER: "S",
        StructuralAction.HEADING_REPLACE: "M",
        StructuralAction.META: "M",
        StructuralAction.TEXT_PATCH: "M",
    }
    for vg in clause_ast.verb_groups:
        # VerbGroup.verb is a shared StructuralAction enum.
        if isinstance(vg.verb, StructuralAction):
            verb_code: str | None = verb_map.get(vg.verb)
            if verb_code is None:
                raise ValueError(
                    "_derive_parsed_ops_from_ast received a StructuralAction with "
                    f"no verb-code mapping: verb={vg.verb!r}. verb_map must be "
                    "exhaustive over StructuralAction — add the new member explicitly."
                )
            verb = verb_code
        else:
            verb = str(vg.verb)
        for node in vg.nodes:
            _node_to_ops(node, verb, "", "")

    return ops


def _project_move_fields_from_resolved(
    ops: list[ParsedOp],
    resolved: "_ResolvedSurfaceClauseType | None",
) -> list[ParsedOp]:
    """Keep the compatibility ParsedOp projection bound to the resolved carrier.

    ``ClauseAST.RefAmend`` intentionally has no jurisdiction-local move rider.
    The resolved FI target does, so the lossy compatibility projection must be
    stamped from that typed carrier rather than reparsing the source clause.
    """
    if resolved is None:
        return ops
    # A lowerer failure deliberately leaves an empty ClauseAST while retaining
    # the resolved surface for diagnostics.  There is no compatibility op to
    # project in that residual path; preserve the existing parse diagnostic
    # instead of turning it into a carrier-length exception.
    if not ops:
        return ops
    from lawvm.finland.johtolause import _resolved_move_clause_carriers

    carriers = _resolved_move_clause_carriers(resolved)
    if not carriers:
        return ops
    if len(carriers) != len(ops):
        raise RuntimeError(
            "ParsedOp move carrier length mismatch: "
            f"{len(carriers)} resolved structural nodes vs {len(ops)} ParsedOps"
        )
    projected: list[ParsedOp] = []
    for op, (kind, destination) in zip(ops, carriers, strict=True):
        if kind is None or destination is None:
            projected.append(op)
            continue
        destination_labels = dict(destination.path)
        projected.append(
            replace(
                op,
                renumber_dest_chapter=destination_labels.get(
                    "chapter", op.renumber_dest_chapter
                ),
                renumber_dest_part=destination_labels.get(
                    "part", op.renumber_dest_part
                ),
                move_clause_target_unit_kind=kind,
            )
        )
    return projected


def parse_to_ops(tokens: list[Token]) -> list[ParsedOp]:
    """Parse a filtered token stream into a flat ``ParsedOp`` list.

    Backward-compatibility bridge for callers (chiefly the legacy-parser
    reference tests) that already hold a token stream rather than raw text.
    New callers should use :func:`parse_clause`, which takes text.

    Path:
        tokens -> surface_parse.parse() -> SurfaceClause
        -> resolve_surface_clause() -> ResolvedSurfaceClause
        -> lower_to_clause_ast() -> ClauseAST
        -> _derive_parsed_ops_from_ast() -> list[ParsedOp]
    """
    from lawvm.finland.johtolause.surface_parse import parse as _parse
    from lawvm.finland.johtolause.surface_resolve import resolve_surface_clause
    from lawvm.finland.johtolause.lower_clause_ast import lower_to_clause_ast

    surface_clause = _parse(tokens)
    # Mirror the parse_clause() contract: a known-pipeline RuntimeError is
    # surfaced as a self-evidencing error rather than degraded to empty output
    # (an empty op list is indistinguishable from "nothing to parse" and would
    # silently mask a resolve/lower divergence).  Programming bugs (TypeError,
    # AttributeError, …) propagate untouched.  This is the backward-compat
    # bridge; callers wanting a non-fatal residual channel use parse_clause().
    try:
        resolved = resolve_surface_clause(surface_clause)
    except RuntimeError as exc:
        raise RuntimeError(
            f"parse_to_ops: surface_resolve failed: {type(exc).__name__}: {exc}"
        ) from exc
    try:
        clause_ast = lower_to_clause_ast(resolved)
    except RuntimeError as exc:
        raise RuntimeError(
            f"parse_to_ops: clause_ast lowering failed: {type(exc).__name__}: {exc}"
        ) from exc
    return _project_move_fields_from_resolved(
        _derive_parsed_ops_from_ast(clause_ast), resolved
    )


# ═══════════════════════════════════════════════════════════════════════
# Text amend extraction (regex-based, like meta_parse)
# ═══════════════════════════════════════════════════════════════════════

_TEXT_AMEND_QUOTE = '"\u201c\u201d\u2018\u2019\u00ab\u00bb'

# A numeric amendment is a member of the same typed text-amend family as a
# ``sana`` replacement, but Finnish sources also use ``luku``/``numero`` and
# occasionally the doubled-ASCII quote form ``''4000''``.  Keep this grammar
# bounded and explicit: units, decimals, and free prose are deliberately not
# admitted here and remain typed text-patch residuals.
_TEXT_AMEND_QUOTED_VALUE = (
    r'(?:['
    + _TEXT_AMEND_QUOTE
    + r'][^'
    + _TEXT_AMEND_QUOTE
    + r']{1,400}['
    + _TEXT_AMEND_QUOTE
    + r']|\'\'[^\'\r\n]{1,400}\'\')'
)
# Keep this finite: the classifier is a prefilter and the typed parser owns
# the actual value.  ``strip()`` below removes the optional separator tail;
# the value validator still requires the normalized capture to be numeric.
_TEXT_AMEND_NUMERIC_VALUE = r"\d[\d \u00a0\u202f]{0,64}"
_TEXT_AMEND_VALUE = (
    rf"(?:{_TEXT_AMEND_QUOTED_VALUE}|{_TEXT_AMEND_NUMERIC_VALUE})"
)

_TEXT_AMEND_RE = compile_classifier_regex(
    r"(?>"
    r"(?P<sec>\d{1,4}[ \t\u00a0\u202f]{0,3}[a-z]?)[ \t\u00a0\u202f]{0,4}\u00a7"
    r"(?:"
    r":n[ \t\u00a0\u202f]{1,32}(?P<mom>\d{1,3})[ \t\u00a0\u202f]{1,32}"
    r"momenti(?:ssa|n)"
    r"(?>[ \t\u00a0\u202f]{1,32}(?P<kohta>\d{1,3})[ \t\u00a0\u202f]{1,32}"
    r"kohda(?:ssa|n))?"
    r"|:ss[a\u00e4]"
    r"|:n"
    r")"
    r"[ \t\u00a0\u202f]{1,32})?"
    r"(?>oleva[ \t\u00a0\u202f]{1,32})?"
    r"(?P<marker>sanat?|luku|numero)[ \t\u00a0\u202f]{1,32}"
    rf"(?P<old>{_TEXT_AMEND_VALUE})"
    r"[ \t\u00a0\u202f]{1,32}korvataan[ \t\u00a0\u202f]{1,32}"
    r"(?P<replacement_marker>sanalla|sanoilla|luvulla|numerolla)[ \t\u00a0\u202f]{1,32}"
    rf"(?P<new>{_TEXT_AMEND_VALUE})",
    re.IGNORECASE,
    classifier_id="fi.johtolause.text_amend_value_re",
)


def _unquote_text_amend_value(value: str) -> tuple[str, bool]:
    """Return a captured value and whether it used a supported quote pair."""
    stripped = value.strip()
    if len(stripped) >= 4 and stripped.startswith("''") and stripped.endswith("''"):
        return stripped[2:-2].strip(), True
    if len(stripped) >= 2 and stripped[0] in _TEXT_AMEND_QUOTE:
        return stripped[1:-1].strip(), True
    return stripped, False


def _is_numeric_amend_value(value: str) -> bool:
    folded = " ".join(value.replace("\u00a0", " ").replace("\u202f", " ").split())
    return bool(re.fullmatch(r"\d(?:[\d ]*\d)?", folded))


def _extract_text_amend_clauses(text: str) -> list[Any]:
    """Extract text amendment clauses from johtolause text."""
    from lawvm.finland.johtolause.surface_model import (
        SurfaceTargetRef,
        SurfaceTextAmend,
        SurfaceSubRef,
        SurfaceWitness,
        TargetKind,
    )

    if not text:
        return []
    results: list[Any] = []
    for m in _TEXT_AMEND_RE.finditer(text):
        sec = re.sub(r"\s+", "", (m.group("sec") or "").strip())  # "5 a" → "5a"
        mom_str = m.group("mom")
        kohta_str = m.group("kohta")
        marker = m.group("marker").casefold()
        replacement_marker = m.group("replacement_marker").casefold()
        old_text, old_quoted = _unquote_text_amend_value(m.group("old"))
        new_text, new_quoted = _unquote_text_amend_value(m.group("new"))
        is_numeric = marker in {"luku", "numero"}
        replacement_is_numeric = replacement_marker in {"luvulla", "numerolla"}
        # Marker and replacement inflection are an owned pair.  Reject mixed
        # forms instead of silently turning a malformed clause into a word
        # replacement or a global numeric patch.
        if is_numeric != replacement_is_numeric:
            continue
        if is_numeric:
            if not _is_numeric_amend_value(old_text) or not _is_numeric_amend_value(new_text):
                continue
            rule_id = "fi.text_amend_luku"
        else:
            if not old_quoted or not new_quoted:
                continue
            rule_id = "fi.text_amend_sana"
        target = None
        if sec:
            sub_refs: tuple[Any, ...] = ()
            if mom_str and mom_str.isdigit():
                item = kohta_str if kohta_str else ""
                sub_refs = (SurfaceSubRef(momentti=int(mom_str), item=item),)
            target = SurfaceTargetRef(
                kind=TargetKind.SECTION,
                label=sec,
                sub_refs=sub_refs,
                witness=SurfaceWitness(rule_id="fi.text_amend_target"),
            )
        results.append(
            SurfaceTextAmend(
                target=target,
                old_text=old_text,
                new_text=new_text,
                witness=SurfaceWitness(rule_id=rule_id),
            )
        )
    return results


def _inject_meta_nodes(
    surface_clause: "_SurfaceClauseType",
    meta_nodes: "Sequence[_SurfaceNodeType]",
) -> "_SurfaceClauseType":
    from lawvm.finland.johtolause.surface_model import (
        SurfaceClause as _SC,
        SurfaceVerbGroup as _SVG,
        VerbKind as _VK,
    )

    meta_tuple = tuple(meta_nodes)
    vgs = surface_clause.verb_groups
    if vgs:
        last_vg = vgs[-1]
        new_last = _SVG(verb=last_vg.verb, nodes=last_vg.nodes + meta_tuple)
        new_vgs = vgs[:-1] + (new_last,)
    else:
        new_vgs = (_SVG(verb=_VK.MUUTTAA, nodes=meta_tuple),)
    return _SC(
        verb_groups=new_vgs,
        source_text=surface_clause.source_text,
        consumed_count=surface_clause.consumed_count,
    )


# ═══════════════════════════════════════════════════════════════════════
# Feature derivation
# ═══════════════════════════════════════════════════════════════════════


def derive_features(text: str, ops: list[ParsedOp]) -> frozenset[str]:
    """Derive feature tags from raw johtolause text and its ParsedOps.

    Returns a frozenset of string feature tags compatible with the curated
    test feature vocabulary.
    """
    from lawvm.finland.johtolause.lexer import tokenize

    raw_tokens = tokenize(text)
    raw_cats = frozenset(t.cat for t in raw_tokens)
    raw_text = " ".join((t.text or "").lower() for t in raw_tokens)

    features: set[str] = set()
    if "NUMERO" in raw_cats:
        features.add("renumber")
    if re.search(r"mainit(?:un|tu)\s+pykäl(?:än|ä)", raw_text):
        features.add("backref_singular")
    if re.search(r"mainitt(?:ujen|ut)\s+pykäl(?:ien|ät)", raw_text):
        features.add("backref_plural")
    for op in ops:
        verb_names = {"M": "verb_muuttaa", "K": "verb_kumota", "L": "verb_lisata", "S": "verb_siirtaa"}
        if op.verb in verb_names:
            features.add(verb_names[op.verb])
        # leaf_kind() is the exhaustive TargetKind lowering helper; the
        # feature tag is uniformly "{leaf}_ref" across all 5 members.
        features.add(f"{op.typed_kind.leaf_kind()}_ref")
        if op.momentti:
            features.add("sub_ref_momentti")
            features.add("sub_ref")
        if op.item:
            features.add("sub_ref_kohta")
            features.add("sub_ref")
        if op.facet == FacetKind.HEADING:
            features.add("sub_ref_otsikko")
            features.add("otsikko")
            features.add("sub_ref")
        elif op.facet == FacetKind.INTRO:
            features.add("sub_ref_johd")
            features.add("johdantokappale")
            features.add("sub_ref")
        if op.chapter:
            features.add("chapter_ctx_propagation")
        if op.part:
            features.add("part_ctx")

    if len(set(op.verb for op in ops)) > 1:
        features.add("multi_verb_group")
    if len(ops) > 1:
        features.add("conj_target_list")
    if "CITE" in raw_cats:
        features.add("split_citation")

    return frozenset(features)
