"""Single-pass, typed recognizer for the first Polish amendment families.

The recognizer uses bounded module-scope regexes only as lexical prefilters and
then constructs explicit target/payload carriers.  An unrecognised or
ambiguous clause becomes a residual with its source text; it is never silently
discarded and never lowered from a late raw-text fallback.
"""

import re
from dataclasses import dataclass, replace
from collections.abc import Iterable, Mapping, Sequence

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.poland.amendment_ast import (
    PLAmendmentInstruction,
    PLAmendmentParseResult,
    PLAmendmentProgram,
    PLCompoundMember,
    PLCompoundOperation,
    PLInstructionKind,
    PLParserDisposition,
    PLParserResidual,
    PLScopeConfidence,
    PLSourceClause,
    PLSourceSpan,
    PLTargetKind,
    PLTargetCitationBoundary,
    PLTargetListMember,
    PLTargetRef,
    PLTextEdit,
    PLTextPayload,
)
from lawvm.poland.drafting_rules import PLDraftingPolicy, PLDraftingPolicyId
from lawvm.poland.sources import PolandActMetadata

POLAND_AMENDMENT_PARSER_SCHEMA = "lawvm.poland.amendment_parser.v1"
POLAND_PAIRED_PARAGRAPH_REPLACEMENT_RULE = "POLAND.AST.REPLACE_LIST_QUOTED_PARAGRAPHS"
POLAND_TEXT_INSERT_AFTER_WORDS_RULE = "POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS"
POLAND_DECLARED_SCOPE_AMBIGUOUS = "POLAND.AST.DECLARED_SCOPE_AMBIGUOUS"
POLAND_GOVERNING_CHAPEAU_UNPROVED = "POLAND.AST.GOVERNING_CHAPEAU_UNPROVED"

# These patterns only answer "could this clause belong to a known family?".
# Captures are validated by the typed scanners below before an instruction is
# admitted.  Quantifiers are bounded as required by the regex safety contract.
_FAMILY_PREFILTER_RE = compile_classifier_regex(
    r"(?:otrzym(?:uje|ują)\s+brzmienie|dodaje\s+si[eę]|uchyla\s+si[eę]|"
    r"skre[sś]la\s+si[eę]|zast[eę]puje\s+si[eę]|wstawia\s+si[eę]|"
    r"oznacza\s+si[eę])",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.family_prefilter",
)

# The older exact-text productions still use this conservative prefix filter.
_CONDITIONAL_INTRODUCER_RE = compile_classifier_regex(
    r"\b(?:je[żz]eli|je[śs]li|gdy(?:by)?|pod\s{1,8}warunkiem|w\s{1,8}(?:razie|przypadku))\b",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.conditional_introducer",
)

def poland_amendment_marker_start(text: str) -> int | None:
    """Locate the first candidate amendment verb, before its payload."""
    match = _FAMILY_PREFILTER_RE.search(text)
    return match.start() if match is not None else None


def _negates_amendment_marker(text: str, start: int) -> bool:
    while start and text[start - 1].isspace():
        start -= 1
    return text[max(0, start - 3):start].casefold() == "nie" and (
        start == 3 or not (text[start - 4].isalnum() or text[start - 4] == "_")
    )


_TARGET_TOKEN_RE = compile_classifier_regex(
    # The corpus uses both abbreviated and full-form target nouns.  Keep the
    # lexical variants in the one canonical target scanner; downstream
    # productions still validate level/order/parent scope before admission.
    r"(?P<marker>art(?:yku[lł]|ykul|ykule|ykułu|ykułem)?|rozdzia(?:[lł]|le)|rozdz|dziale|"
    r"ust(?:ępy|ęp|epy|ep)?|"
    r"pkt|punkt(?:y)?|ppkt|podpunkt(?:y)?|lit|poz|§)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])\s{0,8}\.?\s{0,8}"
    r"(?:\((?P<label_paren>[0-9A-Za-z][0-9A-Za-z.]{0,11})\)|"
    r"(?P<label>[0-9A-Za-z][0-9A-Za-z.]{0,11}))",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.target_token",
)
_LOCAL_HEADING_SELECTOR_RE = compile_classifier_regex(
    r"(?:\b(?:tabel[aię]|kolumn[aeę]|kolumnie|części|część)(?: [IVXLCDM]{1,8}| [0-9]{1,4})?+"
    r"|^[a-z]\) [0-9]{1,4}\.[0-9]{1,4}\.?)\Z",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.local_heading_selector",
)
_FULL_FORM_TARGET_LABEL_RE = compile_classifier_regex(
    r"^[0-9][0-9A-Za-z.]{0,11}$",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.full_form_target_label",
)
_INSERT_TARGET_PLURAL_TAIL_RE = compile_classifier_regex(
    r"(?:,|\b(?:i|oraz)\b)\s{0,8}\(?[0-9][0-9A-Za-z.]{0,11}\)?",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_target_plural_tail",
)
_PUBLICATION_CITATION_RE = compile_classifier_regex(
    r"\bDz\.?\s{0,8}Ust\.?\s{0,8}Rz\.?\s{0,8}P\.?"
    r"|\bDz\.?\s{0,8}Ust\.?",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.publication_citation_boundary",
)
_RANGE_TARGET_RE = compile_classifier_regex(
    r"(?P<marker>art(?:yku[lł])?|ust|pkt|ppkt|lit|§)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])\s{0,8}\.?\s{0,8}"
    r"(?P<start>[0-9A-Za-z][0-9A-Za-z.]{0,11})\s{0,8}"
    r"(?:[-–—]|\bdo\b)\s{0,8}"
    r"(?P<end>[0-9A-Za-z][0-9A-Za-z.]{0,11})",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.range_target_prefilter",
)
_ENUM_MEMBER_RE = compile_classifier_regex(
    r"(?P<label>[0-9]{1,4})\s*\)",
    classifier_id="pl.amendment_parser.enumerated_member",
)
_QUOTED_RE = compile_classifier_regex(
    r"„(?P<polish>[^”]{1,400})”|\"(?P<ascii>[^\"]{1,400})\"",
    classifier_id="pl.amendment_parser.quoted_payload",
)
_SOURCE_QUOTE_RE = compile_classifier_regex(r'[„"«]', classifier_id="pl.amendment_parser.source_quote")
_SOURCE_QUOTE_END = {"„": "”", '"': '"', "«": "»"}
_REPLACE_WORDS_RE = compile_classifier_regex(
    # ``wstawia się ... słowa`` is the same exact-text replacement family as
    # ``zastępuje się wyrazy``; the typed quoted-payload branch still admits
    # only the exactly-two-payload shape.
    r"(?:zast[eę]puje\s+si[eę]\s+wyraz(?:y|em|ami)?|wstawia\s+si[eę])",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.replace_words",
)
_INSERT_WORDS_RE = compile_classifier_regex(
    # ``przecinek oraz wyrazy`` is a source-attested exact-text insertion
    # construction; it must reach the typed quoted-payload branch instead of
    # falling through to the generic structural ``dodaje się`` marker.
    r"dodaje\s+si[eę]\s+(?:wyraz(?:y|ami)?|przecinek\s+oraz\s+wyraz(?:y|ami)?)",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_words",
)
_INSERT_AFTER_WORDS_RE = compile_classifier_regex(
    # ``po wyrazach „anchor” dodaje się wyrazy „new”`` and the historical
    # marker-before-anchor ordering are exact text insertion candidates.  The
    # typed helper below proves the quote cardinality and local grammar;
    # this regex is only a bounded lexical prefilter.
    r"po[ ]{1,8}wyraz(?:ie|ach|u|ami|em|ów)?"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])[ ]{0,8}:?",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_after_words",
)
_INSERT_AFTER_WORDS_VERB_RE = compile_classifier_regex(
    r"(?:dodaje|wstawia)\s{1,8}si[eę]\b",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_after_words_verb",
)
_PAIRED_PARAGRAPH_REPLACEMENT_RE = compile_classifier_regex(
    r"\bust\.?\s{1,8}(?P<first>[1-9][0-9]{0,3})\s{1,8}i\s{1,8}"
    r"(?P<second>[1-9][0-9]{0,3})\s{1,8}otrzymują\s{1,8}brzmienie\b",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.paired_paragraph_replacement",
)
_QUOTED_PARAGRAPH_LABEL_RE = compile_classifier_regex(
    r"(?P<label>[1-9][0-9]{0,3})[.)]\s{1,8}",
    classifier_id="pl.amendment_parser.quoted_paragraph_label",
)
_INSERT_AT_END_RE = compile_classifier_regex(
    # ``na końcu dodaje się wyrazy/zdanie ...`` and the witnessed inverse
    # ordering are exact terminal-text insertion candidates.  This is only a
    # bounded lexical prefilter; the helper below proves one quote, one
    # insertion marker, an explicit operand noun, and the target chain.
    r"na[ ]{1,8}końcu|dodaje[ ]{1,8}si[eę][ ]{1,8}na[ ]{1,8}końcu",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_at_end",
)
_CITATION_NOUN_RE = compile_classifier_regex(
    r"\bpowołani(?:e|a|em|u)\b",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.citation_noun",
)
_CITATION_REPLACE_MARKER_RE = compile_classifier_regex(
    r"zast[eę]puje\s+si[eę]",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.citation_replace_marker",
)
_DELETE_WORDS_RE = compile_classifier_regex(
    # ``uchyla się wyrazy`` is a source-attested exact deletion idiom in
    # table/list amendments.  It is deliberately admitted here, before the
    # generic repeal marker, so the quoted payload cannot be reinterpreted as
    # a whole-unit repeal or silently dropped when its containing target is
    # absent.  The typed branch below still requires an exact quoted payload
    # and an explicit target (or a caller-owned scope).
    r"(?:skre[sś]la|usuwa|uchyla)\s+si[eę]\s+"
    r"(?:końcowe\s+wyraz(?:y|ami)?|wyraz(?:y|ami)?|"
    r"słowo|słowa|słowem|zdanie|zdania|cyfrę|cyfry)",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.delete_words",
)
_DELETE_WORDS_PREFIX_NOUN_RE = compile_classifier_regex(
    # Historical Polish drafting also puts the quoted operand before the
    # action marker: ``wyrazy: „...” skreśla się``.  This is only a lexical
    # prefilter; the typed production below proves one quote, one marker, and
    # one monotone target chain before admitting a text edit.
    r"(?:wyraz|wyrazy|wyrazem|wyrazami|wyrażenie|wyrażenia|"
    r"określenie|określenia|powołanie|powołania)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])[ ]{0,8}:?",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.delete_words_prefix_noun",
)
_DELETE_WORDS_AFTER_QUOTE_RE = compile_classifier_regex(
    r"skre[sś]la[ ]{1,8}si[eę]",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.delete_words_after_quote",
)
_PUNCTUATION_RE = compile_classifier_regex(
    r"(?P<old>kropk(?:ę|a|ą)|średnik(?:iem|a)?|przecinek|przecinkiem|przecinka)\s+"
    r"zast[eę]puje\s+si[eę]\s+"
    r"(?P<new>kropk(?:ę|a|ą)|średnik(?:iem|a)?|przecinek|przecinkiem|przecinka)",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.punctuation_replacement",
)
_PUNCTUATION_TEXT_INSERT_NOUN_RE = compile_classifier_regex(
    r"\s{0,8}(?:słowo|słowa|wyraz|wyrazy|wyrazu|wyrazów|"
    r"wyrażenie|wyrażenia|zdanie|zdania)\s{0,8}:?[ \t]{0,8}",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.punctuation_text_insert_noun",
)
_REN_NUMBER_RE = compile_classifier_regex(
    r"(?:dotychczas(?:ową|owe|owy)[^:]{0,180}?|oznacza[ ]{1,8}si[eę])"
    r"(?:jako|numerem)[ ]{1,8}"
    r"(?P<marker>art(?:yku[lł])?|rozdzia[lł]|rozdz|ust|pkt|ppkt|lit|§)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])\s{0,8}\.?(?:\s{0,8})"
    r"(?P<label>[0-9A-Za-z][0-9A-Za-z.]{0,11})",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.renumber",
)
_REN_EXISTING_UNIT_RE = compile_classifier_regex(
    r"dotychczasowy\s{1,8}"
    r"(?P<source_marker>art(?:yku[lł])?|rozdzia[lł]|rozdz|ust|pkt|ppkt|lit|§)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])\s{0,8}\.?(?:\s{0,8})"
    r"(?P<source_label>[0-9A-Za-z][0-9A-Za-z.]{0,11})"
    r"[^:]{0,400}?(?P<operator>oznacza\s{1,8}si[eę]\s{1,8}jako)\s{1,8}"
    r"(?P<destination_marker>art(?:yku[lł])?|rozdzia[lł]|rozdz|ust|pkt|ppkt|lit|§)"
    r"(?![A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])\s{0,8}\.?(?:\s{0,8})"
    r"(?P<destination_label>[0-9A-Za-z][0-9A-Za-z.]{0,11})",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.renumber_existing_unit",
)
_COMPOUND_RENUMBER_INSERT_RE = compile_classifier_regex(
    r"(?:dotychczasową\s{1,8}treść|dotychczasowe\s{1,8}brzmienie)"
    r"\s{1,8}oznacza\s{1,8}si[eę]\s{1,8}jako\s{1,8}"
    r"(?P<destination_marker>ust|§)\s{0,8}\.?(?:\s{0,8})"
    r"(?P<destination_label>[0-9]{1,4})\s{1,12}(?:i|oraz)\s{1,12}"
    r"dodaje\s{1,8}si[eę]\s{1,8}"
    r"(?P<insert_marker>ust|§)\s{0,8}\.?(?:\s{0,8})"
    r"(?P<insert_label>[0-9]{1,4})",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.compound_renumber_insert",
)
_PAYLOAD_UNIT_LABEL_RE = compile_classifier_regex(
    r"^\s*(?P<label>[0-9]{1,4})\s*[.)]",
    classifier_id="pl.amendment_parser.compound_renumber_payload_label",
)
_PAYLOAD_SECTION_LABEL_RE = compile_classifier_regex(
    r"^\s*§\s*(?P<label>[0-9]{1,4})\s*[.)]",
    classifier_id="pl.amendment_parser.compound_renumber_section_payload_label",
)
_REPEAL_MARKER_RE = compile_classifier_regex(
    r"(?:uchyla|skre[sś]la)\s+si[eę]",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.repeal_marker",
)
_REPLACE_MARKER_RE = compile_classifier_regex(
    r"otrzym(?:uje|ują)\s+brzmienie",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.replace_marker",
)
_INSERT_MARKER_RE = compile_classifier_regex(
    r"dodaje\s+si[eę]",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.insert_marker",
)
_POSITION_CONTEXT_RE = compile_classifier_regex(
    r"(?:\bpo|\bsi[eę])\s{1,8}$",
    re.IGNORECASE,
    classifier_id="pl.amendment_parser.position_context",
)

_KIND_RANK: dict[PLTargetKind, int] = {
    PLTargetKind.BOOK: 10,
    PLTargetKind.TITLE: 20,
    PLTargetKind.DIVISION: 30,
    PLTargetKind.CHAPTER: 40,
    PLTargetKind.SUBCHAPTER: 50,
    PLTargetKind.ARTICLE: 60,
    # ``§`` is a top-level unit in regulations, but Polish amendment
    # formulas also use it as a child of an explicit article (``art. 833
    # w § 2``).  Keep it just below article in the source-order lattice so
    # that this proven compound target is admitted while same-level article
    # or paragraph lists remain non-monotone and therefore residual.
    PLTargetKind.SECTION: 65,
    PLTargetKind.PARAGRAPH: 70,
    PLTargetKind.POINT: 80,
    PLTargetKind.SUBPOINT: 90,
    PLTargetKind.LETTER: 100,
    PLTargetKind.POSITION: 105,
    PLTargetKind.DASH: 110,
    PLTargetKind.DOUBLE_DASH: 120,
    PLTargetKind.ANNEX: 5,
}


class PLAmendmentParseError(ValueError):
    """Raised only for invalid parser API inputs, not source residuals."""


class PLDeclaredScopeParseError(PLAmendmentParseError):
    """A declared chapeau could not establish the requested scope."""

    def __init__(
        self, *, source_text: str, reason: str, rule_id: str = POLAND_DECLARED_SCOPE_AMBIGUOUS,
    ) -> None:
        self.rule_id = rule_id
        self.source_text = source_text[:400]
        self.reason = reason[:400]
        super().__init__(
            f"{self.rule_id}: {self.reason}; source={self.source_text!r}"
        )


@dataclass(frozen=True, slots=True)
class _TargetToken:
    kind: PLTargetKind
    label: str
    start: int
    end: int
    source_text: str


@dataclass(frozen=True, slots=True)
class _CitationPayloadWitness:
    """Typed proof that one quoted citation contains no prose.

    Polish citation operands commonly abbreviate a same-level list after one
    marker (``ust. 1, 2 i 4``) or a bounded numeric range (``ust. 1-4``).
    The witness keeps those continuation labels separate from the raw quote;
    the replacement operation still carries the exact source payload and does
    not derive replay authority from this surface representation.
    """

    tokens: tuple[_TargetToken, ...]
    continuation_labels: tuple[str, ...]
    source_span: PLSourceSpan
    source_text: str


@dataclass(frozen=True, slots=True)
class _EnumeratedPayloadSegment:
    label: int
    start: int
    end: int
    source_text: str


_TARGET_CITATION_BOUNDARY_RULE = "POLAND.AST.TARGET_CITATION_BOUNDARY"


def _publication_citation_spans(
    text: str,
    *,
    start: int,
    end: int,
) -> tuple[tuple[int, int], ...]:
    """Locate bounded publication-citation spans outside quoted payloads."""

    quoted_spans = tuple(
        (match.start(), match.end())
        for match in _QUOTED_RE.finditer(text, start, end)
    )
    return tuple(
        (match.start(), match.end())
        for match in _PUBLICATION_CITATION_RE.finditer(text, start, end)
        if not any(
            quoted_start < match.end() and match.start() < quoted_end
            for quoted_start, quoted_end in quoted_spans
        )
    )


def _target_citation_boundaries(
    text: str,
    *,
    start: int = 0,
    end: int | None = None,
) -> tuple[PLTargetCitationBoundary, ...]:
    """Build typed witnesses for target-like tokens inside publication cites."""

    limit = len(text) if end is None else end
    boundaries: list[PLTargetCitationBoundary] = []
    for citation_start, citation_end in _publication_citation_spans(
        text,
        start=start,
        end=limit,
    ):
        excluded_tokens: list[str] = []
        for token_match in _TARGET_TOKEN_RE.finditer(
            text,
            citation_start,
            citation_end,
        ):
            marker = token_match.group("marker")
            label = token_match.group("label") or token_match.group("label_paren")
            if marker is None or label is None:
                continue
            if _marker_kind(marker) is PLTargetKind.PARAGRAPH:
                excluded_tokens.append(token_match.group(0))
        if excluded_tokens:
            boundaries.append(
                PLTargetCitationBoundary(
                    rule_id=_TARGET_CITATION_BOUNDARY_RULE,
                    source_span=PLSourceSpan(citation_start, citation_end),
                    source_text=text[citation_start:citation_end],
                    excluded_target_tokens=tuple(excluded_tokens),
                    reason=(
                        "publication citation abbreviation contains a target-like "
                        "Ust. token; it is source evidence, not amendment scope"
                    ),
                )
            )
    return tuple(boundaries)


def _marker_kind(marker: str) -> PLTargetKind:
    normalized = marker.lower().rstrip(".")
    if normalized in {
        "art",
        "artykuł",
        "artykul",
        "artykule",
        "artykułu",
        "artykulem",
        "artykułem",
    }:
        return PLTargetKind.ARTICLE
    if normalized in {"rozdział", "rozdzial", "rozdziale", "rozdz"}:
        return PLTargetKind.CHAPTER
    if normalized == "dziale":
        return PLTargetKind.DIVISION
    if normalized in {"ust", "ustęp", "ustępy", "ustep", "ustepy"}:
        return PLTargetKind.PARAGRAPH
    if normalized in {"pkt", "punkt", "punkty"}:
        return PLTargetKind.POINT
    if normalized in {"ppkt", "podpunkt", "podpunkty"}:
        return PLTargetKind.SUBPOINT
    if normalized == "lit":
        return PLTargetKind.LETTER
    if normalized == "poz":
        return PLTargetKind.POSITION
    if normalized == "§":
        return PLTargetKind.SECTION
    raise PLAmendmentParseError(f"unsupported Polish target marker: {marker!r}")


def _full_form_target_label_is_valid(label: str) -> bool:
    """Validate a full-form target label after the bounded lexical prefilter."""

    if _FULL_FORM_TARGET_LABEL_RE.fullmatch(label) is None:
        return False
    components = label.casefold().split(".")
    if not 1 <= len(components) <= 4 or any(not component for component in components):
        return False
    for index, component in enumerate(components):
        if component.isdigit():
            if len(component) > 4:
                return False
            continue
        if index != len(components) - 1 or len(component) < 2:
            return False
        digit_count = len(component) - len(component.lstrip("0123456789"))
        suffix = component[digit_count:]
        if digit_count == 0 or not suffix.isalpha() or len(suffix) > 4:
            return False
        if digit_count > 4:
            return False
    return True


def _scan_target_tokens(
    text: str,
    *,
    start: int = 0,
    end: int | None = None,
    allow_positions: bool = False,
) -> tuple[_TargetToken, ...]:
    limit = len(text) if end is None else end
    citation_spans = _publication_citation_spans(text, start=start, end=limit)
    tokens: list[_TargetToken] = []
    for match in _TARGET_TOKEN_RE.finditer(text, start, limit):
        marker = match.group("marker")
        label = match.group("label") or match.group("label_paren")
        if marker is None or label is None:
            continue
        # A drafting sentence commonly writes ``art. 5. otrzymuje``.  The
        # trailing full stop is punctuation, not part of the legal label;
        # retain decimal dots inside labels such as ``6.2``.
        label = label.strip(".")
        if not label:
            continue
        normalized_marker = marker.casefold().rstrip(".")
        if normalized_marker in {
            "ustęp",
            "ustępy",
            "ustep",
            "ustepy",
            "punkt",
            "punkty",
            "podpunkt",
            "podpunkty",
        } and not _full_form_target_label_is_valid(label):
            # Full-form nouns are only admitted with a numeric/legal label.
            # In particular, ``ustęp następny`` is drafting prose, not a
            # typed target; retaining it as a residual avoids minting the
            # accidental label ``nast`` from the bounded lexical matcher.
            continue
        kind = _marker_kind(marker)
        if kind is PLTargetKind.PARAGRAPH and any(
            citation_start <= match.start() < citation_end
            for citation_start, citation_end in citation_spans
        ):
            # ``Dz. Ust. Rz. P.`` is an old publication citation.  Its
            # ``Ust. Rz.`` abbreviation resembles ``ust. 2`` but cannot name
            # a target.  The typed boundary is carried on the admitted
            # instruction by ``_parsed`` below; this scanner only applies the
            # lexical prefilter.
            continue
        if kind is PLTargetKind.POSITION and not allow_positions:
            # ``poz. N`` also occurs in publication citations.  It is admitted
            # only by the insertion production that proves the local
            # ``po/dodaje się`` position grammar; ordinary target scans must
            # not turn a citation into legal scope.
            continue
        if kind is PLTargetKind.POSITION and allow_positions:
            context = text[max(0, match.start() - 16) : match.start()]
            if _POSITION_CONTEXT_RE.search(context) is None:
                continue
        tokens.append(
            _TargetToken(
                kind=kind,
                label=label.lower(),
                start=match.start(),
                end=match.end(),
                source_text=match.group(0),
            )
        )
    return tuple(tokens)


def _target_ref_from_tokens(tokens: Sequence[_TargetToken]) -> PLTargetRef | None:
    """Build one explicit outer-to-inner chain from a token sequence."""

    if not tokens:
        return None
    current: PLTargetRef | None = None
    for token in tokens:
        if current is not None and _KIND_RANK[token.kind] <= _KIND_RANK[current.kind]:
            current = None
        current = PLTargetRef(
            kind=token.kind,
            label=token.label,
            parent=current,
            source_text=token.source_text,
        )
    return current


def _last_target_before(text: str, end: int) -> PLTargetRef | None:
    tokens = _scan_target_tokens(text, end=end)
    return _target_ref_from_tokens(tokens[-1:]) if tokens else None


def _target_chain_before(
    text: str,
    end: int,
    *,
    start: int = 0,
) -> PLTargetRef | None:
    return _target_ref_from_tokens(_scan_target_tokens(text, start=start, end=end))


def _target_chain_before_action(
    text: str,
    end: int,
    *,
    start: int = 0,
) -> PLTargetRef | None:
    """Resolve target tokens before an action, excluding quoted operands."""

    quoted = _QUOTED_RE.search(text, 0, end)
    return _target_chain_before(
        text,
        quoted.start() if quoted is not None else end,
        start=start,
    )


def _source_article_heading_end(
    text: str,
    *,
    source_article: str,
    source_heading: PLTargetRef | None = None,
    action_end: int,
    governing_act: PLSourceSpan | None = None,
) -> int:
    """Return the proven source-heading boundary, or zero.

    Flat ELI article/paragraph units often carry their own ``Art. N.`` or
    ``§ N.`` heading in the same text as an amendment to another unit.  The
    structural source label is the only authority allowed to identify that
    heading; without it the parser must retain the full target-token stream
    and may emit an ambiguity residual. Another unquoted target or the
    intervening governing act citation identifies the amendment body.
    """

    expected = source_article.strip().lower().rstrip(".")
    expected_kind = (
        source_heading.kind if source_heading is not None else None
    )
    if source_heading is not None:
        expected = source_heading.label.strip().lower().rstrip(".")
    if not expected:
        return 0
    first = _scan_target_tokens(text, end=action_end)
    if not first:
        return 0
    heading = first[0]
    if (
        heading.kind
        not in (
            {PLTargetKind.ARTICLE, PLTargetKind.SECTION}
            if expected_kind is None
            else {expected_kind}
        )
        or heading.label != expected
        or text[: heading.start].strip()
    ):
        return 0
    if (
        heading.source_text.endswith(".")
        and governing_act is not None
        and heading.end <= governing_act.start < governing_act.end <= action_end
    ):
        return heading.end
    quoted_spans = tuple(
        (match.start(), match.end()) for match in _QUOTED_RE.finditer(text, 0, action_end)
    )
    has_body_target = any(
        token.start >= heading.end
        and not any(start <= token.start < stop for start, stop in quoted_spans)
        for token in first[1:]
    )
    return heading.end if has_body_target else 0


def parse_poland_declared_scope(
    text: str, *, source_heading: PLTargetRef | None = None, complete_chapeau: bool = False,
) -> PLTargetRef | None:
    """Parse the typed target chapeau before a nested colon.

    This is a surface-to-AST helper for structural extraction.  It never
    emits an operation; callers must still parse each leaf clause and retain a
    residual when the scope is absent or ambiguous.
    """

    if not isinstance(text, str) or not text.strip():
        raise PLAmendmentParseError("scope text must be non-empty")
    clause = text.strip()
    syntax, _ = poland_source_quotations(clause)
    colon = syntax.rfind(":") if complete_chapeau else syntax.find(":")
    if colon < 0:
        if complete_chapeau:
            raise _unproved_chapeau(clause, "the governing wording has no admitted chapeau boundary")
        return None
    citation = poland_governing_citation(clause[:colon], {})
    printed = clause
    if citation is not None and citation.act_span is not None:
        printed = _without_governing_operand(clause, citation.act_span)
    syntax, _ = poland_source_quotations(printed)
    introduction = _INTRODUCES_CHANGES_RE.search(syntax, 0, colon)
    subject_end = colon if introduction is None else introduction.start()
    heading_end = 0
    if source_heading is not None:
        heading_tokens = _scan_target_tokens(printed, end=subject_end)
        token = heading_tokens[0] if heading_tokens else None
        if (
            token is not None and token.start == 0 and token.source_text.endswith(".")
            and token.kind is source_heading.kind and token.label == source_heading.label.casefold()
        ):
            heading_end = token.end
    structural = _StructuralFrame(printed, _after_source_enumerator(printed, heading_end))
    tokens = _scan_target_tokens(printed, start=structural.start, end=subject_end)
    subject_text = " ".join(printed[structural.start:subject_end].split())
    if complete_chapeau and (
        clause[colon + 1:].strip(" \t\r\n.;,")
        or introduction is not None and (
            " ".join(printed[introduction.end():colon].casefold().split())
            not in {"zmiany", "następujące zmiany", "zmiany następujące"}
        )
    ):
        raise _unproved_chapeau(clause, "the complete governing wording does not introduce a proved amendment group")
    if structural.subject(subject_end, tokens):
        return _target_ref_from_tokens(tokens)
    if subject_text.casefold() == "w załączniku":
        return PLTargetRef(kind=PLTargetKind.ANNEX, label="załącznik", source_text=subject_text)
    if (
        introduction is not None and not tokens
        and subject_text.casefold() in {"w ustawie", "w rozporządzeniu", "w dekrecie"}
    ):
        return None
    if len(tokens) > 1 and all(token.kind is tokens[0].kind for token in tokens) and (
        structural.subject(_token_span(printed, tokens[0]).end, tokens[:1])
        and _punctuation_only_tail(printed[:subject_end], _token_span(printed, tokens[-1]).end)
        and all(
            _target_list_connector_is_explicit(printed, start=_token_span(printed, left).end, end=right.start)
            for left, right in zip(tokens, tokens[1:], strict=False)
        )
    ):
        raise PLDeclaredScopeParseError(
            source_text=clause, reason="the explicit target list needs a compound scope carrier",
        )
    raise _unproved_chapeau(clause, "the whole governing subject could not be bound to the nested amendment")


def _unproved_chapeau(text: str, reason: str) -> PLDeclaredScopeParseError:
    return PLDeclaredScopeParseError(
        source_text=text, reason=reason, rule_id=POLAND_GOVERNING_CHAPEAU_UNPROVED,
    )


def _target_within_scope(target: PLTargetRef, scope: PLTargetRef) -> bool:
    target_chain = target.chain()
    scope_chain = scope.chain()
    return len(target_chain) >= len(scope_chain) and all(
        (actual.kind, actual.label) == (expected.kind, expected.label)
        for actual, expected in zip(target_chain, scope_chain, strict=False)
    )


def _scoped_target(
    local: PLTargetRef | None,
    scope: PLTargetRef | None,
) -> PLTargetRef | None:
    """Join a typed nested target to its structural parent scope."""

    if local is None or scope is None:
        return local or scope
    if _target_within_scope(local, scope):
        return local
    scope_chain = scope.chain()
    local_chain = local.chain()
    # An explicitly repeated outer article is authoritative for this clause;
    # a lower-level local target (paragraph/point/letter) inherits the parent.
    if _KIND_RANK[local_chain[0].kind] <= _KIND_RANK[scope_chain[-1].kind]:
        return local
    combined: PLTargetRef | None = None
    for component in (*scope_chain, *local_chain):
        combined = PLTargetRef(
            kind=component.kind,
            label=component.label,
            parent=combined,
            source_text=component.source_text,
        )
    return combined


_SUBJECT_LEADS = frozenset({"", "w", "we", "przepis", "przepisy"})
_SUBJECT_LINKS = frozenset({"", "w", "we"})


def _after_source_enumerator(text: str, start: int) -> int:
    leading = text[start:].lstrip()
    offset = len(text) - len(leading)
    for delimiter in (")", "."):
        label, separator, _ = leading[:8].partition(delimiter)
        if separator and (
            label.isdecimal()
            or delimiter == ")" and label.startswith("(") and label[1:].isdecimal()
            or delimiter == ")" and len(label) == 1 and label.isalpha()
            or delimiter == "." and len(label) == 1 and "A" <= label <= "Z"
        ):
            return offset + len(label) + 1
    return start


def _governing_operand_start(text: str, start: int) -> int:
    prefix = text[:start].rstrip()
    word = prefix.rsplit(maxsplit=1)[-1] if prefix else ""
    return len(prefix) - len(word) if word.casefold() in {"w", "we"} else start


def _without_governing_operand(text: str, operand: PLSourceSpan) -> str:
    start = _governing_operand_start(text, operand.start)
    return text[:start] + " " * (operand.end - start) + text[operand.end:]


def _token_span(text: str, token: _TargetToken) -> PLSourceSpan:
    end = token.end
    if token.kind is PLTargetKind.LETTER and not token.source_text.endswith(")") and text[end:end + 1] == ")":
        end += 1
    return PLSourceSpan(token.start, end)


@dataclass(frozen=True)
class _StructuralFrame:
    """Read a complete operative region around tokens owned by its production."""

    text: str
    start: int

    @classmethod
    def from_clause(
        cls, text: str, start: int, citation: "_PLGoverningCitation | None",
    ) -> "_StructuralFrame":
        if citation is not None and citation.act_span is not None and not citation.contains_quoted_title:
            text = _without_governing_operand(text, citation.act_span)
        return cls(text, _after_source_enumerator(text, start))

    def gaps(
        self, start: int, end: int, parts: Sequence[PLSourceSpan],
    ) -> tuple[str, ...] | None:
        if start > end:
            return None
        cursor = start
        gaps: list[str] = []
        for part in parts:
            if part.start < cursor or part.end > end:
                return None
            gaps.append(" ".join(self.text[cursor:part.start].casefold().split()))
            cursor = part.end
        gaps.append(" ".join(self.text[cursor:end].casefold().split()))
        return tuple(gaps)

    def subject(
        self, end: int, tokens: Sequence[_TargetToken], *, sibling: bool = False, whole: bool = False,
    ) -> bool:
        ranks = tuple(_KIND_RANK[token.kind] for token in tokens)
        if any(left >= right for left, right in zip(ranks, ranks[1:], strict=False)):
            return False
        gaps = self.gaps(self.start, end, tuple(_token_span(self.text, token) for token in tokens))
        if gaps is None or gaps[-1] not in {"", ".", ",", "ustawy", "konwencji"}:
            return False
        if sibling:
            if not tokens or gaps[-2] != "po":
                return False
            gaps = (*gaps[:-2], "", gaps[-1])
        if whole and (not tokens or gaps[-2] in {"w", "we"}):
            return False
        return gaps[0] in _SUBJECT_LEADS and all(gap in _SUBJECT_LINKS for gap in gaps[1:-1])


def _structural_frame_residual(
    *, clause: str, source_work_id: str, target_work_id: str, span: PLSourceSpan,
    rule_id: str = "POLAND.AST.STRUCTURAL_FRAME_UNPROVED",
) -> PLAmendmentParseResult:
    return _residual(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        span=span,
        rule_id=rule_id,
        reason="the complete operative wording does not establish the claimed structural change",
    )


def _bounded_structural_payload(
    text: str, separator: int, *, require_quoted: bool = False,
) -> PLTextPayload | None:
    start = separator + 1
    while start < len(text) and text[start].isspace():
        start += 1
    if start == len(text):
        return None
    if text[start] in _SOURCE_QUOTE_END:
        end = _source_quote_end(text, start)
        if end is None or text[end:].strip(" \t\r\n,;.:()"):
            return None
        start += 1
        end -= 1
    else:
        end = len(text.rstrip())
        frame, _ = poland_source_quotations(text[start:end])
        if (
            require_quoted or text[separator] == ";" or _SOURCE_QUOTE_RE.search(frame) is not None
            or poland_amendment_marker_start(frame) is not None
        ):
            # A second apparent operator without a delimited operand could
            # be a sibling instruction. Neither interpretation owns the text.
            return None
    wording = text[start:end]
    return PLTextPayload(text=wording, source_span=PLSourceSpan(start, end)) if wording.strip() else None


def _read_insertion_payload(
    text: str, colon: int, marker_end: int, token: _TargetToken | None = None, *,
    require_quoted: bool = False,
) -> PLTextPayload | None:
    if colon < marker_end:
        return None
    parts = (_token_span(text, token),) if token is not None else ()
    gaps = _StructuralFrame(text, marker_end).gaps(marker_end, colon, parts)
    if gaps is None or (token is not None and gaps[0] not in {"", "nowy", "nowa", "nowe", "nową"}):
        return None
    if gaps[-1] not in {"", "w brzmieniu", "o brzmieniu"}:
        return None
    return _bounded_structural_payload(text, colon, require_quoted=require_quoted)


def _payload_after_replacement_marker(
    text: str,
    family_end: int,
) -> PLTextPayload | None:
    """Extract a full-unit replacement payload from its source separator.

    The ordinary drafting form uses ``:`` after ``otrzymuje brzmienie``.
    A small historical lane instead uses ``;`` immediately before one Polish
    quoted payload.  Admit only that balanced, punctuation-tailed form; an
    unquoted semicolon or a mixed-action tail remains a residual.
    """

    separator = _replacement_separator(text, family_end)
    return _bounded_structural_payload(text, separator) if separator is not None else None


def _replacement_separator(text: str, family_end: int) -> int | None:
    start = family_end
    while start < len(text) and text[start].isspace():
        start += 1
    following = "następujące"
    if text[start:start + len(following)].casefold() == following:
        start += len(following)
        while start < len(text) and text[start].isspace():
            start += 1
    if start >= len(text) or text[start] not in ":;":
        return None
    return start


def _quoted_payloads(text: str) -> tuple[PLTextPayload, ...]:
    payloads: list[PLTextPayload] = []
    for match in _QUOTED_RE.finditer(text):
        quoted = match.group("polish")
        if quoted is None:
            quoted = match.group("ascii")
        if quoted is None:
            continue
        payloads.append(
            PLTextPayload(
                text=quoted,
                source_span=PLSourceSpan(match.start(), match.end()),
            )
        )
    return tuple(payloads)


def _source_quote_end(text: str, start: int) -> int | None:
    opening = text[start]
    closing = _SOURCE_QUOTE_END[opening]
    depth = 1
    for index in range(start + 1, len(text)):
        character = text[index]
        if character == closing:
            depth -= 1
            if depth == 0:
                return index + 1
        elif character == opening:
            depth += 1
    return None


def poland_source_quotations(text: str) -> tuple[str, tuple[PLSourceSpan, ...]]:
    """Retain quotation boundaries while masking their words for source syntax."""
    chunks: list[str] = []
    quotes: list[PLSourceSpan] = []
    cursor = 0
    while (opening := _SOURCE_QUOTE_RE.search(text, cursor)) is not None:
        start = opening.start()
        end = _source_quote_end(text, start)
        chunks.append(text[cursor:start])
        if end is None:
            chunks.append(text[start] + " " * (len(text) - start - 1))
            return "".join(chunks), tuple(quotes)
        chunks.append(" " * (end - start))
        quotes.append(PLSourceSpan(start, end))
        cursor = end
    chunks.append(text[cursor:])
    return "".join(chunks), tuple(quotes)


def _has_quoted_local_selector(
    frame: str, quotations: Sequence[PLSourceSpan], *, before: int,
) -> bool:
    """Recognize a heading that qualifies a local provision or table selector."""
    for quote in quotations:
        if quote.end > before:
            break
        prefix = frame[:quote.start].rstrip()
        if _LOCAL_HEADING_SELECTOR_RE.search(prefix):
            return True
        for marker in _TARGET_TOKEN_RE.finditer(prefix, max(0, len(prefix) - 64)):
            if marker.end() != len(prefix):
                continue
            leading = prefix[:marker.start()].rsplit(maxsplit=1)
            if not leading or leading[-1].casefold() in {"w", "we", "po", "do"}:
                return True
    return False


_TITLE_COMPARE_RE = compile_classifier_regex(
    r"[^0-9a-ząćęłńóśźż§]+", re.IGNORECASE,
    classifier_id="pl.amendment_parser.title_separators", enable_prefilter=False,
)
_NAMED_ACT_DATE_RE = compile_classifier_regex(
    r"\bz\s+dnia\s+(?P<day>[0-3]?[0-9])\s+"
    r"(?P<month>stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|"
    r"sierpnia|września|października|listopada|grudnia)\s+"
    r"(?P<year>(?:19|20)[0-9]{2})\s+r\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.named_act_date",
)
_PUBLICATION_MARKER_RE = compile_classifier_regex(
    r"\bdz\.? ?u(?:st)?\.?(?!\w)(?: r(?:z)?\.? p\.?(?!\w))?+",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.publication_marker",
)
_ORIGINAL_PUBLICATION_RE = compile_classifier_regex(
    r"(?:(?:z )?(?P<year>(?:19|20)[0-9]{2}) (?:r )?)?+"
    r"(?:nr (?P<issue>[0-9]{1,4}) )?+poz (?P<position>[0-9]{1,6})\b",
    classifier_id="pl.archive_pilot.original_journal_reference",
)
_ACT_NOUN = (
    r"(?:(?P<ustawa>ustaw(?:a|ie|y|ę|ą))|(?P<kodeks>kodeks(?:ie|u)?)|"
    r"(?P<dekret>dekre(?:t|cie|tu))|(?P<rozporzadzenie>rozporządzeni(?:e|u|a))|"
    r"(?P<ordynacja>ordynacj(?:a|i|ę))|(?P<prawo>praw(?:o|ie|a))|"
    r"(?P<statut>statu(?:t|cie|tu))|(?P<regulamin>regulamin(?:ie|u)?)|"
    r"(?P<instrument>instrument|instrumencie))"
)
_OPERATIVE_TARGET_INTRO_RE = compile_classifier_regex(
    r"\b(?:przepis\s+art\.?\s{0,3}[0-9]{1,3}|"
    r"(?:w|we|do)\s+(?:(?:art\.?|§)\s{0,3}[0-9]{1,3}|"
    rf"ust\.?\s{{0,3}}[0-9]{{1,3}}|ustępie|postanowieniach|{_ACT_NOUN}))\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.operative_target_intro",
)
_OPERATIVE_ACT_NAME_RE = compile_classifier_regex(
    rf"\b{_ACT_NOUN}\b",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.operative_act_name",
)
_DIRECT_NAMED_PROVISION_RE = compile_classifier_regex(
    rf"(?<!\w)(?:art\.?|ust\.?|pkt|§) ?[0-9]{{1,4}}[a-z]? (?={_ACT_NOUN}\b)",
    re.IGNORECASE,
    classifier_id="pl.archive_pilot.direct_named_provision",
)
_ACT_TITLE_SCOPE_RE = compile_classifier_regex(
    r"\b(?:w|we|po|do) (?:(?:art\.?|artykule|§|ust\.?|ustępie|pkt\.?|punkcie)"
    r" ?[0-9]{1,4}[a-z]?|lit\.? [a-z])(?!\w)",
    re.IGNORECASE, classifier_id="pl.archive_pilot.act_title_scope",
)
_ACT_TITLE_TEXT_OPERAND_RE = compile_classifier_regex(
    r"\b(?:po )?(?:wyraz(?:y|ie|ach)?|wyrażenie|określenie|słowo|słowa|zwrot|zdanie|tekst)[: ]{0,4}\Z",
    re.IGNORECASE, classifier_id="pl.archive_pilot.act_title_text_operand",
)
_OPERATIVE_TEXT_EDIT_RE = compile_classifier_regex(
    r"(?:zast[eę]puje|skre[sś]la|wstawia|dodaje) si[eę]\b",
    re.IGNORECASE, classifier_id="pl.archive_pilot.operative_text_edit",
)
_INTRODUCES_CHANGES_RE = compile_classifier_regex(
    r"wprowadza\s+si[eę]", re.IGNORECASE,
    classifier_id="pl.archive_pilot.introduces_changes",
)


@dataclass(frozen=True, slots=True)
class _PLOriginalJournal:
    year: int
    position: int
    issue: int | None

    def matches(self, metadata: PolandActMetadata) -> bool:
        # The archived Dziennik Ustaw series also carries historical citations
        # printed as "Dz. U. R. P.", e.g. the original journal of DU/1951/38.
        return (
            metadata.act_id.publisher == "DU"
            and metadata.act_id.year == self.year
            and metadata.act_id.position == self.position
            and (self.issue is None or metadata.volume == self.issue)
        )


@dataclass(frozen=True, slots=True)
class _PLGoverningCitation:
    target_ids: frozenset[str] = frozenset()
    act_span: PLSourceSpan | None = None
    contains_quoted_title: bool = False


_UNRESOLVED_GOVERNING_CITATION = _PLGoverningCitation()


def _normalise_title_for_match(value: str) -> str:
    return " ".join(_TITLE_COMPARE_RE.sub(" ", value.casefold()).split())


def _named_date_key(match: re.Match[str]) -> str:
    return f"{int(match['day'])} {match['month'].casefold()} {match['year']}"


def _read_original_journal(
    text: str, *, named_date: re.Match[str] | None,
) -> _PLOriginalJournal | None:
    coordinates = _ORIGINAL_PUBLICATION_RE.match(_normalise_title_for_match(text.replace("№", " Nr ")))
    if coordinates is None:
        return None
    year = coordinates["year"] or (named_date["year"] if named_date is not None else None)
    if year is None:
        return None
    issue = coordinates["issue"]
    return _PLOriginalJournal(int(year), int(coordinates["position"]), int(issue) if issue else None)


def _act_prefix_agrees(printed: str, archived: str, *, inflected_statute: bool) -> bool:
    if printed == archived:
        return True
    if not inflected_statute:
        return False
    # A printed locative adjective agrees with "w ustawie". ELI uses the
    # nominative, e.g. "karnej skarbowej" and "karna skarbowa" in DU/1975/234.
    nominative = (word[:-2] + "a" if word.endswith("ej") else word for word in printed.split())
    return " ".join(nominative) == archived


def poland_governing_citation(
    text: str, targets: Mapping[str, PolandActMetadata],
) -> _PLGoverningCitation | None:
    """Bind the printed date, complete title and original journal in one operand.

    None denotes a leaf with no act citation of its own. An empty target set
    denotes an explicit citation that did not establish any related act.
    """
    raw = text.strip()
    frame, quotations = poland_source_quotations(raw)
    verb = poland_amendment_marker_start(frame)
    introduces_changes = _INTRODUCES_CHANGES_RE.search(frame, 0, verb if verb is not None else len(frame))
    boundary = introduces_changes.start() if introduces_changes is not None else verb
    prefix = frame[:boundary]
    quotes = tuple(quote for quote in quotations if quote.end <= len(prefix))
    introductions = (
        match for pattern in (_DIRECT_NAMED_PROVISION_RE, _OPERATIVE_TARGET_INTRO_RE)
        if (match := pattern.search(prefix)) is not None
    )
    intro = min(introductions, key=lambda match: match.start(), default=None)
    if intro is None:
        if _NAMED_ACT_DATE_RE.search(prefix) and _OPERATIVE_ACT_NAME_RE.search(prefix):
            return _UNRESOLVED_GOVERNING_CITATION
        return None

    publication = _PUBLICATION_MARKER_RE.search(prefix, intro.end())
    operand_end = len(prefix)
    publication_end = len(prefix)
    if publication is not None:
        operand_end = prefix.rfind("(", intro.end(), publication.start())
        publication_end = prefix.find(")", publication.end())
        if operand_end < 0 or publication_end < 0 or prefix[operand_end + 1:publication.start()].strip():
            return _UNRESOLVED_GOVERNING_CITATION
        after_journal = prefix[publication_end + 1:]
        if _OPERATIVE_ACT_NAME_RE.search(after_journal) or _PUBLICATION_MARKER_RE.search(after_journal):
            return _UNRESOLVED_GOVERNING_CITATION
    named_act = _OPERATIVE_ACT_NAME_RE.search(prefix, intro.start(), operand_end)
    named_date = _NAMED_ACT_DATE_RE.search(prefix, named_act.end() if named_act is not None else intro.start(), operand_end)
    if named_act is not None and named_act.start() > intro.end() and raw[intro.end():named_act.start()].strip():
        return _UNRESOLVED_GOVERNING_CITATION
    if publication is None and named_date is None:
        if _has_quoted_local_selector(prefix, quotes, before=len(prefix)):
            if named_act is None:
                return None
            local = prefix[named_act.end():].strip().split(maxsplit=1)
            if len(local) == 2 and local[0].casefold() in {"w", "we", "po", "do"} and _TARGET_TOKEN_RE.match(local[1]):
                return None

    subject = named_date or named_act
    subject_end = subject.end() if subject is not None else intro.end()
    title_end = operand_end
    if publication is None:
        if verb is not None and _OPERATIVE_TEXT_EDIT_RE.match(frame, verb):
            cue_ends = (quote.start for quote in reversed(quotes)) if quotes else (len(prefix),)
            for cue_end in cue_ends:
                cue = _ACT_TITLE_TEXT_OPERAND_RE.search(prefix[subject_end:cue_end].rstrip())
                if cue is not None:
                    title_end = subject_end + cue.start()
                    break
        scope = _ACT_TITLE_SCOPE_RE.search(prefix, subject_end, title_end)
        if scope is not None and not any(scope.end() <= quote.start < title_end for quote in quotes):
            title_end = scope.start()
    title = _normalise_title_for_match(raw[subject_end:title_end]) if subject is not None else ""
    qualifier = (
        _normalise_title_for_match(raw[named_act.end():named_date.start()])
        if named_date is not None and named_act is not None else ""
    )
    if any(delimiter in prefix[intro.end():title_end] for delimiter in ('"', '„', '”', '«', '»')):
        return _UNRESOLVED_GOVERNING_CITATION
    title_quote = next((quote for quote in quotes if intro.end() <= quote.start < title_end), None)
    if title_quote is not None:
        if named_act is None and not raw[intro.end():title_quote.start].strip(" ,:."):
            return _UNRESOLVED_GOVERNING_CITATION

    act_span = None
    if named_act is not None:
        act_span = PLSourceSpan(named_act.start(), publication_end + 1 if publication else title_end)
    journal = None
    if publication is not None:
        if named_act is None and raw[intro.start():operand_end].strip() != intro.group().strip():
            return _UNRESOLVED_GOVERNING_CITATION
        journal = _read_original_journal(prefix[publication.end():publication_end], named_date=named_date)
        if journal is None:
            return _PLGoverningCitation(act_span=act_span, contains_quoted_title=title_quote is not None)
    elif not title:
        if named_date is not None or title_quote is not None:
            return _UNRESOLVED_GOVERNING_CITATION
        return None

    candidates: set[str] = set()
    act_kind = named_act.lastgroup if named_act is not None else None
    for target_work_id, metadata in targets.items():
        if metadata.act_id.canonical != target_work_id:
            continue
        if journal is not None and not journal.matches(metadata):
            continue
        metadata_title = _normalise_title_for_match(metadata.title)
        metadata_date = _NAMED_ACT_DATE_RE.search(metadata_title)
        metadata_act = _OPERATIVE_ACT_NAME_RE.match(metadata_title)
        target_subject = metadata_date or metadata_act
        target_title = metadata_title[target_subject.end():].strip() if target_subject is not None else metadata_title
        target_kind = metadata_act.lastgroup if metadata_act is not None else None
        if act_kind == "kodeks" and journal is not None and target_title.startswith("kodeks "):
            target_kind = "kodeks"
            target_title = target_title.removeprefix("kodeks ")
        if act_kind is not None and act_kind != target_kind:
            continue
        if named_date is not None and (
            metadata_date is None or _named_date_key(named_date) != _named_date_key(metadata_date)
        ):
            continue
        if qualifier:
            if metadata_act is None or metadata_date is None:
                continue
            target_qualifier = metadata_title[metadata_act.end():metadata_date.start()].strip()
            if not _act_prefix_agrees(
                qualifier, target_qualifier, inflected_statute=act_kind == "ustawa" and journal is not None,
            ):
                continue
        if title:
            if named_date is None and metadata_date is not None and journal is None:
                continue
            if title != target_title:
                continue
        candidates.add(target_work_id)
    return _PLGoverningCitation(frozenset(candidates), act_span, title_quote is not None)


def _outer_polish_quoted_payload(
    text: str,
    *,
    start: int,
) -> tuple[str, PLSourceSpan] | None:
    """Scan one balanced Polish quoted payload without a length cap.

    The ordinary quoted-payload prefilter is intentionally bounded because it
    is used across many source families.  Compound paragraph insertions often
    carry several paragraphs (and nested quotations) whose payload is longer
    than that prefilter's 400-character bound.  This small scanner owns only
    the quote envelope; the caller still validates the inserted labels and
    source-owned operation shape before lowering.
    """

    opening = text.find("„", start)
    if opening < 0:
        return None
    end = _source_quote_end(text, opening)
    if end is None:
        return None
    payload = text[opening + 1 : end - 1]
    return (payload, PLSourceSpan(opening, end)) if payload.strip() else None


def _plain_delete_words_list(text: str, marker_end: int) -> tuple[PLTextPayload, ...] | None:
    """Recognize only a source-enumerated ``X oraz Y`` delete list.

    The quoted payloads are still carried as typed edits; this predicate only
    proves that the material between them is the bounded conjunction/punctuation
    grammar, not that arbitrary prose means deletion.
    """

    matches = tuple(_QUOTED_RE.finditer(text, marker_end))
    if len(matches) < 2:
        return None
    pieces: list[str] = []
    cursor = marker_end
    for match in matches:
        pieces.append(text[cursor : match.start()])
        cursor = match.end()
    pieces.append(text[cursor:])
    between = " ".join(pieces)
    tail_tokens = (
        between.replace(",", " , ")
        .replace(";", " ; ")
        .replace(".", " . ")
        .split()
    )
    if any(token.casefold() not in {"oraz", "i", ",", ";", "."} for token in tail_tokens):
        return None
    payloads = _quoted_payloads(text)
    if len(payloads) != len(matches):
        return None
    return payloads


def _punctuation_symbol(token: str) -> str | None:
    normalized = token.casefold()
    if normalized.startswith("kropk"):
        return "."
    if normalized.startswith("średnik"):
        return ";"
    # The corpus uses both the nominative ``przecinek`` and the inflected
    # ``przecinkiem``/``przecinka`` forms in the same replacement formula.
    # Keep this lexical normalization inside the typed punctuation family;
    # an unknown token still remains a parser residual.
    if normalized.startswith(("przecinek", "przecink")):
        return ","
    return None


def _punctuation_only_tail(text: str, end: int) -> bool:
    """Prove a punctuation replacement is not hiding another action."""

    tail = text[end:].strip()
    return not tail or all(character in ";,." for character in tail)


def _span_for_clause(text: str, supplied: PLSourceSpan | None) -> PLSourceSpan:
    if supplied is None:
        return PLSourceSpan(0, len(text))
    return PLSourceSpan(supplied.start, supplied.end, supplied.unit)


def _instruction_id(source_work_id: str, span: PLSourceSpan, kind: PLInstructionKind) -> str:
    return f"{source_work_id}:pl:{span.unit}:{span.start}:{span.end}:{kind.value}"


def _residual(
    *,
    source_work_id: str,
    target_work_id: str,
    text: str,
    span: PLSourceSpan | None,
    rule_id: str,
    reason: str,
) -> PLAmendmentParseResult:
    residual = PLParserResidual(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=text,
        source_span=span,
        rule_id=rule_id,
        reason=f"{reason}; source={text[:400]!r}",
    )
    return PLAmendmentParseResult(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=text,
        residual=residual,
        disposition=PLParserDisposition.RESIDUAL,
    )


def _first_unquoted_range(
    text: str,
    *,
    start: int = 0,
    end: int,
) -> re.Match[str] | None:
    """Find a target range only in the unquoted source prefix."""

    quoted_spans = tuple((match.start(), match.end()) for match in _QUOTED_RE.finditer(text, 0, end))
    for match in _RANGE_TARGET_RE.finditer(text, start, end):
        if not any(start <= match.start() < stop for start, stop in quoted_spans):
            return match
    return None


def _scan_enumerated_payload_segments(
    text: str,
    *,
    start: int,
) -> tuple[_EnumeratedPayloadSegment, ...]:
    """Scan ``1) ...; 2) ...`` payload members at explicit separators.

    This is a source-language scanner, not a semantic fallback.  A member
    marker is admitted only at the beginning of the payload or after a
    semicolon/newline, and the caller must still prove ordered labels and
    complete cardinality against the target range.
    """

    syntax, _ = poland_source_quotations(text[start:])
    if _SOURCE_QUOTE_RE.search(syntax) is not None or poland_amendment_marker_start(syntax) is not None:
        return ()
    frame = " " * start + syntax
    cursor = start
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    first = _ENUM_MEMBER_RE.match(text, cursor)
    if first is None:
        return ()

    candidates: list[tuple[int, re.Match[str]]] = [(cursor, first)]
    search = first.end()
    while search < len(text):
        separator = frame.find(";", search)
        newline = frame.find("\n", search)
        positions = tuple(position for position in (separator, newline) if position >= 0)
        if not positions:
            break
        boundary = min(positions)
        candidate_start = boundary + 1
        while candidate_start < len(text) and text[candidate_start].isspace():
            candidate_start += 1
        candidate = _ENUM_MEMBER_RE.match(text, candidate_start)
        if candidate is None:
            search = boundary + 1
            continue
        candidates.append((candidate_start, candidate))
        search = candidate.end()

    segments: list[_EnumeratedPayloadSegment] = []
    for index, (member_start, marker) in enumerate(candidates):
        member_end = candidates[index + 1][0] if index + 1 < len(candidates) else len(text)
        source_text = text[member_start:member_end].strip()
        label = marker.group("label")
        if label is None or not source_text or source_text[marker.end() - member_start :].strip(" ;\n\t") == "":
            return ()
        segments.append(
            _EnumeratedPayloadSegment(
                label=int(label),
                start=member_start,
                end=member_end,
                source_text=source_text,
            )
        )
    return tuple(segments)


def _quoted_paragraph_segment(body: str, source: PLSourceSpan) -> _EnumeratedPayloadSegment | None:
    wording = body.strip()
    label = _QUOTED_PARAGRAPH_LABEL_RE.match(wording)
    if label is None or not wording[label.end():].strip():
        return None
    start = source.start + len(body) - len(body.lstrip())
    return _EnumeratedPayloadSegment(
        label=int(label["label"]), start=start, end=start + len(wording), source_text=wording,
    )


def _scan_quoted_paragraph_segments(
    text: str, *, start: int, member_spans: tuple[PLSourceSpan, ...],
) -> tuple[_EnumeratedPayloadSegment, ...]:
    segments: list[_EnumeratedPayloadSegment] = []
    if member_spans:
        quoted = _outer_polish_quoted_payload(text, start=start)
        if quoted is None or len(member_spans) != 2:
            return ()
        _, envelope = quoted
        if text[start:envelope.start].strip() or text[envelope.end:].strip(" \t\r\n,;."):
            return ()
        cursor = envelope.start + 1
        for member in member_spans:
            if member.unit != "char" or not cursor <= member.start < member.end < envelope.end:
                return ()
            if text[cursor:member.start].strip():
                return ()
            segment = _quoted_paragraph_segment(text[member.start:member.end], member)
            if segment is None:
                return ()
            segments.append(segment)
            cursor = member.end
        return tuple(segments) if not text[cursor:envelope.end - 1].strip() else ()

    cursor = start
    for _ in range(2):
        while cursor < len(text) and (text[cursor].isspace() or (segments and text[cursor] in ",;")):
            cursor += 1
        if text[cursor:cursor + 1] != "„":
            return ()
        quoted = _outer_polish_quoted_payload(text, start=cursor)
        if quoted is None:
            return ()
        body, envelope = quoted
        segment = _quoted_paragraph_segment(body, PLSourceSpan(envelope.start + 1, envelope.end - 1))
        if segment is None:
            return ()
        segments.append(segment)
        cursor = envelope.end
    return tuple(segments) if not text[cursor:].strip(" \t\r\n,;.") else ()


def _build_enumerated_compound_result(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_kind: PLTargetKind,
    target_labels: tuple[int, ...],
    parent: PLTargetRef | None,
    marker_text: str,
    payload_start: int | None,
    scope: PLTargetRef | None,
    rule_id: str,
    notes: tuple[str, ...] = (),
    source_segments: tuple[_EnumeratedPayloadSegment, ...] | None = None,
) -> PLAmendmentParseResult:
    """Admit a complete ordered payload enumeration for one target group."""

    segments = source_segments
    if segments is None:
        segments = _scan_enumerated_payload_segments(clause, start=payload_start) if payload_start is not None else ()
    observed_labels = tuple(segment.label for segment in segments)
    if observed_labels != target_labels:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RANGE_REQUIRES_ENUMERATION",
            reason=(
                "compound replacement requires one source-enumerated payload member "
                f"for each ordered target; expected={target_labels!r}, "
                f"observed={observed_labels!r}"
            ),
        )
    instruction_id = _instruction_id(source_work_id, span, PLInstructionKind.REPLACE_RANGE)
    members = tuple(
        PLCompoundMember(
            member_id=f"{instruction_id}:member:{index}",
            target=PLTargetRef(
                kind=target_kind,
                label=str(label),
                parent=parent,
                source_text=f"{marker_text} {label}",
            ),
            payload=PLTextPayload(
                text=segment.source_text,
                source_span=PLSourceSpan(segment.start, segment.end),
            ),
            source_text=segment.source_text,
            source_span=PLSourceSpan(segment.start, segment.end),
        )
        for index, (label, segment) in enumerate(zip(target_labels, segments, strict=True))
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.REPLACE_RANGE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id=rule_id,
        scope_confidence=PLScopeConfidence(
            rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
            reason="target group and complete ordered payload enumeration agree",
        ),
        members=members,
        group_id=instruction_id,
        notes=notes,
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _target_list_connector_is_explicit(
    text: str,
    *,
    start: int,
    end: int,
) -> bool:
    """Accept only punctuation/conjunctions between repeated target tokens."""

    connector = text[start:end].lower().replace(",", " ").replace(";", " ")
    words = connector.split()
    return bool(words) and all(word in {"i", "oraz"} for word in words)


def _try_parse_paired_paragraph_replacement(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    action_start: int,
    scope: PLTargetRef | None,
    quoted_paragraph_spans: tuple[PLSourceSpan, ...],
) -> PLAmendmentParseResult | None:
    match = _PAIRED_PARAGRAPH_REPLACEMENT_RE.search(structural.text, structural.start)
    if match is None or not match.start() <= action_start < match.end():
        return None
    if any(quote in clause[:match.start()] for quote in ("„", '"')):
        return None
    parent_tokens = _scan_target_tokens(structural.text, start=structural.start, end=match.start())
    parent = _scoped_target(_target_ref_from_tokens(parent_tokens), scope)
    first, second = int(match["first"]), int(match["second"])
    if (
        parent is None or parent.kind not in {PLTargetKind.ARTICLE, PLTargetKind.SECTION}
        or len(parent_tokens) > 1
        or first == second or not clause[match.end():].lstrip().startswith(":")
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RANGE_REQUIRES_ENUMERATION",
            reason="paired paragraph replacement requires one containing provision and two distinct numbered payloads",
        )
    if not structural.subject(match.start(), parent_tokens):
        return _structural_frame_residual(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
        )
    colon = clause.index(":", match.end())
    return _build_enumerated_compound_result(
        clause=clause,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        span=span,
        target_kind=PLTargetKind.PARAGRAPH,
        target_labels=(first, second),
        parent=parent,
        marker_text="ust.",
        payload_start=colon + 1,
        scope=scope,
        rule_id=POLAND_PAIRED_PARAGRAPH_REPLACEMENT_RULE,
        source_segments=_scan_quoted_paragraph_segments(
            clause, start=colon + 1, member_spans=quoted_paragraph_spans,
        ),
    )


def _marker_text_for_kind(kind: PLTargetKind) -> str:
    markers = {
        PLTargetKind.ARTICLE: "art.",
        PLTargetKind.SECTION: "§",
        PLTargetKind.PARAGRAPH: "ust.",
        PLTargetKind.POINT: "pkt",
        PLTargetKind.SUBPOINT: "ppkt",
        PLTargetKind.LETTER: "lit.",
        PLTargetKind.POSITION: "poz.",
    }
    try:
        return markers[kind]
    except KeyError as exc:
        raise PLAmendmentParseError(
            f"POLAND.AST.TARGET_LIST_MARKER_UNMAPPED: {kind.value!r}"
        ) from exc


def _parsed(
    *,
    source_work_id: str,
    target_work_id: str,
    text: str,
    instruction: PLAmendmentInstruction,
) -> PLAmendmentParseResult:
    citation_boundaries = _target_citation_boundaries(text)
    if citation_boundaries:
        instruction = replace(
            instruction,
            target_citation_boundaries=citation_boundaries,
        )
    return PLAmendmentParseResult(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=text,
        instruction=instruction,
        disposition=PLParserDisposition.PARSED,
    )


def _try_parse_punctuation_insert_sequence(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse the exact ``punctuation replacement + sibling insertion`` family.

    Polish drafting often closes a list member and adds its next sibling in one
    sentence.  The recognizer admits only the witnessed two-step shape: one
    unquoted punctuation replacement, one unquoted ``dodaje się`` marker, one
    typed sibling label of the same kind, and one quoted payload.  Any other
    compound remains with the ordinary residual path.
    """

    quoted_matches = tuple(_QUOTED_RE.finditer(clause))
    quoted_start = min((match.start() for match in quoted_matches), default=len(clause))
    punctuation = next(
        (
            match
            for match in _PUNCTUATION_RE.finditer(clause)
            if match.start() < quoted_start
        ),
        None,
    )
    if punctuation is None:
        return None
    insertions = tuple(
        match
        for match in _INSERT_MARKER_RE.finditer(clause, punctuation.end())
        if match.start() < quoted_start
    )
    if not insertions:
        return None
    if len(insertions) != 1 or len(quoted_matches) != 1:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason=(
                "compound punctuation-plus-insert requires exactly one unquoted "
                "insertion marker and one quoted payload"
            ),
        )
    insertion = insertions[0]
    old_symbol = _punctuation_symbol(punctuation.group("old") or "")
    new_symbol = _punctuation_symbol(punctuation.group("new") or "")
    base_tokens = _scan_target_tokens(structural.text, start=structural.start, end=punctuation.start())
    connector = clause[punctuation.end():insertion.start()].strip(" \t\r\n,").casefold()
    if not structural.subject(punctuation.start(), base_tokens) or connector not in {"i", "a", "oraz"}:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason="compound punctuation subject or conjunction is not established",
        )
    base_target = _scoped_target(_target_ref_from_tokens(base_tokens), scope)
    if old_symbol is None or new_symbol is None or base_target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason=(
                "compound punctuation-plus-insert lacks a typed punctuation pair "
                "or containing target"
            ),
        )
    insertion_lead = clause[insertion.end() : quoted_start]
    if _PUNCTUATION_TEXT_INSERT_NOUN_RE.fullmatch(insertion_lead) is not None:
        quoted_match = quoted_matches[0]
        if clause[quoted_match.end() :].strip(" \t,;.:()"):
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
                reason=(
                    "punctuation-plus-text insertion has a non-punctuation tail; "
                    "mixed actions remain residual"
                ),
            )
        payload = PLTextPayload(
            text=(quoted_match.group("polish") or quoted_match.group("ascii") or ""),
            source_span=PLSourceSpan(quoted_match.start(), quoted_match.end()),
        )
        if not payload.text.strip():
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
                reason="punctuation-plus-text insertion requires a non-empty quoted payload",
            )
        instruction_id = _instruction_id(
            source_work_id,
            span,
            PLInstructionKind.COMPOUND_SEQUENCE,
        )
        confidence = PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason=(
                "punctuation replacement and same-target quoted text insertion "
                "are source-explicit"
            ),
        )
        operations = (
            PLCompoundOperation(
                operation_id=f"{instruction_id}:step:0",
                kind=PLInstructionKind.REPLACE_TEXT,
                target=base_target,
                source_text=clause[punctuation.start() : insertion.start()].strip(),
                rule_id="POLAND.AST.TEXT_REPLACE_PUNCTUATION",
                source_span=PLSourceSpan(punctuation.start(), punctuation.end()),
                scope_confidence=confidence,
                old_text=PLTextPayload(
                    text=old_symbol,
                    source_span=PLSourceSpan(
                        punctuation.start("old"), punctuation.end("old")
                    ),
                ),
                new_text=PLTextPayload(
                    text=new_symbol,
                    source_span=PLSourceSpan(
                        punctuation.start("new"), punctuation.end("new")
                    ),
                ),
            ),
            PLCompoundOperation(
                operation_id=f"{instruction_id}:step:1",
                kind=PLInstructionKind.INSERT_TEXT,
                target=base_target,
                source_text=clause[insertion.start() :].strip(),
                rule_id="POLAND.AST.TEXT_INSERT_AFTER_PUNCTUATION",
                source_span=PLSourceSpan(insertion.start(), len(clause)),
                scope_confidence=confidence,
                new_text=payload,
            ),
        )
        instruction = PLAmendmentInstruction(
            instruction_id=instruction_id,
            kind=PLInstructionKind.COMPOUND_SEQUENCE,
            target=None,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_TEXT_INSERT",
            scope_confidence=confidence,
            compound_operations=operations,
            group_id=instruction_id,
            notes=("punctuation_replacement_then_same_target_text_insert",),
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )
    colon = clause.find(":", insertion.end(), quoted_start)
    inserted_tokens = _scan_target_tokens(
        clause,
        start=insertion.end(),
        end=colon if colon >= 0 else quoted_start,
    )
    if len(inserted_tokens) != 1:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason="compound insertion must carry exactly one typed sibling target",
        )
    inserted_token = inserted_tokens[0]
    if inserted_token.kind is not base_target.kind:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason=(
                "compound insertion target must be a same-level sibling of the "
                "punctuation target"
            ),
        )
    payload = _read_insertion_payload(clause, colon, insertion.end(), inserted_token, require_quoted=True)
    if payload is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT_INVALID",
            reason="compound insertion requires a quoted typed payload",
        )
    inserted_target = PLTargetRef(
        kind=inserted_token.kind,
        label=inserted_token.label,
        parent=base_target.parent,
        source_text=inserted_token.source_text,
    )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.COMPOUND_SEQUENCE,
    )
    confidence = PLScopeConfidence(
        rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
        reason="same-level punctuation target and inserted sibling are source-explicit",
    )
    operations = (
        PLCompoundOperation(
            operation_id=f"{instruction_id}:step:0",
            kind=PLInstructionKind.REPLACE_TEXT,
            target=base_target,
            source_text=clause[punctuation.start() : insertion.start()].strip(),
            rule_id="POLAND.AST.TEXT_REPLACE_PUNCTUATION",
            source_span=PLSourceSpan(punctuation.start(), punctuation.end()),
            scope_confidence=confidence,
            old_text=PLTextPayload(
                text=old_symbol,
                source_span=PLSourceSpan(
                    punctuation.start("old"), punctuation.end("old")
                ),
            ),
            new_text=PLTextPayload(
                text=new_symbol,
                source_span=PLSourceSpan(
                    punctuation.start("new"), punctuation.end("new")
                ),
            ),
        ),
        PLCompoundOperation(
            operation_id=f"{instruction_id}:step:1",
            kind=PLInstructionKind.INSERT_UNIT,
            target=inserted_target,
            source_text=clause[insertion.start() :].strip(),
            rule_id="POLAND.AST.INSERT_UNIT",
            source_span=PLSourceSpan(insertion.start(), len(clause)),
            scope_confidence=confidence,
            anchor=base_target,
            payload=payload,
        ),
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.COMPOUND_SEQUENCE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.COMPOUND_PUNCTUATION_INSERT",
        scope_confidence=confidence,
        compound_operations=operations,
        group_id=instruction_id,
        notes=("punctuation_replacement_then_sibling_insert",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_compound_renumber_insert(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Recognize the narrow existing-content wrap plus one-child insertion.

    This is deliberately a two-operation production, not a generic
    interpretation of ``oznacza się``.  The source must name child 1, add
    exactly same-level child 2, and carry exactly one quoted child payload.
    Ranges, multiple inserted children, mixed source clauses, and any missing
    target/payload remain typed residuals so the singular RENUMBER family
    cannot manufacture a destination from an unproved marker.
    """

    match = _COMPOUND_RENUMBER_INSERT_RE.search(clause)
    if match is None:
        return None
    destination_marker = match.group("destination_marker")
    insert_marker = match.group("insert_marker")
    destination_label = match.group("destination_label")
    insert_label = match.group("insert_label")
    if (
        destination_marker is None
        or insert_marker is None
        or destination_label is None
        or insert_label is None
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
            reason="compound renumber-and-insert marker did not carry typed labels",
        )
    try:
        destination_kind = _marker_kind(destination_marker)
        insert_kind = _marker_kind(insert_marker)
    except PLAmendmentParseError as exc:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
            reason=str(exc),
        )
    admitted_child_kinds = {PLTargetKind.PARAGRAPH, PLTargetKind.SECTION}
    if (
        destination_kind not in admitted_child_kinds
        or insert_kind is not destination_kind
        or destination_label != "1"
        or insert_label != "2"
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
            reason=(
                "only a single same-level child-1 wrap followed by child-2 "
                "insertion is admitted; ranges and other child levels remain residual"
            ),
        )
    parent_tokens = _scan_target_tokens(structural.text, start=structural.start, end=match.start())
    if destination_kind is PLTargetKind.SECTION:
        # A ``§`` child is common under an article, but the same marker also
        # denotes a top-level unit in regulations.  Admit only the explicit
        # one-token article/section parent form; a longer token stream usually
        # belongs to a surrounding multi-action source clause and must remain
        # a residual rather than inherit a sibling's target.
        if len(parent_tokens) != 1 or parent_tokens[0].kind not in {
            PLTargetKind.ARTICLE,
            PLTargetKind.SECTION,
        }:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
                reason=(
                    "section-child content wrap requires exactly one explicit "
                    "article or section parent"
                ),
            )
    target = _scoped_target(_target_ref_from_tokens(parent_tokens), scope)
    if target is None or target.kind not in {
        PLTargetKind.ARTICLE,
        PLTargetKind.SECTION,
    }:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_TARGET_MISSING",
            reason="compound content wrap requires an explicit article or section target",
        )
    colon = clause.find(":", match.end())
    payload = _read_insertion_payload(
        clause, colon, match.end(), require_quoted=True,
    ) if structural.subject(match.start(), parent_tokens) else None
    if payload is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
            reason="compound insertion requires the complete subject and one bounded quoted payload",
        )
    payload_label = (
        _PAYLOAD_SECTION_LABEL_RE.match(payload.text)
        if insert_kind is PLTargetKind.SECTION
        else _PAYLOAD_UNIT_LABEL_RE.match(payload.text)
    )
    if payload_label is None or payload_label.group("label") != insert_label:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED",
            reason="quoted paragraph payload does not begin with the inserted label",
        )
    destination = PLTargetRef(
        kind=destination_kind,
        label=destination_label,
        parent=target,
        source_text=clause[match.start() : match.end()],
    )
    inserted = PLTargetRef(
        kind=insert_kind,
        label=insert_label,
        parent=target,
        source_text=clause[match.start() : match.end()],
    )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.COMPOUND_SEQUENCE,
    )
    confidence = PLScopeConfidence(
        rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
        reason="source explicitly wraps the existing target as paragraph 1 and adds paragraph 2",
    )
    operations = (
        PLCompoundOperation(
            operation_id=f"{instruction_id}:step:0",
            kind=PLInstructionKind.RENUMBER_UNIT,
            target=target,
            destination=destination,
            source_text=clause[: match.end()].strip(),
            rule_id="POLAND.AST.RENUMBER_CONTENT_TO_CHILD",
            source_span=PLSourceSpan(match.start(), match.end()),
            scope_confidence=confidence,
        ),
        PLCompoundOperation(
            operation_id=f"{instruction_id}:step:1",
            kind=PLInstructionKind.INSERT_UNIT,
            target=inserted,
            payload=PLTextPayload(
                text=payload.text.strip(),
                source_span=payload.source_span,
            ),
            source_text=clause[match.start() :].strip(),
            rule_id="POLAND.AST.INSERT_UNIT",
            source_span=PLSourceSpan(match.start(), len(clause)),
            scope_confidence=confidence,
        ),
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.COMPOUND_SEQUENCE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id=(
            "POLAND.AST.COMPOUND_SECTION_RENUMBER_INSERT"
            if destination_kind is PLTargetKind.SECTION
            else "POLAND.AST.COMPOUND_RENUMBER_INSERT"
        ),
        scope_confidence=confidence,
        compound_operations=operations,
        group_id=instruction_id,
        notes=(
            "existing_content_as_section_1_then_section_2"
            if destination_kind is PLTargetKind.SECTION
            else "existing_content_as_paragraph_1_then_paragraph_2",
        ),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_existing_unit_renumber(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Recognize one explicit same-level existing-unit renumber.

    This production owns the source unit named inside ``dotychczasowy pkt 5``
    (or the analogous article/paragraph/point marker).  The generic renumber
    recognizer starts at the destination wording and therefore cannot see that
    source token when it builds the target chain.  Only an exact source marker,
    source label, destination marker, and destination label are admitted; a
    cross-level form remains a typed residual.
    """

    match = _REN_EXISTING_UNIT_RE.search(clause)
    if match is None:
        return None
    source_marker = match.group("source_marker")
    source_label = match.group("source_label")
    destination_marker = match.group("destination_marker")
    destination_label = match.group("destination_label")
    if None in {source_marker, source_label, destination_marker, destination_label}:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RENUMBER_EXISTING_UNIT_UNADMITTED",
            reason="existing-unit renumber did not carry all typed marker/label fields",
        )
    try:
        source_kind = _marker_kind(source_marker)
        destination_kind = _marker_kind(destination_marker)
    except PLAmendmentParseError as exc:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RENUMBER_EXISTING_UNIT_UNADMITTED",
            reason=str(exc),
        )
    if destination_kind is not source_kind:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RENUMBER_DESTINATION_LEVEL_MISMATCH",
            reason=(
                "existing-unit renumber changes structural level; only same-level "
                "renumber is admitted by this production"
            ),
        )
    tokens = _scan_target_tokens(structural.text, start=structural.start, end=match.start())
    source_qualifier = _numbering_title(clause[match.end("source_label"):match.start("operator")])
    destination_qualifier = _numbering_title(clause[match.end():])
    if (
        not structural.subject(match.start(), tokens)
        or source_qualifier is None or source_qualifier != destination_qualifier
    ):
        return _structural_frame_residual(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
        )
    outer = _scoped_target(_target_ref_from_tokens(tokens), scope)
    if outer is not None and _KIND_RANK[outer.kind] >= _KIND_RANK[source_kind]:
        return _residual(
            source_work_id=source_work_id, target_work_id=target_work_id,
            text=clause, span=span, rule_id="POLAND.AST.RENUMBER_EXISTING_UNIT_UNADMITTED",
            reason="the declared parent cannot contain the unit being renumbered",
        )
    local = PLTargetRef(
        kind=source_kind,
        label=source_label.lower(),
        parent=outer,
        source_text=clause[match.start() : match.end()],
    )
    target = _scoped_target(local, scope)
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.RENUMBER_EXISTING_UNIT_TARGET_MISSING",
            reason="existing-unit renumber has no typed source target",
        )
    destination = PLTargetRef(
        kind=destination_kind,
        label=destination_label.lower(),
        parent=target.parent,
        source_text=clause[match.start() : match.end()],
    )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.RENUMBER_UNIT),
        kind=PLInstructionKind.RENUMBER_UNIT,
        target=target,
        destination=destination,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.RENUMBER_EXISTING_UNIT",
        scope_confidence=PLScopeConfidence(
            rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
            reason="source and destination unit labels are explicit in one same-level renumber clause",
        ),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _numbering_title(text: str) -> str | None:
    wording = text.strip()
    if _punctuation_only_tail(wording, 0):
        return ""
    if wording[0] not in _SOURCE_QUOTE_END:
        return None
    end = _source_quote_end(wording, 0)
    if end is None or not _punctuation_only_tail(wording, end):
        return None
    return wording[1:end - 1] or None


def _try_parse_delete_words_prefix(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse ``wyrazy: „...” skreśla się`` exact-text deletion.

    The older production owns the verb-first spelling (``skreśla się wyrazy
    „...”``).  Historical instruments also put the operand before the
    marker.  This helper owns only that source grammar: one quoted operand,
    one deletion marker immediately after it, a punctuation-only tail, and a
    strictly outer-to-inner target chain.  Anything that claims the prefix
    family but violates one of those facts remains a named residual instead of
    falling through to whole-unit repeal.
    """

    quoted_matches = tuple(_QUOTED_RE.finditer(clause))
    markers = tuple(_DELETE_WORDS_AFTER_QUOTE_RE.finditer(clause))
    if not markers:
        return None

    def noun_at(end: int) -> re.Match[str] | None:
        prefix = clause[:end].rstrip(" \t,;:")
        match = _DELETE_WORDS_PREFIX_NOUN_RE.search(prefix)
        if match is None or match.end() != len(prefix):
            return None
        return match

    # A marker without a quote can still be a malformed claim on this family;
    # retain it as a payload residual rather than letting ``skreśla się``
    # authorize structural repeal.
    if not quoted_matches:
        if any(noun_at(marker.start()) is not None for marker in markers):
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_DELETE_PREFIX_PAYLOAD_MISSING",
                reason=(
                    "prefix-form exact deletion names a word operand but carries "
                    "no quoted payload"
                ),
            )
        return None

    # A prefix noun before a quote is the source witness that this is the
    # operand-before-marker family.  We keep the first such quote as the
    # claimed operand; a second quote or any prose between it and the marker
    # is then rejected below as an unadmitted compound.
    prefix_quotes = tuple(
        quoted
        for quoted in quoted_matches
        if noun_at(quoted.start()) is not None
    )
    if not prefix_quotes:
        return None
    operand = prefix_quotes[0]
    following_markers = tuple(marker for marker in markers if marker.start() > operand.end())
    if not following_markers:
        # The existing verb-first production (``skreśla się wyrazy „...”``)
        # also has a noun immediately before its quote, but its marker is
        # before the operand and is therefore outside this source family.
        if any(marker.start() < operand.start() for marker in markers):
            return None
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PREFIX_MARKER_MISSING",
            reason=(
                "prefix-form exact deletion has a quoted operand but no following "
                "deletion marker"
            ),
        )

    marker = following_markers[0]
    between = clause[operand.end() : marker.start()]
    tail = clause[marker.end() :].strip(" \t,;:.")
    if (
        len(quoted_matches) != 1
        or len(following_markers) != 1
        or between.strip(" \t,;:")
        or tail
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PREFIX_COMPOUND_UNADMITTED",
            reason=(
                "prefix-form exact deletion requires exactly one quoted operand, "
                "one adjacent marker, and punctuation-only trailing text"
            ),
        )

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=operand.start(),
    )
    target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
    if any(
        current <= previous
        for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PREFIX_TARGET_AMBIGUOUS",
            reason=(
                "prefix-form exact deletion target chain is repeated or non-monotone; "
                "a source-explicit compound target is required"
            ),
        )
    target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PREFIX_TARGET_MISSING",
            reason="prefix-form exact deletion has no typed containing target",
        )

    payload_text = operand.group("polish") or operand.group("ascii")
    if payload_text is None or not payload_text:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PREFIX_PAYLOAD_MISSING",
            reason="prefix-form exact deletion quote did not carry text",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.DELETE_TEXT),
        kind=PLInstructionKind.DELETE_TEXT,
        target=target,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_DELETE_EXACT_WORDS_PREFIX",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason=(
                "quoted deletion operand precedes a source-explicit deletion marker"
            ),
        ),
        old_text=PLTextPayload(
            text=payload_text,
            source_span=PLSourceSpan(operand.start(), operand.end()),
        ),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


_INSERT_WORD_NOUNS = frozenset(
    {
        "wyraz",
        "wyrazy",
        "wyrazie",
        "wyrazach",
        "wyrazów",
        "wyrazem",
        "wyrazami",
        "wyrażenie",
        "wyrażenia",
        "określenie",
        "określenia",
    }
)


def _insert_word_payload_relation_is_explicit(text: str) -> bool:
    words = _source_words(text)
    return bool(words) and all(word in _INSERT_WORD_NOUNS for word in words)


def _try_parse_insert_after_words(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse one exact insertion after a quoted word anchor.

    Only the ``wyrazy`` insertion operand is admitted here.  Punctuation-plus-
    words forms remain residual because a text insertion operation carrying
    only the quoted payload would otherwise lose the source's comma request.
    """

    quoted = tuple(_QUOTED_RE.finditer(clause))
    if len(quoted) != 2:
        return None

    def outside(match: re.Match[str]) -> bool:
        return not any(
            candidate.start() <= match.start() < candidate.end()
            for candidate in quoted
        )

    insertion_markers = tuple(
        match
        for match in _INSERT_AFTER_WORDS_VERB_RE.finditer(clause)
        if outside(match)
    )
    anchors = tuple(
        match
        for match in _INSERT_AFTER_WORDS_RE.finditer(clause)
        if outside(match)
    )
    if len(insertion_markers) != 1 or len(anchors) != 1:
        return None
    marker = insertion_markers[0]
    anchor = anchors[0]
    old_quote, new_quote = quoted
    if old_quote.start() < anchor.end() or clause[anchor.end() : old_quote.start()].strip(
        " \t,;:"
    ):
        return None

    marker_before_anchor = marker.start() < anchor.start()
    if marker_before_anchor:
        if clause[marker.end() : anchor.start()].strip(" \t,;:"):
            return None
        insertion_relation = clause[old_quote.end() : new_quote.start()]
    else:
        if marker.start() < old_quote.end() or clause[old_quote.end() : marker.start()].strip(
            " \t,;:"
        ):
            return None
        insertion_relation = clause[marker.end() : new_quote.start()]
    if not _insert_word_payload_relation_is_explicit(insertion_relation):
        return None
    if clause[new_quote.end() :].strip(" \t,;:."):
        # A trailing semantic clause belongs to the incumbent compound
        # recognizers.  Returning ``None`` preserves their typed residual or
        # operation instead of shadowing it with this narrower family.
        return None

    mixed_patterns = (
        _REPLACE_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(
        outside(match) and match.span() != marker.span()
        for pattern in mixed_patterns
        for match in pattern.finditer(clause)
    ):
        # In particular, punctuation-plus-word clauses must remain with the
        # punctuation/compound parser.  This recognizer owns only the exact
        # quoted word insertion, not a partial interpretation of a mixed
        # action sentence.
        return None

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=anchor.start(),
    )
    target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
    if any(
        current <= previous
        for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AFTER_WORDS_TARGET_AMBIGUOUS",
            reason="exact word insertion target chain is repeated or non-monotone",
        )
    target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AFTER_WORDS_TARGET_MISSING",
            reason="exact word insertion after an anchor has no typed target",
        )
    old_text = old_quote.group("polish") or old_quote.group("ascii")
    new_text = new_quote.group("polish") or new_quote.group("ascii")
    if old_text is None or new_text is None or not old_text or not new_text:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AFTER_WORDS_PAYLOAD_MISSING",
            reason="exact word insertion quote did not carry non-empty text",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.INSERT_TEXT),
        kind=PLInstructionKind.INSERT_TEXT,
        target=target,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id=POLAND_TEXT_INSERT_AFTER_WORDS_RULE,
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason="source names one quoted anchor and one quoted insertion operand",
        ),
        old_text=PLTextPayload(
            text=old_text,
            source_span=PLSourceSpan(old_quote.start(), old_quote.end()),
        ),
        new_text=PLTextPayload(
            text=new_text,
            source_span=PLSourceSpan(new_quote.start(), new_quote.end()),
        ),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_insert_at_end(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse one exact terminal-text insertion.

    The source language has a distinct terminal relation, e.g. ``w ust. 2 na
    końcu dodaje się wyrazy „...”`` or ``dodaje się na końcu zdanie w
    brzmieniu: „...”``.  It has no old-text anchor, so it lowers to the typed
    append patch rather than borrowing an arbitrary selector.  Multiple
    quotes, a second action marker, and mixed punctuation/replacement clauses
    stay with the incumbent residual families.
    """

    if _INSERT_AT_END_RE.search(clause) is None:
        return None
    quoted = tuple(_QUOTED_RE.finditer(clause))
    if len(quoted) != 1:
        return None
    quote = quoted[0]

    def outside(match: re.Match[str]) -> bool:
        return not (quote.start() <= match.start() < quote.end())

    markers = tuple(
        match
        for match in _INSERT_MARKER_RE.finditer(clause)
        if outside(match)
    )
    if len(markers) != 1:
        return None
    marker = markers[0]
    end_markers = tuple(
        match
        for match in _INSERT_AT_END_RE.finditer(clause)
        if outside(match)
    )
    if len(end_markers) != 1:
        return None
    end_marker = end_markers[0]

    # The terminal relation must be adjacent to the insertion marker and the
    # quoted payload must be the marker's sole operand.  Allow only the
    # source's lexical nouns and punctuation wrappers; a second semantic
    # clause is owned by a different recognizer.
    relation_start = (
        end_marker.end()
        if end_marker.start() <= marker.start() < end_marker.end()
        else marker.end()
    )
    relation = clause[relation_start:quote.start()]
    target_end = min(marker.start(), end_marker.start())
    if not _insert_word_payload_relation_is_explicit(
        relation.replace("zdanie", "wyrazy")
    ) and "zdanie" not in _source_words(relation):
        return None
    if quote.start() < marker.end() or not relation.strip(" \t,;:-"):
        return None
    if clause[quote.end() :].strip(" \t,;:."):
        return None

    mixed_patterns = (
        _REPLACE_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(
        outside(match)
        for pattern in mixed_patterns
        for match in pattern.finditer(clause)
    ):
        return None

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=target_end,
    )
    target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
    if any(
        current <= previous
        for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AT_END_TARGET_AMBIGUOUS",
            reason="terminal insertion target chain is repeated or non-monotone",
        )
    target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AT_END_TARGET_MISSING",
            reason="terminal text insertion has no typed containing target",
        )
    new_text = quote.group("polish") or quote.group("ascii")
    if new_text is None or not new_text:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_INSERT_AT_END_PAYLOAD_MISSING",
            reason="terminal text insertion quote did not carry non-empty text",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.INSERT_TEXT),
        kind=PLInstructionKind.INSERT_TEXT,
        target=target,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_INSERT_AT_END_EXACT",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason="source names one terminal insertion marker and one quoted payload",
        ),
        new_text=PLTextPayload(
            text=new_text,
            source_span=PLSourceSpan(quote.start(), quote.end()),
        ),
        notes=("terminal_text_insertion",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


_TEXT_REPLACEMENT_OPERAND_NOUNS = frozenset(
    {
        "wyraz",
        "wyrazy",
        "wyrazem",
        "wyrazami",
        "wyrażenie",
        "wyrażenia",
        "określenie",
        "określenia",
        "powołanie",
        "powołania",
        "liczba",
        "liczbę",
        "liczby",
        "kwota",
        "kwotę",
        "kwoty",
        "odwołanie",
        "odwołania",
    }
)
_TEXT_REPLACEMENT_CONNECTOR_WORDS = frozenset(
    {"a", "i", "oraz", "zaś"}
)


def _source_words(text: str) -> tuple[str, ...]:
    """Tokenize bounded connector text without making it a legal predicate."""

    words: list[str] = []
    current: list[str] = []
    for character in text.casefold():
        if character.isalpha():
            current.append(character)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return tuple(words)


def _replacement_pair_relation_is_explicit(text: str) -> bool:
    """Prove one quoted pair has the canonical ``zastępuje się`` relation."""

    markers = tuple(_REPLACE_WORDS_RE.finditer(text))
    if len(markers) != 1:
        return False
    marker = markers[0]
    return not text[: marker.start()].strip(" \t,;:") and not text[marker.end() :].strip(
        " \t,;:."
    )


def _replacement_pair_relation_is_elliptical(text: str) -> bool:
    """Prove the source's bounded repeated-noun ellipsis (``- wyrazem``)."""

    normalized = " ".join(text.replace("–", "-").replace("—", "-").split())
    normalized = normalized.strip(" \t,;:.")
    if normalized.startswith("-"):
        normalized = normalized[1:].strip()
    return normalized.casefold() in _TEXT_REPLACEMENT_OPERAND_NOUNS


def _replacement_pair_connector_is_explicit(text: str) -> bool:
    """Prove the bounded connector introducing the next old operand."""

    words = _source_words(text)
    if not words or len(words) > 3:
        return False
    if any(
        word not in _TEXT_REPLACEMENT_CONNECTOR_WORDS
        and word not in _TEXT_REPLACEMENT_OPERAND_NOUNS
        for word in words
    ):
        return False
    return any(word in _TEXT_REPLACEMENT_OPERAND_NOUNS for word in words)


_TEXT_INSERTION_CONNECTOR_WORDS = frozenset({"a", "i", "oraz", "po"})


def _insertion_pair_connector_is_explicit(text: str) -> bool:
    """Prove the bounded connector between exact insertion pairs."""

    words = _source_words(text)
    if not words or len(words) > 6:
        return False
    allowed = _TEXT_INSERTION_CONNECTOR_WORDS | _INSERT_WORD_NOUNS
    if any(word not in allowed for word in words):
        return False
    return any(word in {"a", "i", "oraz"} for word in words)


def _try_parse_compound_text_insertions(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse two through four source-enumerated exact word insertions.

    A repeated ``po wyrazach ... dodaje się wyrazy ...`` construction owns
    every quoted anchor/payload pair.  We therefore lower it as an ordered
    compound sequence rather than admitting only the first pair.  Punctuation,
    replacement, deletion, and trailing semantic actions remain with their
    incumbent residual families.
    """

    quoted = tuple(_QUOTED_RE.finditer(clause))
    if len(quoted) < 4 or len(quoted) > 8 or len(quoted) % 2:
        return None
    pair_count = len(quoted) // 2

    def outside(match: re.Match[str]) -> bool:
        return not any(
            candidate.start() <= match.start() < candidate.end()
            for candidate in quoted
        )

    anchors = tuple(
        match
        for match in _INSERT_AFTER_WORDS_RE.finditer(clause)
        if outside(match)
    )
    markers = tuple(
        match
        for match in _INSERT_MARKER_RE.finditer(clause)
        if outside(match)
    )
    if len(anchors) != pair_count or len(markers) not in {1, pair_count}:
        return None

    mixed_patterns = (
        _REPLACE_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(
        outside(match)
        for pattern in mixed_patterns
        for match in pattern.finditer(clause)
    ):
        return None

    for index in range(pair_count):
        old_quote = quoted[index * 2]
        new_quote = quoted[index * 2 + 1]
        anchor = anchors[index]
        marker = (
            markers[index]
            if len(markers) == pair_count
            else (markers[0] if index == 0 else None)
        )
        if old_quote.start() < anchor.end() or clause[
            anchor.end() : old_quote.start()
        ].strip(" \t,;:"):
            return None
        if marker is None:
            # Historical elliptical pairs repeat only the anchor and quoted
            # operand: ``a po wyrazach ... wyrazy ...``.
            relation = clause[old_quote.end() : new_quote.start()]
        else:
            marker_before_anchor = marker.start() < anchor.start()
            if marker_before_anchor:
                if clause[marker.end() : anchor.start()].strip(" \t,;:"):
                    return None
                relation = clause[old_quote.end() : new_quote.start()]
            else:
                if marker.start() < old_quote.end() or clause[
                    old_quote.end() : marker.start()
                ].strip(" \t,;:"):
                    return None
                relation = clause[marker.end() : new_quote.start()]
        if not _insert_word_payload_relation_is_explicit(relation):
            return None
        if index:
            connector = clause[quoted[index * 2 - 1].end() : anchor.start()]
            if not _insertion_pair_connector_is_explicit(connector):
                return None

    if clause[quoted[-1].end() :].strip(" \t,;:."):
        return None

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=anchors[0].start(),
    )
    target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
    if any(
        current <= previous
        for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
    ):
        return None
    target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
    if target is None:
        return None

    confidence = PLScopeConfidence(
        rung_id=(
            "explicit_source_with_context" if scope is not None else "explicit_source"
        ),
        reason="complete quoted insertion pairs and bounded connectors are source-explicit",
    )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.COMPOUND_SEQUENCE,
    )
    operations: list[PLCompoundOperation] = []
    for index in range(pair_count):
        old_quote = quoted[index * 2]
        new_quote = quoted[index * 2 + 1]
        old_text = old_quote.group("polish") or old_quote.group("ascii")
        new_text = new_quote.group("polish") or new_quote.group("ascii")
        if old_text is None or new_text is None or not old_text or not new_text:
            return None
        marker = (
            markers[index]
            if len(markers) == pair_count
            else (markers[0] if index == 0 else None)
        )
        pair_start = min(
            anchors[index].start(),
            marker.start() if marker is not None else old_quote.start(),
            old_quote.start(),
        )
        operations.append(
            PLCompoundOperation(
                operation_id=f"{instruction_id}:step:{index}",
                kind=PLInstructionKind.INSERT_TEXT,
                target=target,
                source_text=clause[pair_start : new_quote.end()],
                rule_id="POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS_COMPOUND",
                source_span=PLSourceSpan(pair_start, new_quote.end()),
                scope_confidence=confidence,
                old_text=PLTextPayload(
                    text=old_text,
                    source_span=PLSourceSpan(old_quote.start(), old_quote.end()),
                ),
                new_text=PLTextPayload(
                    text=new_text,
                    source_span=PLSourceSpan(new_quote.start(), new_quote.end()),
                ),
            )
        )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.COMPOUND_SEQUENCE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS_COMPOUND",
        scope_confidence=confidence,
        compound_operations=tuple(operations),
        group_id=instruction_id,
        notes=(f"compound_text_insertion_pairs={pair_count}",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_compound_text_replacements(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse a bounded sequence of exact quoted old→new text replacements.

    The source language uses two related spellings: every pair may repeat the
    full ``zastępuje się wyrazami`` marker, or a following pair may use the
    witnessed elliptical ``a wyrazy „old” - wyrazami „new”`` form.  We admit
    only two through four complete quoted pairs, one bounded connector between
    pairs, and one monotone target chain.  Mixed deletion/punctuation/action
    clauses remain residuals and never get split by payload position alone.
    """

    quoted = tuple(_QUOTED_RE.finditer(clause))
    if len(quoted) < 4 or len(quoted) % 2:
        return None
    if len(quoted) > 8:
        return None

    def outside(match: re.Match[str]) -> bool:
        return not any(
            candidate.start() <= match.start() < candidate.end()
            for candidate in quoted
        )

    replacement_markers = tuple(
        match
        for match in _REPLACE_WORDS_RE.finditer(clause)
        if outside(match)
    )
    if not replacement_markers:
        return None
    # ``wstawia się`` has a separate source family: historical clauses can
    # carry several replacement-like payloads after one insertion marker, but
    # that does not prove a sequence of exact replacements.  Keep those
    # clauses on the existing conserved residual path until an insertion
    # production owns their cardinality and anchor semantics.
    if any(not match.group(0).casefold().startswith("zast") for match in replacement_markers):
        return None
    mixed_patterns = (
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _INSERT_WORDS_RE,
        _INSERT_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(
        outside(match)
        for pattern in mixed_patterns
        for match in pattern.finditer(clause)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_COMPOUND_MIXED_UNADMITTED",
            reason=(
                "multiple quoted replacement operands are combined with another "
                "action family; an ordered mixed-operation production is required"
            ),
        )

    pair_count = len(quoted) // 2
    for index in range(pair_count):
        old_quote = quoted[index * 2]
        new_quote = quoted[index * 2 + 1]
        relation = clause[old_quote.end() : new_quote.start()]
        if not (
            _replacement_pair_relation_is_explicit(relation)
            or _replacement_pair_relation_is_elliptical(relation)
        ):
            return None
        if index == 0:
            continue
        connector = clause[quoted[index * 2 - 1].end() : old_quote.start()]
        if not _replacement_pair_connector_is_explicit(connector):
            return None

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=quoted[0].start(),
    )
    target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
    if any(
        current <= previous
        for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_COMPOUND_TARGET_AMBIGUOUS",
            reason=(
                "compound text replacement target chain is repeated or non-monotone; "
                "a source-explicit compound target is required"
            ),
        )
    target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_COMPOUND_TARGET_MISSING",
            reason="compound text replacement has no typed containing target",
        )

    confidence = PLScopeConfidence(
        rung_id=(
            "explicit_source_with_context" if scope is not None else "explicit_source"
        ),
        reason="complete quoted replacement pairs and bounded connectors are source-explicit",
    )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.COMPOUND_SEQUENCE,
    )
    operations: list[PLCompoundOperation] = []
    for index in range(pair_count):
        old_quote = quoted[index * 2]
        new_quote = quoted[index * 2 + 1]
        old_text = old_quote.group("polish") or old_quote.group("ascii")
        new_text = new_quote.group("polish") or new_quote.group("ascii")
        if old_text is None or new_text is None or not old_text or not new_text:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_REPLACE_COMPOUND_PAYLOAD_MISSING",
                reason="compound replacement quote did not carry non-empty text",
            )
        operations.append(
            PLCompoundOperation(
                operation_id=f"{instruction_id}:step:{index}",
                kind=PLInstructionKind.REPLACE_TEXT,
                target=target,
                source_text=clause[old_quote.start() : new_quote.end()],
                rule_id="POLAND.AST.TEXT_REPLACE_EXACT_WORDS_COMPOUND",
                source_span=PLSourceSpan(old_quote.start(), new_quote.end()),
                scope_confidence=confidence,
                old_text=PLTextPayload(
                    text=old_text,
                    source_span=PLSourceSpan(old_quote.start(), old_quote.end()),
                ),
                new_text=PLTextPayload(
                    text=new_text,
                    source_span=PLSourceSpan(new_quote.start(), new_quote.end()),
                ),
            )
        )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.COMPOUND_SEQUENCE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_REPLACE_EXACT_WORDS_COMPOUND",
        scope_confidence=confidence,
        compound_operations=tuple(operations),
        group_id=instruction_id,
        notes=(f"compound_text_replacement_pairs={pair_count}",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _citation_segment_is_exact(
    text: str,
    *,
    start: int,
    end: int,
) -> tuple[_TargetToken, ...]:
    """Return citation tokens only when the segment contains no extra prose."""

    tokens = _scan_target_tokens(text, start=start, end=end)
    if not tokens:
        return ()
    cursor = start
    for token in tokens:
        if text[cursor : token.start].strip(" \t.,;:()"):
            return ()
        cursor = token.end
    if text[cursor:end].strip(" \t.,;:()"):
        return ()
    return tokens


def _citation_connector_is_exact(text: str, *, start: int, end: int) -> bool:
    """Accept only punctuation/whitespace and bounded citation connectors."""

    connector = text[start:end]
    allowed_punctuation = frozenset(" \t\r\n.,;:()")
    if any(
        character.isdigit()
        or (not character.isalpha() and character not in allowed_punctuation)
        for character in connector
    ):
        return False
    return all(word in {"i", "oraz"} for word in _source_words(connector))


def _scan_citation_continuation(
    text: str,
    *,
    start: int,
    end: int,
    first_label: str,
) -> tuple[str, ...] | None:
    """Scan numeric citation-list/range continuations after one marker.

    This is a small source-language scanner rather than a regex-authorized
    mutation path.  It admits only ``-``/``–``/``—`` ranges and comma/
    ``i``/``oraz``-joined one-to-four-digit labels.  Any prose or malformed
    continuation remains a residual at the caller.
    """

    if not first_label.isdigit():
        return () if not text[start:end].strip() else None
    cursor = start
    labels: list[str] = []
    while True:
        while cursor < end and text[cursor].isspace():
            cursor += 1
        if cursor >= end:
            return tuple(labels)
        marker = text[cursor]
        if marker in "-–—,;":
            cursor += 1
        elif text[cursor].casefold() == "i" and (
            cursor + 1 == end or not text[cursor + 1].isalpha()
        ):
            cursor += 1
        elif text[cursor : cursor + 4].casefold() == "oraz" and (
            cursor + 4 == end or not text[cursor + 4].isalpha()
        ):
            cursor += 4
        else:
            return None
        while cursor < end and text[cursor].isspace():
            cursor += 1
        label_start = cursor
        while cursor < end and text[cursor].isdigit() and cursor - label_start < 4:
            cursor += 1
        if label_start == cursor:
            return None
        if cursor < end and text[cursor].isalpha():
            return None
        labels.append(text[label_start:cursor])


def _scan_exact_quoted_citation(
    text: str,
    *,
    start: int,
    end: int,
) -> _CitationPayloadWitness | None:
    """Prove that a quoted citation payload contains only typed references."""

    tokens = _scan_target_tokens(text, start=start, end=end)
    if not tokens:
        return None
    if text[start : tokens[0].start].strip(" \t\r\n.,;:()"):
        return None
    for left, right in zip(tokens, tokens[1:], strict=False):
        if _KIND_RANK[right.kind] <= _KIND_RANK[left.kind]:
            return None
        if not _citation_connector_is_exact(
            text,
            start=left.end,
            end=right.start,
        ):
            return None
    continuation = _scan_citation_continuation(
        text,
        start=tokens[-1].end,
        end=end,
        first_label=tokens[-1].label,
    )
    if continuation is None:
        return None
    return _CitationPayloadWitness(
        tokens=tokens,
        continuation_labels=continuation,
        source_span=PLSourceSpan(start, end),
        source_text=text[start:end],
    )


def _try_parse_citation_replacement(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse one source-explicit unquoted citation substitution.

    This production is intentionally narrower than the general text
    replacement family: exactly two ``powołanie`` nouns, one ``zastępuje się``
    marker, and citation-token-only old/new segments.  The containing target
    is scanned only before the first citation noun, so citation ``art./ust./pkt``
    tokens cannot hijack the target chain.
    """

    nouns = tuple(_CITATION_NOUN_RE.finditer(clause))
    markers = tuple(_CITATION_REPLACE_MARKER_RE.finditer(clause))
    if len(nouns) != 2 or len(markers) != 1:
        return None
    first_noun, second_noun = nouns
    marker = markers[0]
    if not (first_noun.start() < marker.start() < second_noun.start()):
        return None
    if clause[first_noun.end() : marker.start()].strip(" \t,;:") == "":
        return None
    old_tokens = _citation_segment_is_exact(
        clause,
        start=first_noun.end(),
        end=marker.start(),
    )
    new_tokens = _citation_segment_is_exact(
        clause,
        start=second_noun.end(),
        end=len(clause),
    )
    if not old_tokens or not new_tokens:
        return None
    old_start, old_end = old_tokens[0].start, old_tokens[-1].end
    new_start, new_end = new_tokens[0].start, new_tokens[-1].end

    mixed_patterns = (
        _REPLACE_WORDS_RE,
        _INSERT_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _INSERT_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(
        match.start() != marker.start()
        for pattern in mixed_patterns
        for match in pattern.finditer(clause)
    ):
        return None

    target = _scoped_target(
        _target_chain_before(clause, first_noun.start(), start=target_start),
        scope,
    )
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_CITATION_TARGET_MISSING",
            reason="citation replacement has no typed containing target",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.REPLACE_TEXT),
        kind=PLInstructionKind.REPLACE_TEXT,
        target=target,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_REPLACE_EXACT_CITATION",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason="citation nouns, token-only references, and one replacement marker are source-explicit",
        ),
        old_text=PLTextPayload(
            text=clause[old_start:old_end],
            source_span=PLSourceSpan(old_start, old_end),
        ),
        new_text=PLTextPayload(
            text=clause[new_start:new_end],
            source_span=PLSourceSpan(new_start, new_end),
        ),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_quoted_citation_replacement(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse an exact replacement between two quoted citation operands.

    The quoted payload scanner admits only target-token chains plus the
    witnessed same-level numeric list/range continuation (for example
    ``ust. 1, 2 i 4`` or ``ust. 1-4``).  It never treats a quote as authority
    until that typed proof succeeds.
    """

    quoted = tuple(_QUOTED_RE.finditer(clause))
    nouns = tuple(_CITATION_NOUN_RE.finditer(clause))
    markers = tuple(_CITATION_REPLACE_MARKER_RE.finditer(clause))
    if len(quoted) != 2 or len(nouns) != 2 or len(markers) != 1:
        return None
    first_quote, second_quote = quoted
    first_noun, second_noun = nouns
    marker = markers[0]
    if not (
        first_noun.start()
        < first_quote.start()
        < marker.start()
        < second_noun.start()
        < second_quote.start()
    ):
        return None
    if any(
        segment.strip(" \t\r\n,;:()")
        for segment in (
            clause[first_noun.end() : first_quote.start()],
            clause[first_quote.end() : marker.start()],
            clause[marker.end() : second_noun.start()],
            clause[second_noun.end() : second_quote.start()],
        )
    ):
        return None
    if clause[second_quote.end() :].strip(" \t\r\n,;:."):
        return None

    mixed_patterns = (
        _INSERT_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _INSERT_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(pattern.search(clause) is not None for pattern in mixed_patterns):
        return None

    def payload_span(match: re.Match[str]) -> tuple[int, int] | None:
        for group_name in ("polish", "ascii"):
            if match.group(group_name) is not None:
                return match.start(group_name), match.end(group_name)
        return None

    old_span = payload_span(first_quote)
    new_span = payload_span(second_quote)
    if old_span is None or new_span is None:
        return None
    old_witness = _scan_exact_quoted_citation(
        clause,
        start=old_span[0],
        end=old_span[1],
    )
    new_witness = _scan_exact_quoted_citation(
        clause,
        start=new_span[0],
        end=new_span[1],
    )
    if old_witness is None or new_witness is None:
        return None

    target = _scoped_target(
        _target_chain_before(clause, first_noun.start(), start=target_start),
        scope,
    )
    if target is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_CITATION_TARGET_MISSING",
            reason="quoted citation replacement has no typed containing target",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.REPLACE_TEXT),
        kind=PLInstructionKind.REPLACE_TEXT,
        target=target,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_REPLACE_EXACT_CITATION_QUOTED",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason=(
                "citation nouns, quoted typed citation payloads, and one replacement "
                "marker are source-explicit"
            ),
        ),
        old_text=PLTextPayload(
            text=old_witness.source_text,
            source_span=PLSourceSpan(first_quote.start(), first_quote.end()),
        ),
        new_text=PLTextPayload(
            text=new_witness.source_text,
            source_span=PLSourceSpan(second_quote.start(), second_quote.end()),
        ),
        notes=("quoted_citation_payloads",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _parse_structural_repeal(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    marker: re.Match[str],
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult:
    """Read the complete whole-unit repeal subject in either word order."""
    before = _scan_target_tokens(structural.text, start=structural.start, end=marker.start())
    after = _scan_target_tokens(structural.text, start=marker.end())
    before_list = not after and len(before) > 1 and len({token.kind for token in before}) == 1
    members = before if before_list else after
    list_form = len(members) > 1
    if list_form and (
        len({token.kind for token in members}) != 1
        or not all(
            _target_list_connector_is_explicit(structural.text, start=_token_span(clause, left).end, end=right.start)
            for left, right in zip(members, members[1:], strict=False)
        )
    ):
        return _residual(
            source_work_id=source_work_id, target_work_id=target_work_id, text=clause, span=span,
            rule_id="POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED",
            reason="the repeal list has multiple targets without an established common level and conjunctions",
        )

    if before_list:
        after_start = marker.end()
        subject_end = _token_span(clause, before[0]).end
        subject = before[:1]
        trailing = _punctuation_only_tail(clause[:marker.start()], _token_span(clause, before[-1]).end)
    else:
        after_start = _token_span(clause, after[-1]).end if after else marker.end()
        subject_end = marker.start()
        subject = before
        trailing = not after or " ".join(structural.text[marker.end():after[0].start].split()).casefold() in {"", "przepis", "przepisy"}
        if before and after:
            trailing = trailing and _KIND_RANK[before[-1].kind] < _KIND_RANK[after[0].kind]
    if (
        not trailing
        or not structural.subject(subject_end, subject, whole=not after)
        or not _punctuation_only_tail(structural.text, after_start)
    ):
        return _structural_frame_residual(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
        )

    parent = _scoped_target(_target_ref_from_tokens(() if before_list else before), scope)
    if not list_form:
        target = _scoped_target(_target_ref_from_tokens(after), parent)
        if target is None:
            return _residual(
                source_work_id=source_work_id, target_work_id=target_work_id, text=clause, span=span,
                rule_id="POLAND.AST.REPEAL_TARGET_MISSING", reason="repeal marker has no typed target",
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.REPEAL_UNIT),
            kind=PLInstructionKind.REPEAL_UNIT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.REPEAL_UNIT",
            scope_confidence=PLScopeConfidence(rung_id="explicit_source"),
        )
        return _parsed(source_work_id=source_work_id, target_work_id=target_work_id, text=clause, instruction=instruction)

    instruction_id = _instruction_id(source_work_id, span, PLInstructionKind.REPEAL_LIST)
    target_members = tuple(
        PLTargetListMember(
            member_id=f"{instruction_id}:member:{index}",
            target=PLTargetRef(
                kind=token.kind, label=token.label,
                parent=parent if parent is not None and _KIND_RANK[parent.kind] < _KIND_RANK[token.kind] else None,
                source_text=token.source_text,
            ),
            source_text=token.source_text,
            source_span=PLSourceSpan(token.start, token.end),
        )
        for index, token in enumerate(members)
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.REPEAL_LIST,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.REPEAL_TARGET_LIST_PREMARKER" if before_list else "POLAND.AST.REPEAL_TARGET_LIST",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context"
                if scope is not None or parent is not None
                else "explicit_source"
            ),
            reason="same-level target labels and conjunctions are source-explicit",
        ),
        target_members=target_members,
        group_id=instruction_id,
        notes=("target_list_order=before_marker",) if before_list else (),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _try_parse_plural_section_repeal_list(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    structural: _StructuralFrame,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse the exact numeric ``§§ 2, 3 i 4 skreśla się`` family."""

    if _SOURCE_QUOTE_RE.search(structural.text) is not None:
        return None
    marker = _REPEAL_MARKER_RE.search(structural.text)
    if marker is None:
        return None
    cursor = marker.end()
    while cursor < len(clause) and clause[cursor].isspace():
        cursor += 1
    if clause[cursor : cursor + 2] == "§§":
        payload_start = cursor
        payload_end = len(clause)
        parent_end = marker.start()
    else:
        payload_start = structural.text.find("§§", structural.start, marker.start())
        if payload_start < 0:
            return None
        payload_end = marker.start()
        parent_end = payload_start
        if not structural.text[structural.start:payload_start].strip(" \t\r\n,;:"):
            return None
        cursor = payload_start
    if clause[cursor : cursor + 2] != "§§":
        return None
    cursor += 2
    labels: list[tuple[str, int, int]] = []
    while True:
        while cursor < payload_end and clause[cursor].isspace():
            cursor += 1
        label_start = cursor
        while cursor < payload_end and clause[cursor].isdigit() and cursor - label_start < 4:
            cursor += 1
        if label_start == cursor:
            return None
        if cursor < payload_end and clause[cursor].isalpha():
            return None
        labels.append((clause[label_start:cursor], label_start, cursor))
        while cursor < payload_end and clause[cursor].isspace():
            cursor += 1
        if cursor >= payload_end or clause[cursor] in ".;":
            break
        if clause[cursor] == ",":
            cursor += 1
            continue
        if clause[cursor].casefold() == "i":
            cursor += 1
            continue
        if clause[cursor : cursor + 4].casefold() == "oraz":
            cursor += 4
            continue
        return None
    if len(labels) < 2 or clause[cursor:payload_end].strip(" \t\r\n,;."):
        return None
    tokens = _scan_target_tokens(structural.text, start=structural.start, end=parent_end)
    if not structural.subject(parent_end, tokens) or (
        payload_end == marker.start() and not _punctuation_only_tail(clause, marker.end())
    ):
        return _structural_frame_residual(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
        )
    parent = _scoped_target(_target_ref_from_tokens(tokens), scope)
    if parent is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED",
            reason="plural section repeal list has no typed containing target",
        )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.REPEAL_LIST,
    )
    target_members = tuple(
        PLTargetListMember(
            member_id=f"{instruction_id}:member:{index}",
            target=PLTargetRef(
                kind=PLTargetKind.SECTION,
                label=label,
                parent=parent,
                source_text=f"§ {label}",
            ),
            source_text=f"§ {label}",
            source_span=PLSourceSpan(label_start, label_end),
        )
        for index, (label, label_start, label_end) in enumerate(labels)
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.REPEAL_LIST,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.REPEAL_PLURAL_SECTION_LIST",
        scope_confidence=PLScopeConfidence(
            rung_id=(
                "explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            reason="plural section marker, numeric labels, and repeal marker are source-explicit",
        ),
        target_members=target_members,
        group_id=instruction_id,
        notes=("target_list_kind=plural_section",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _same_level_target_connector_is_explicit(text: str, *, start: int, end: int) -> bool:
    """Prove the bounded connector between repeated same-level targets.

    A comma-only separator is source-explicit in a target enumeration; a bare
    whitespace separator is not.  Repeated ``w``/``we`` prepositions are also
    admitted because historical clauses commonly write ``art. 7, w art. 8``.
    This helper owns only the list connector and never chooses a target from
    an untyped token.
    """

    connector = text[start:end]
    words = _source_words(connector)
    if any(word not in {"i", "oraz", "w", "we"} for word in words):
        return False
    if not words:
        return any(character in connector for character in ",;")
    return True


def _replacement_operand_relation_is_explicit(text: str) -> bool:
    """Prove a quoted pair's bounded replacement-noun relation."""

    operand_nouns = _TEXT_REPLACEMENT_OPERAND_NOUNS | {
        "słowo",
        "słowa",
        "słowem",
        "słowami",
        "tekst",
        "tekstu",
        "treść",
        "treści",
    }
    words = _source_words(text)
    return bool(words) and any(word in operand_nouns for word in words) and all(
        word in operand_nouns or word in _TEXT_REPLACEMENT_CONNECTOR_WORDS
        for word in words
    )


def _try_parse_same_level_text_replacement_list(
    *,
    clause: str,
    source_work_id: str,
    target_work_id: str,
    span: PLSourceSpan,
    target_start: int,
    scope: PLTargetRef | None,
) -> PLAmendmentParseResult | None:
    """Parse one exact replacement shared by a same-level target list.

    The production is deliberately narrower than a general target-list
    expander: exactly two quoted payloads, one ``zastępuje się`` marker, all
    target tokens at one level, explicit list connectors, and no trailing
    semantic qualifier.  Each target becomes its own typed sequence step, so
    replay never has to infer that one operation applies to siblings.
    """

    quoted = tuple(_QUOTED_RE.finditer(clause))
    marker = _REPLACE_WORDS_RE.search(clause)
    if len(quoted) != 2 or marker is None:
        return None
    marker_text = marker.group(0).casefold()
    if not marker_text.startswith("zast"):
        return None
    if not (quoted[0].start() < marker.start() < quoted[1].start()):
        return None
    if clause[quoted[1].end() :].strip(" \t,;:."):
        return None
    marker_operand = re.sub(
        r"zast[eę]puje\s+si[eę]",
        " ",
        marker.group(0),
        flags=re.IGNORECASE,
    )
    if not _replacement_operand_relation_is_explicit(
        marker_operand + " " + clause[marker.end() : quoted[1].start()]
    ):
        return None

    mixed_patterns = (
        _INSERT_WORDS_RE,
        _DELETE_WORDS_RE,
        _REPEAL_MARKER_RE,
        _PUNCTUATION_RE,
        _REPLACE_MARKER_RE,
        _INSERT_MARKER_RE,
        _REN_NUMBER_RE,
    )
    if any(pattern.search(clause) is not None for pattern in mixed_patterns):
        return None

    target_tokens = _scan_target_tokens(
        clause,
        start=target_start,
        end=quoted[0].start(),
    )
    if len(target_tokens) < 2:
        return None
    first_kind = target_tokens[0].kind
    if any(token.kind is not first_kind for token in target_tokens):
        return None
    if not _replacement_operand_relation_is_explicit(
        clause[target_tokens[-1].end : quoted[0].start()]
    ):
        return None
    if any(
        not _same_level_target_connector_is_explicit(
            clause,
            start=left.end,
            end=right.start,
        )
        for left, right in zip(target_tokens, target_tokens[1:], strict=False)
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_TARGET_LIST_UNADMITTED",
            reason=(
                "same-level replacement target list has an unproved connector; "
                "no sibling target may be inferred"
            ),
        )

    old_text = quoted[0].group("polish") or quoted[0].group("ascii")
    new_text = quoted[1].group("polish") or quoted[1].group("ascii")
    if not old_text or not new_text:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_TARGET_LIST_PAYLOAD_MISSING",
            reason="same-level replacement list did not carry two non-empty quotes",
        )

    confidence = PLScopeConfidence(
        rung_id=(
            "explicit_source_with_context" if scope is not None else "explicit_source"
        ),
        reason="same-level targets, connectors, and one exact replacement pair are source-explicit",
    )
    instruction_id = _instruction_id(
        source_work_id,
        span,
        PLInstructionKind.COMPOUND_SEQUENCE,
    )
    operations = tuple(
        PLCompoundOperation(
            operation_id=f"{instruction_id}:step:{index}",
            kind=PLInstructionKind.REPLACE_TEXT,
            target=_scoped_target(
                PLTargetRef(
                    kind=token.kind,
                    label=token.label,
                    source_text=token.source_text,
                ),
                scope,
            )
            or PLTargetRef(
                kind=token.kind,
                label=token.label,
                source_text=token.source_text,
            ),
            source_text=clause[token.start : quoted[1].end()],
            rule_id="POLAND.AST.TEXT_REPLACE_EXACT_WORDS_TARGET_LIST",
            source_span=PLSourceSpan(token.start, quoted[1].end()),
            scope_confidence=confidence,
            old_text=PLTextPayload(
                text=old_text,
                source_span=PLSourceSpan(quoted[0].start(), quoted[0].end()),
            ),
            new_text=PLTextPayload(
                text=new_text,
                source_span=PLSourceSpan(quoted[1].start(), quoted[1].end()),
            ),
        )
        for index, token in enumerate(target_tokens)
    )
    instruction = PLAmendmentInstruction(
        instruction_id=instruction_id,
        kind=PLInstructionKind.COMPOUND_SEQUENCE,
        target=None,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id="POLAND.AST.TEXT_REPLACE_EXACT_WORDS_TARGET_LIST",
        scope_confidence=confidence,
        compound_operations=operations,
        group_id=instruction_id,
        notes=(f"same_level_target_count={len(target_tokens)}",),
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def _parse_unit_insertion(
    clause: str, *, source_work_id: str, target_work_id: str,
    span: PLSourceSpan, structural: _StructuralFrame, scope: PLTargetRef | None,
    insert: re.Match[str],
) -> PLAmendmentParseResult:
    before = _scan_target_tokens(
        structural.text,
        start=structural.start,
        end=insert.start(),
        allow_positions=True,
    )
    # Only the lexical span between ``dodaje się`` and the payload
    # boundary can name the inserted unit.  Scanning through a quoted
    # payload makes a second target-like citation look like a sibling and
    # would let the old ``after[0]`` shortcut drop it silently.
    insertion_target_end = len(clause)
    colon = clause.find(":", insert.end())
    if colon >= 0:
        insertion_target_end = min(insertion_target_end, colon)
    quoted_after_marker = _QUOTED_RE.search(clause, insert.end())
    if quoted_after_marker is not None:
        insertion_target_end = min(insertion_target_end, quoted_after_marker.start())
    after = _scan_target_tokens(
        structural.text,
        start=insert.end(),
        end=insertion_target_end,
        allow_positions=True,
    )
    # Tokens before the marker name an explicit parent (usually after
    # ``w``/``po``); the first token after it names the inserted unit.
    inserted = after[0] if after else None
    parent = _scoped_target(_target_ref_from_tokens(before), scope)
    if inserted is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.INSERT_TARGET_MISSING",
            reason="insertion marker has no typed inserted target",
        )
    if len(after) > 1:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.INSERT_TARGET_LIST_UNADMITTED",
            reason=(
                "insertion marker names multiple same-level targets; an explicit "
                "enumerated insertion production is required"
            ),
        )
    if inserted.source_text.casefold().startswith(
        ("punkty", "podpunkty", "ustępy", "ustepy")
    ) and _INSERT_TARGET_PLURAL_TAIL_RE.search(
        clause, inserted.end, insertion_target_end
    ) is not None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.INSERT_TARGET_LIST_UNADMITTED",
            reason=(
                "plural insertion marker carries more than one numeric label; "
                "an explicit enumerated insertion production is required"
            ),
        )
    # ``po X dodaje się Y`` names X as a preceding sibling anchor, while
    # ``w X dodaje się Y`` names X as the containing parent.  Keeping that
    # distinction here prevents lowering from accidentally nesting a new
    # article inside its predecessor.
    preceding_anchor = bool(before) and structural.subject(insert.start(), before, sibling=True)
    if (
        not preceding_anchor and not structural.subject(insert.start(), before)
        or parent is not None and (
            parent.kind is not inserted.kind if preceding_anchor else _KIND_RANK[parent.kind] >= _KIND_RANK[inserted.kind]
        )
    ):
        return _structural_frame_residual(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
        )
    target_parent = None if preceding_anchor else parent
    target = PLTargetRef(
        kind=inserted.kind,
        label=inserted.label,
        parent=target_parent,
        source_text=inserted.source_text,
    )
    payload = _read_insertion_payload(clause, colon, insert.end(), inserted) if colon == insertion_target_end else None
    if payload is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.INSERT_PAYLOAD_MISSING",
            reason="insertion marker has no admitted payload after a colon",
        )
    instruction = PLAmendmentInstruction(
        instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.INSERT_UNIT),
        kind=PLInstructionKind.INSERT_UNIT,
        target=target,
        anchor=parent,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_text=clause,
        source_span=span,
        rule_id=(
            "POLAND.AST.INSERT_POSITION"
            if inserted.kind is PLTargetKind.POSITION
            or (parent is not None and parent.kind is PLTargetKind.POSITION)
            else "POLAND.AST.INSERT_UNIT"
        ),
        scope_confidence=PLScopeConfidence(
            rung_id="explicit_source_with_context" if parent is not None else "explicit_source"
        ),
        payload=payload,
    )
    return _parsed(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        instruction=instruction,
    )


def parse_poland_amendment_clause(
    text: str,
    *,
    source_work_id: str,
    target_work_id: str = "",
    source_span: PLSourceSpan | None = None,
    scope: PLTargetRef | None = None,
    source_article: str = "",
    source_heading: PLTargetRef | None = None,
    quoted_paragraph_spans: tuple[PLSourceSpan, ...] = (),
) -> PLAmendmentParseResult:
    """Parse one clause into one typed instruction or one residual.

    This function intentionally handles one clause at a time.  Callers that
    have a source article with several nested changes should provide one
    ``PLSourceClause`` per source-owned unit and use
    :func:`parse_poland_amendment_program` to preserve source order.
    """

    if not isinstance(text, str) or not text.strip():
        raise PLAmendmentParseError("amendment clause text must be non-empty")
    if not source_work_id.strip():
        raise PLAmendmentParseError("source_work_id must be non-empty")
    clause = text.strip()
    return _parse_poland_clause(
        clause, source_work_id=source_work_id, target_work_id=target_work_id,
        source_span=source_span, scope=scope, source_article=source_article,
        source_heading=source_heading, quoted_paragraph_spans=quoted_paragraph_spans,
        citation=poland_governing_citation(clause, {}),
    )


def _parse_poland_clause(
    clause: str,
    *,
    source_work_id: str,
    target_work_id: str,
    source_span: PLSourceSpan | None,
    scope: PLTargetRef | None,
    source_article: str,
    source_heading: PLTargetRef | None,
    quoted_paragraph_spans: tuple[PLSourceSpan, ...],
    citation: _PLGoverningCitation | None,
    quoted_act: PLSourceSpan | None = None,
) -> PLAmendmentParseResult:
    span = _span_for_clause(clause, source_span)
    if quoted_act is not None:
        clause = _without_governing_operand(clause, quoted_act)
    frame, quotations = poland_source_quotations(clause)
    family = _FAMILY_PREFILTER_RE.search(frame)
    if family is None:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.UNSUPPORTED_FAMILY",
            reason="no admitted Polish amendment-family marker",
        )
    replacement = _REPLACE_MARKER_RE.match(frame, family.start())
    separator = _replacement_separator(clause, replacement.end()) if replacement is not None else None
    payload_start = separator + 1 if separator is not None and clause[separator] == ":" else None
    # The full-unit operator introduces the following wording. Verbs inside
    # that operand cannot choose the action on the host provision.
    operator_frame = frame[:replacement.end()] if replacement is not None else frame
    if any(_negates_amendment_marker(clause, marker.start()) for marker in _FAMILY_PREFILTER_RE.finditer(operator_frame)):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.NEGATED_AMENDMENT_MARKER",
            reason="a negated amendment verb does not authorize a change",
        )
    if _has_quoted_local_selector(frame, quotations, before=family.start()):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.NAMED_PROVISION_SELECTOR_UNADMITTED",
            reason="a quoted local heading qualifies the target and its address is unresolved",
        )

    action_markers = tuple(
        match
        for pattern in (
            _REPLACE_WORDS_RE,
            _INSERT_WORDS_RE,
            _DELETE_WORDS_RE,
            _PUNCTUATION_RE,
            _REPEAL_MARKER_RE,
            _REPLACE_MARKER_RE,
            _INSERT_MARKER_RE,
            _REN_NUMBER_RE,
        )
        if (match := pattern.search(operator_frame)) is not None
    )
    action_end = min((match.start() for match in action_markers), default=len(clause))
    target_start = _source_article_heading_end(
        clause,
        source_article=source_article,
        source_heading=source_heading,
        action_end=action_end,
        governing_act=citation.act_span if citation is not None else None,
    )
    structural = _StructuralFrame.from_clause(clause, target_start, citation)

    candidate_repeal = _REPEAL_MARKER_RE.match(frame, family.start())
    structural_repeal = (
        candidate_repeal is not None and _DELETE_WORDS_RE.match(frame, family.start()) is None
        and _SOURCE_QUOTE_RE.search(structural.text) is None
    )
    if replacement is None and not structural_repeal and (
        _CONDITIONAL_INTRODUCER_RE.search(frame, target_start, family.start()) is not None
    ):
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.OPERATIVE_CONDITION_UNRESOLVED",
            reason="the operation depends on a condition in its governing instruction",
        )

    range_match = _first_unquoted_range(structural.text, start=structural.start, end=action_end)
    if range_match is not None:
        marker = range_match.group("marker")
        start_label = range_match.group("start")
        end_label = range_match.group("end")
        if marker is None or start_label is None or end_label is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.RANGE_ENDPOINT_INVALID",
                reason="range target did not carry all typed endpoint fields",
            )
        if not start_label.isdigit() or not end_label.isdigit():
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.RANGE_ENDPOINT_NOT_ORDERABLE",
                reason="range endpoints are not plain ordered numeric labels",
            )
        start_number = int(start_label)
        end_number = int(end_label)
        if end_number < start_number or end_number - start_number > 256:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.RANGE_ENDPOINT_INVALID",
                reason="range endpoints are reversed or exceed the bounded member limit",
            )
        try:
            range_kind = _marker_kind(marker)
        except PLAmendmentParseError as exc:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.RANGE_ENDPOINT_INVALID",
                reason=str(exc),
            )
        expected_labels = tuple(range(start_number, end_number + 1))
        parent_tokens = _scan_target_tokens(structural.text, start=structural.start, end=range_match.start())
        group = _TargetToken(range_kind, start_label, range_match.start(), range_match.end(), range_match.group())
        if not structural.subject(action_end, (*parent_tokens, group), whole=structural_repeal):
            return _structural_frame_residual(
                clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
            )
        parent = _scoped_target(_target_ref_from_tokens(parent_tokens), scope)
        repeal_marker = _REPEAL_MARKER_RE.match(operator_frame, action_end)
        if repeal_marker is not None:
            if not _punctuation_only_tail(clause, repeal_marker.end()):
                return _structural_frame_residual(
                    clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
                )
            target_members = tuple(
                PLTargetListMember(
                    member_id=(
                        f"{_instruction_id(source_work_id, span, PLInstructionKind.REPEAL_LIST)}"
                        f":member:{index}"
                    ),
                    target=PLTargetRef(
                        kind=range_kind,
                        label=str(label),
                        parent=parent,
                        source_text=f"{marker} {label}",
                    ),
                    source_text=f"{marker} {label}",
                    source_span=PLSourceSpan(range_match.start(), range_match.end()),
                )
                for index, label in enumerate(expected_labels)
            )
            if parent is not None or target_members:
                instruction_id = _instruction_id(
                    source_work_id,
                    span,
                    PLInstructionKind.REPEAL_LIST,
                )
                instruction = PLAmendmentInstruction(
                    instruction_id=instruction_id,
                    kind=PLInstructionKind.REPEAL_LIST,
                    target=None,
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    source_text=clause,
                    source_span=span,
                    rule_id="POLAND.AST.REPEAL_RANGE_ENUMERATED",
                    scope_confidence=PLScopeConfidence(
                        rung_id=(
                            "explicit_source_with_context"
                            if scope is not None or parent is not None
                            else "explicit_source"
                        ),
                        reason=(
                            "numeric range endpoints and repeal marker are source-explicit"
                        ),
                    ),
                    target_members=target_members,
                    group_id=instruction_id,
                    notes=(
                        f"range_start={start_number}",
                        f"range_end={end_number}",
                    ),
                )
                return _parsed(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    text=clause,
                    instruction=instruction,
                )
        return _build_enumerated_compound_result(
            clause=clause,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            span=span,
            target_kind=range_kind,
            target_labels=expected_labels,
            parent=parent,
            marker_text=marker,
            payload_start=payload_start,
            scope=scope,
            rule_id="POLAND.AST.REPLACE_RANGE_ENUMERATED",
            notes=(f"range_start={start_number}", f"range_end={end_number}"),
        )

    insert = _INSERT_MARKER_RE.match(frame, action_end)
    inserted_unit = (
        insert is not None
        and _TARGET_TOKEN_RE.match(frame, len(frame) - len(frame[insert.end():].lstrip())) is not None
    )
    if replacement is None and not inserted_unit:
        for structural_reader in (
            _try_parse_punctuation_insert_sequence,
            _try_parse_compound_renumber_insert,
            _try_parse_existing_unit_renumber,
        ):
            parsed = structural_reader(
                clause=clause, source_work_id=source_work_id, target_work_id=target_work_id,
                span=span, structural=structural, scope=scope,
            )
            if parsed is not None:
                return parsed
        for reader in (
            _try_parse_insert_after_words,
            _try_parse_insert_at_end,
            _try_parse_compound_text_insertions,
            _try_parse_compound_text_replacements,
            _try_parse_citation_replacement,
            _try_parse_quoted_citation_replacement,
            _try_parse_same_level_text_replacement_list,
            _try_parse_delete_words_prefix,
        ):
            parsed = reader(
                clause=clause,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                span=span,
                target_start=target_start,
                scope=scope,
            )
            if parsed is not None:
                return parsed
    elif replacement is not None:
        paired_paragraph_replacement = _try_parse_paired_paragraph_replacement(
            clause=clause,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            span=span,
            structural=structural,
            action_start=action_end,
            scope=scope,
            quoted_paragraph_spans=quoted_paragraph_spans,
        )
        if paired_paragraph_replacement is not None:
            return paired_paragraph_replacement

    if structural_repeal and candidate_repeal is not None:
        plural = _try_parse_plural_section_repeal_list(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id,
            span=span, structural=structural, scope=scope,
        )
        if plural is not None:
            return plural
        return _parse_structural_repeal(
            clause=clause, source_work_id=source_work_id, target_work_id=target_work_id,
            span=span, structural=structural, marker=candidate_repeal, scope=scope,
        )

    quoted = _QUOTED_RE.search(structural.text if replacement is not None else clause, 0, action_end)
    target_prefix_end = quoted.start() if quoted is not None else action_end
    target_tokens = _scan_target_tokens(
        structural.text if replacement is not None else clause,
        start=structural.start if replacement is not None else target_start,
        end=target_prefix_end,
    )
    if replacement is not None and len(target_tokens) >= 2 and len({token.kind for token in target_tokens}) == 1:
        connectors_valid = all(
            _target_list_connector_is_explicit(
                clause,
                start=left.end,
                end=right.start,
            )
            for left, right in zip(target_tokens, target_tokens[1:], strict=False)
        )
        numeric_labels = tuple(
            int(token.label) for token in target_tokens if token.label.isdigit()
        )
        if connectors_valid and len(numeric_labels) == len(target_tokens):
            if (
                not structural.subject(target_tokens[0].end, target_tokens[:1])
                or not _punctuation_only_tail(clause[:action_end], _token_span(clause, target_tokens[-1]).end)
            ):
                return _structural_frame_residual(
                    clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
                )
            return _build_enumerated_compound_result(
                clause=clause,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                span=span,
                target_kind=target_tokens[0].kind,
                target_labels=numeric_labels,
                parent=_scoped_target(
                    _target_chain_before(
                        clause,
                        target_tokens[0].start,
                        start=target_start,
                    ),
                    scope,
                ),
                marker_text=_marker_text_for_kind(target_tokens[0].kind),
                payload_start=payload_start,
                scope=scope,
                rule_id="POLAND.AST.REPLACE_LIST_ENUMERATED",
                notes=("target_list=explicit_same_level",),
            )

    if action_markers:
        target_ranks = tuple(_KIND_RANK[token.kind] for token in target_tokens)
        if any(
            current <= previous
            for previous, current in zip(target_ranks, target_ranks[1:], strict=False)
        ):
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TARGET_CHAIN_AMBIGUOUS",
                reason=(
                    "multiple or non-monotone target components precede the action "
                    "marker; an exact compound enumeration is required"
                ),
            )

    if replacement is not None:
        target = _scoped_target(_target_ref_from_tokens(target_tokens), scope)
        if not target_tokens or not structural.subject(replacement.start(), target_tokens):
            return _structural_frame_residual(
                clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
                rule_id="POLAND.AST.WHOLE_REPLACEMENT_SCOPE_UNPROVED",
            )
        payload = _payload_after_replacement_marker(clause, replacement.end())
        if target is None or payload is None:
            reason = "full-unit replacement requires a typed target and one bounded wording operand"
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.REPLACE_UNIT_INCOMPLETE",
                reason=reason,
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.REPLACE_UNIT),
            kind=PLInstructionKind.REPLACE_UNIT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.REPLACE_UNIT",
            scope_confidence=PLScopeConfidence(
                rung_id="explicit_source_with_context" if scope is not None else "explicit_source"
            ),
            payload=payload,
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )

    if inserted_unit and insert is not None:
        return _parse_unit_insertion(
            clause, source_work_id=source_work_id, target_work_id=target_work_id,
            span=span, structural=structural, scope=scope, insert=insert,
        )

    # Exact word/phrase families are checked before structural ``dodaje się``
    # because both may occur in a single clause.
    replacement_words = _REPLACE_WORDS_RE.search(clause)
    quoted = _quoted_payloads(clause)
    if replacement_words is not None and len(quoted) == 2:
        target = _scoped_target(
            _target_chain_before_action(
                clause,
                replacement_words.start(),
                start=target_start,
            ),
            scope,
        )
        if target is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_REPLACE_TARGET_MISSING",
                reason="exact word replacement has no typed containing target",
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.REPLACE_TEXT),
            kind=PLInstructionKind.REPLACE_TEXT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_EXACT_WORDS",
            scope_confidence=PLScopeConfidence(
                rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
                reason="containing target parsed from the same clause",
            ),
            old_text=quoted[0],
            new_text=quoted[1],
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )

    insert_words = _INSERT_WORDS_RE.search(clause)
    if insert_words is not None and len(quoted) == 2:
        target = _scoped_target(
            _target_chain_before_action(
                clause,
                insert_words.start(),
                start=target_start,
            ),
            scope,
        )
        if target is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_INSERT_TARGET_MISSING",
                reason="exact word insertion has no typed containing target",
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.INSERT_TEXT),
            kind=PLInstructionKind.INSERT_TEXT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.TEXT_INSERT_EXACT_WORDS",
            scope_confidence=PLScopeConfidence(rung_id="explicit_source"),
            old_text=quoted[0],
            new_text=quoted[1],
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )

    delete_words = _DELETE_WORDS_RE.search(clause)
    if delete_words is not None:
        delete_list = _plain_delete_words_list(clause, delete_words.end())
        if delete_list is not None:
            target = _scoped_target(
                _target_chain_before_action(
                    clause,
                    delete_words.start(),
                    start=target_start,
                ),
                scope,
            )
            if target is None:
                return _residual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    text=clause,
                    span=span,
                    rule_id="POLAND.AST.TEXT_DELETE_LIST_TARGET_MISSING",
                    reason="exact word deletion list has no typed containing target",
                )
            instruction = PLAmendmentInstruction(
                instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.DELETE_TEXT),
                kind=PLInstructionKind.DELETE_TEXT,
                target=target,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                source_text=clause,
                source_span=span,
                rule_id="POLAND.AST.TEXT_DELETE_EXACT_WORDS_LIST",
                scope_confidence=PLScopeConfidence(
                    rung_id="explicit_source_with_context" if scope is not None else "explicit_source"
                ),
                text_edits=tuple(PLTextEdit(old_text=payload) for payload in delete_list),
            )
            return _parsed(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                instruction=instruction,
            )
    if delete_words is not None and len(quoted) == 1:
        quoted_span = quoted[0].source_span
        if quoted_span is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_DELETE_PAYLOAD_MISSING",
                reason="exact text deletion payload has no source span witness",
            )
        between = clause[delete_words.end() : quoted_span.start]
        tail = clause[quoted_span.end :].strip(" \t,;:.")
        if (
            quoted_span.start <= delete_words.end()
            or between.strip(" \t,;:")
            or tail
        ):
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_DELETE_PAYLOAD_NOT_ADJACENT",
                reason=(
                    "exact text deletion requires its sole quoted payload "
                    "immediately after the deletion noun; a later quote belongs "
                    "to another action or an unadmitted compound"
                ),
            )
        target = _scoped_target(
            _target_chain_before_action(
                clause,
                delete_words.start(),
                start=target_start,
            ),
            scope,
        )
        if target is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_DELETE_TARGET_MISSING",
                reason="exact word deletion has no typed containing target",
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.DELETE_TEXT),
            kind=PLInstructionKind.DELETE_TEXT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.TEXT_DELETE_EXACT_WORDS",
            scope_confidence=PLScopeConfidence(rung_id="explicit_source"),
            old_text=quoted[0],
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )

    if delete_words is not None and not quoted:
        return _residual(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            span=span,
            rule_id="POLAND.AST.TEXT_DELETE_PAYLOAD_MISSING",
            reason=(
                "exact text deletion names a word/sentence/digit operand but "
                "carries no quoted payload; structural repeal is not inferred"
            ),
        )

    punctuation = _PUNCTUATION_RE.search(clause)
    if punctuation is not None:
        old_token = punctuation.group("old")
        new_token = punctuation.group("new")
        old_symbol = _punctuation_symbol(old_token or "")
        new_symbol = _punctuation_symbol(new_token or "")
        if not _punctuation_only_tail(clause, punctuation.end()):
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.FAMILY_NOT_ADMITTED",
                reason=(
                    "punctuation replacement is combined with another action; "
                    "the compound clause needs an explicit multi-operation production"
                ),
            )
        if old_symbol is None or new_symbol is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_REPLACE_PUNCTUATION_INVALID",
                reason="punctuation replacement token did not map to a canonical symbol",
            )
        target = _scoped_target(
            _target_chain_before_action(
                clause,
                punctuation.start(),
                start=target_start,
            ),
            scope,
        )
        if target is None:
            return _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                span=span,
                rule_id="POLAND.AST.TEXT_REPLACE_PUNCTUATION_TARGET_MISSING",
                reason="punctuation replacement has no typed containing target",
            )
        instruction = PLAmendmentInstruction(
            instruction_id=_instruction_id(
                source_work_id,
                span,
                PLInstructionKind.REPLACE_TEXT,
            ),
            kind=PLInstructionKind.REPLACE_TEXT,
            target=target,
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            source_text=clause,
            source_span=span,
            rule_id="POLAND.AST.TEXT_REPLACE_PUNCTUATION",
            scope_confidence=PLScopeConfidence(
                rung_id="explicit_source_with_context" if scope is not None else "explicit_source",
                reason="punctuation operands and containing target are source-explicit",
            ),
            old_text=PLTextPayload(
                text=old_symbol,
                source_span=PLSourceSpan(punctuation.start("old"), punctuation.end("old")),
            ),
            new_text=PLTextPayload(
                text=new_symbol,
                source_span=PLSourceSpan(punctuation.start("new"), punctuation.end("new")),
            ),
        )
        return _parsed(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
            text=clause,
            instruction=instruction,
        )

    renumber = _REN_NUMBER_RE.match(frame, family.start())
    if renumber is not None:
        tokens = _scan_target_tokens(structural.text, start=structural.start, end=renumber.start())
        if (
            not structural.subject(renumber.start(), tokens)
            or not _punctuation_only_tail(clause, renumber.end())
        ):
            return _structural_frame_residual(
                clause=clause, source_work_id=source_work_id, target_work_id=target_work_id, span=span,
            )
        target = _scoped_target(_target_ref_from_tokens(tokens), scope)
        label = renumber.group("label")
        marker = renumber.group("marker")
        if target is not None and label is not None and marker is not None:
            try:
                destination_kind = _marker_kind(marker)
            except PLAmendmentParseError as exc:
                return _residual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    text=clause,
                    span=span,
                    rule_id="POLAND.AST.RENUMBER_DESTINATION_INVALID",
                    reason=str(exc),
                )
            if destination_kind is not target.kind:
                return _residual(
                    source_work_id=source_work_id,
                    target_work_id=target_work_id,
                    text=clause,
                    span=span,
                    rule_id="POLAND.AST.RENUMBER_DESTINATION_LEVEL_MISMATCH",
                    reason=(
                        "singular renumber destination level differs from the source; "
                        "an explicit compound content-wrap production is required"
                    ),
                )
            destination = PLTargetRef(
                kind=destination_kind,
                label=label.lower().rstrip("."),
                source_text=renumber.group(0),
            )
            instruction = PLAmendmentInstruction(
                instruction_id=_instruction_id(source_work_id, span, PLInstructionKind.RENUMBER_UNIT),
                kind=PLInstructionKind.RENUMBER_UNIT,
                target=target,
                destination=destination,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                source_text=clause,
                source_span=span,
                rule_id="POLAND.AST.RENUMBER_EXPLICIT",
                scope_confidence=PLScopeConfidence(rung_id="explicit_source"),
            )
            return _parsed(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=clause,
                instruction=instruction,
            )

    if insert is not None:
        return _parse_unit_insertion(
            clause, source_work_id=source_work_id, target_work_id=target_work_id,
            span=span, structural=structural, scope=scope, insert=insert,
        )

    return _residual(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        text=clause,
        span=span,
        rule_id="POLAND.AST.FAMILY_NOT_ADMITTED",
        reason="family marker was present but its typed production did not validate",
    )


def parse_poland_amendment_program(
    clauses: Iterable[PLSourceClause],
    *,
    source_work_id: str,
    target_work_id: str,
    source_article: str = "",
    declared_scope: PLTargetRef | None = None,
    drafting_policy: PLDraftingPolicy | None = None,
    target_metadata: Mapping[str, PolandActMetadata] | None = None,
) -> PLAmendmentProgram:
    """Parse ordered source clauses while conserving every input unit.

    A metadata mapping requests agreement with independently supplied target
    records before compilation. Syntax-only callers may omit the mapping.
    Hiding quoted act words requires agreement even during syntax-only parsing.
    """

    changes: list[PLAmendmentInstruction] = []
    residuals: list[PLParserResidual] = []
    spans: list[PLSourceSpan] = []
    for clause in clauses:
        if clause.source_work_id != source_work_id:
            raise PLAmendmentParseError(
                "program source_work_id does not match a clause source_work_id"
            )
        if clause.target_work_id != target_work_id:
            raise PLAmendmentParseError(
                "program target_work_id does not match a clause target_work_id"
            )
        raw = clause.text.strip()
        scope = clause.scope or declared_scope
        citation = poland_governing_citation(raw, target_metadata or {})
        operand = None
        if (
            citation is not None
            and (target_metadata is not None or citation.contains_quoted_title)
            and target_work_id not in citation.target_ids
        ):
            result = _residual(
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                text=raw,
                span=_span_for_clause(raw, clause.span),
                rule_id="POLAND.AST.GOVERNING_ACT_UNPROVED",
                reason="the printed governing act could not be bound to the requested work",
            )
        else:
            operand = citation.act_span if citation is not None and citation.contains_quoted_title else None
            result = _parse_poland_clause(
                raw,
                source_work_id=source_work_id,
                target_work_id=target_work_id,
                source_span=clause.span,
                scope=scope,
                source_article=clause.article_label or source_article,
                source_heading=clause.source_heading,
                quoted_paragraph_spans=clause.quoted_paragraph_spans,
                citation=citation,
                quoted_act=operand,
            )
        instruction = result.instruction
        if instruction is not None and scope is not None and not _instruction_within_scope(instruction, scope):
            result = _residual(
                source_work_id=source_work_id, target_work_id=target_work_id, text=raw,
                span=_span_for_clause(raw, clause.span),
                rule_id=POLAND_GOVERNING_CHAPEAU_UNPROVED,
                reason=f"the complete amendment target is outside its governing scope {scope.source_text!r}",
            )
        if result.instruction is not None:
            changes.append(result.instruction if operand is None else replace(result.instruction, source_text=clause.text))
        elif result.residual is not None:
            residual = result.residual
            if operand is not None:
                reason = residual.reason.removesuffix(f"; source={result.source_text[:400]!r}")
                residual = replace(residual, source_text=clause.text, reason=f"{reason}; source={clause.text[:400]!r}")
            residuals.append(residual)
        else:
            raise AssertionError("parser result lost its typed carrier")
        if clause.span is not None:
            spans.append(clause.span)
    return PLAmendmentProgram(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_article=source_article,
        declared_scope=declared_scope,
        changes=tuple(changes),
        residuals=tuple(residuals),
        source_spans=tuple(spans),
        drafting_policy_id=(
            drafting_policy.policy_id
            if drafting_policy is not None
            else PLDraftingPolicyId.UNSELECTED
        ),
    )


def _instruction_within_scope(instruction: PLAmendmentInstruction, scope: PLTargetRef) -> bool:
    addresses: list[PLTargetRef | None] = [
        member.target for member in (*instruction.members, *instruction.target_members)
    ]
    for step in (instruction, *instruction.compound_operations):
        target = step.target
        if (
            step.kind is PLInstructionKind.INSERT_UNIT and target is not None
            and target.parent is None and step.anchor is not None and step.anchor.kind is target.kind
        ):
            # Sibling insertion declares its vacant slot relative to the preceding anchor.
            target = replace(target, parent=step.anchor.parent)
        addresses.extend((target, step.anchor, step.destination))
    return all(address is None or _target_within_scope(address, scope) for address in addresses)


__all__ = [
    "PLAmendmentParseError",
    "PLDeclaredScopeParseError",
    "POLAND_AMENDMENT_PARSER_SCHEMA",
    "parse_poland_amendment_clause",
    "parse_poland_declared_scope",
    "parse_poland_amendment_program",
]
