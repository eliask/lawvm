"""Finnish statute metadata extraction — date and identifier helpers.

Pure lxml-read-only functions that extract dates, version identifiers, and
the ``johtolause`` text from amendment XML trees.  No grafter state, no
XMLStatute dependency.
"""
import calendar
import copy
import contextvars
import hashlib
import re
import weakref
from collections import OrderedDict
from lawvm.core.regex_safety import compile_classifier_regex
import datetime as dt
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache, wraps
from itertools import combinations, product
from typing import TYPE_CHECKING, Literal, NamedTuple, ParamSpec, Protocol, TypeVar, cast, runtime_checkable
from collections.abc import Callable, Generator, Iterable, Iterator

import lxml.etree as etree

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import SourceAnchor, compute_source_anchor
from lawvm.core.semantic_types import FacetKind, MetaClauseKind
from lawvm.core.unicode_folds import CF_FORMAT_CPS, ZS_NON_ASCII_SPACE_CPS
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.fi_dates import (
    FI_MONTH_GENITIVE_TO_NUMBER,
    FiDateForm,
    fi_partitive_month_number,
    match_fi_date,
    parse_fi_day_month_year,
)
from lawvm.finland.helpers import _norm_num_token, _parse_iso_date
from lawvm.finland.johtolause.meta_parse import extract_meta_surface_clauses, recognize_commencement_cue
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
)
from lawvm.finland.references.sections import (
    BodyProvisionTarget,
    BodyTailParse,
    parse_body_provision_tail,
    parse_body_provision_tail_spanned,
)
from lawvm.finland.source_formula import (
    finlex_formula_has_operative_cue,
    finlex_repeal_has_operative_cue,
)
from lawvm.finland.temporal_lowering import _extract_expiry_date_from_text

if TYPE_CHECKING:
    from lawvm.corpus_store import CorpusStore

# ---------------------------------------------------------------------------
# Structural-parse text normalisation
# ---------------------------------------------------------------------------
#
# Scope: ONLY applied to text that feeds structural parsers (johtolause,
# voimaantulosäännös, section-reference patterns).  Never applied to body
# text stored in IR nodes or compared against oracle content — we must not
# silently rewrite what a law says.
#
# Rationale: Finlex XML is published across decades by many editors and tools;
# typographic variants carry no legal meaning for identifiers.  A single
# canonical lexical layer here is clearer and more robust than adding each
# new variant to every downstream regex as the need arises.
#
# Why NOT unicodedata.normalize('NFKC', ...):
#   NFKC is tempting because it is the Unicode-blessed "compatibility
#   normalization" form, but it is lossy in ways that matter for legal text:
#     - superscript/subscript digits fold to plain digits (² → 2) — could
#       silently rewrite footnote markers or exponents
#     - Roman numeral code points fold to ASCII (Ⅳ → IV)
#     - vulgar fractions decompose (½ → "1⁄2")
#     - ligatures fold (ﬁ → fi)
#   For a high-assurance legal compiler, any silent semantic fold is wrong by
#   default.  We prefer an explicit, auditable mapping limited to:
#     - horizontal space equivalents (Unicode category Zs), all to U+0020
#     - em-dash → en-dash (a domain-specific Finlex typography mapping)

# ``ZS_NON_ASCII_SPACE_CPS`` and ``CF_FORMAT_CPS`` are imported from
# ``lawvm.core.unicode_folds`` (shared across jurisdictions, drift-guarded by
# ``tests/test_unicode_folds.py``).

# Dash variants → en-dash (U+2013), the standard Finnish range dash.
# Hyphen-minus U+002D is intentionally excluded: it is used in statute IDs
# (e.g. "1996/931") and its meaning differs from a range dash.
# U+2010 HYPHEN, U+2011 NON-BREAKING HYPHEN and U+2015 HORIZONTAL BAR are
# intentionally NOT folded either — if they ever appear in Finlex section
# ranges we want the failure to surface rather than be silently rewritten.
_DASH_TO_EN_DASH: tuple[str, ...] = (
    '\u2014',   # EM DASH — used in older Finlex XML for section ranges
)

# Pre-built translation table combining all character-level folds.  Using
# ``str.translate`` with a single table is both faster than repeated
# ``str.replace`` calls and makes the set of folds declarative in one place.
_TYPO_TRANSLATION_TABLE: dict[int, str] = {
    **{cp: ' ' for cp in ZS_NON_ASCII_SPACE_CPS},
    **{ord(ch): '\u2013' for ch in _DASH_TO_EN_DASH},
    **{cp: '' for cp in CF_FORMAT_CPS},
}
_NORMALIZE_FI_PARSE_TEXT_CACHE_MAX_CHARS = 4096
_normalized_tree_text_cache: dict[tuple[int, int], str] = {}

_P = ParamSpec("_P")
_R = TypeVar("_R")


@dataclass(frozen=True, slots=True)
class SeparateCommencementLawWitness:
    """A source witness that gives an amendment act's deferred commencement date."""

    target_statute_id: str
    commencement_statute_id: str
    source_provision_ref: str
    effective_date: dt.date
    rule_id: str
    source_text: str
    source_anchor: SourceAnchor | None = None
    target_instrument_id: str = ""
    target_instrument_version_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not all(
            type(value) is str and value
            for value in (
                self.target_statute_id,
                self.commencement_statute_id,
                self.source_provision_ref,
                self.rule_id,
                self.source_text,
            )
        ):
            raise ValueError(
                "separate commencement witnesses require non-empty string identity"
            )
        if type(self.effective_date) is not dt.date:
            raise TypeError("separate commencement effective date must be exactly date")
        if self.source_anchor is not None and type(self.source_anchor) is not SourceAnchor:
            raise TypeError("separate commencement anchor must be exactly SourceAnchor")
        if (
            type(self.target_instrument_version_ids) is not tuple
            or any(
                type(statute_id) is not str or not statute_id
                for statute_id in self.target_instrument_version_ids
            )
            or len(set(self.target_instrument_version_ids))
            != len(self.target_instrument_version_ids)
        ):
            raise TypeError(
                "separate commencement target versions must be unique strings"
            )
        has_target_identity = bool(
            self.target_instrument_id or self.target_instrument_version_ids
        )
        if has_target_identity and (
            not self.target_instrument_id
            or self.target_statute_id not in self.target_instrument_version_ids
        ):
            raise ValueError(
                "target-instrument commencement identity must own its target version"
            )
        if self.rule_id == (
            "fi_separate_commencement_target_instrument_version_v1"
        ) and (
            self.source_anchor is None
            or not has_target_identity
            or len(self.target_instrument_version_ids) != 1
        ):
            raise ValueError(
                "target-version commencement requires one exact version and anchor"
            )


@runtime_checkable
class _InternalScanSourceReader(Protocol):
    def read_source_for_internal_scan(self, sid: str) -> bytes | None: ...


@runtime_checkable
class _BulkInternalScanSourceReader(Protocol):
    def iter_source_bytes_for_internal_scan(
        self,
        *,
        min_year: int | None = None,
    ) -> Iterator[tuple[str, bytes]]: ...


_SEPARATE_COMMENCEMENT_LIST_RE = compile_classifier_regex(r'\bSeuraavat\s+lait\s+tulevat\s+voimaan\s+'
    r'(?P<day>\d{1,2})\s+päivänä\s+(?P<month>[a-zäöå]+)\s+(?P<year>\d{4})\s*:', flags=re.IGNORECASE, classifier_id="fi.metadata.separate_commencement_list_re")
_SEPARATE_COMMENCEMENT_INLINE_LIST_RE = re.compile(
    r'\b(?P<subjects>(?:Laki|Asetus|Päätös)\s+.{0,2000}?)\s+'
    r'tulevat\s+voimaan\s+'
    r'(?P<day>\d{1,2})\s+päivänä\s+(?P<month>[a-zäöå]+)\s+(?P<year>\d{4})',
    flags=re.IGNORECASE,
)
_PAREN_STATUTE_ID_RE = compile_classifier_regex(
    r'\((?P<sid>\d{1,4}/\d{4})\)',
    classifier_id="fi.metadata.paren_statute_id",
)
# One owner for the separate-commencement clause family.  Selection uses this
# classifier to batch the later-instrument witness lookup; effective-date
# resolution uses the same compiled recognizer, so the two lanes cannot drift.
_SEPARATE_COMMENCEMENT_CLAUSE_RE = compile_classifier_regex(
    r'(?:Tämän|Taman|Lain|Asetuksen|Päätöksen)\s+voimaantulosta\s+säädetään\s+'
    r'(?:valtioneuvoston\s+asetuksella|asetuksella|erikseen\s+lailla)',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.separate_commencement_clause",
)
# Parse-avoidance prefilter for the corpus-wide separate-commencement witness
# scan. The list-witness branch of the typed extractor below emits
# parenthesized statute IDs; the target-instrument branch has its own exact
# ``lailla N/YYYY`` locator in the batched path.
_PAREN_STATUTE_ID_BYTES_RE = re.compile(rb'\(\d{1,4}/\d{4}\)')
# Bounded source-byte locator for the exact target-instrument-version form,
# which cites a law as ``1184/2000`` without parentheses.  This is still only
# a prefilter; the typed clause extractor owns the witness and its authority.
_STATUTE_ID_BYTES_RE = re.compile(rb'(?<!\d)\d{1,4}/\d{4}(?!\d)')


def _normalize_fi_parse_text(text: str) -> str:
    """Normalize Finnish legislative text for structural parsing.

    Applies lossless typography normalizations before any regex that extracts
    section numbers, statute identifiers, or date clauses:

    - All Unicode horizontal-space characters (category ``Zs``) → ordinary
      space (U+0020).  This covers NBSP, thin space, narrow NBSP, en/em
      spaces, and every other Zs variant without needing a hand-maintained
      list.
    - Em-dash (U+2014) → en-dash (U+2013): Finnish section ranges appear as
      both "16 a–16 g" (en) and "43 a—43 c" (em) across different Finlex eras.

    This function must NOT be applied to body text that will be stored in IR
    nodes or compared against oracle content.  See the module header comment
    for the rationale of preferring targeted folds over ``unicodedata.NFKC``.
    """
    if len(text) <= _NORMALIZE_FI_PARSE_TEXT_CACHE_MAX_CHARS:
        return _normalize_fi_parse_text_cached(text)
    return text.translate(_TYPO_TRANSLATION_TABLE)


@lru_cache(maxsize=4096)
def _normalize_fi_parse_text_cached(text: str) -> str:
    return text.translate(_TYPO_TRANSLATION_TABLE)


def _normalized_tree_text(tree: "etree._Element", raw_text: str | None = None) -> str:
    """Return parser-normalized full tree text with a per-root content cache."""
    if raw_text is None:
        raw_text = etree.tostring(tree, method="text", encoding="unicode")
    cache_key = (id(tree), hash(raw_text))
    cached = _normalized_tree_text_cache.get(cache_key)
    if cached is not None:
        return cached
    normalized = _normalize_fi_parse_text(raw_text)
    _normalized_tree_text_cache[cache_key] = normalized
    return normalized


def _normalized_entry_into_force_text(
    tree: "etree._Element",
    fallback_full_text: str | None = None,
) -> str:
    eit_els = tree.findall('.//{*}hcontainer[@name="entryIntoForce"]')
    if not eit_els:
        if fallback_full_text is not None:
            return fallback_full_text
        return _normalized_tree_text(tree)
    return _normalize_fi_parse_text(
        " ".join(etree.tostring(el, method="text", encoding="unicode") for el in eit_els)
    )


# ---------------------------------------------------------------------------
# Johtolause verb normalisation constants
# ---------------------------------------------------------------------------

_VERB_NORM_TABLE: list[tuple[str, str]] = [
    # (participle_pattern, present_tense)
    (r'muuttan(?:ut|eet)', 'muutetaan'),
    (r'kumonn(?:ut|eet)', 'kumotaan'),
    (r'lisänn?(?:yt|eet)', 'lisätään'),
    (r'siirtän(?:yt|eet)', 'siirretään'),
]
_VERB_NORM_PATTERNS: list[tuple[re.Pattern[str], str]] = []
for _part, _pres in _VERB_NORM_TABLE:
    # 5 positions: "on/ovat X", start-of-line, ", X", "sekä X", "ja X"
    _VERB_NORM_PATTERNS.append((
        compile_classifier_regex(
            rf'\b(?:on|ovat)\s+{_part}\b',
            re.I,
            classifier_id="fi.metadata.verb_norm.on_ovat",
            enable_prefilter=False,
        ),
        _pres,
    ))
    _VERB_NORM_PATTERNS.append((
        compile_classifier_regex(
            rf'^\s*{_part}\b',
            re.I,
            classifier_id="fi.metadata.verb_norm.line_start",
            enable_prefilter=False,
        ),
        _pres,
    ))
    _VERB_NORM_PATTERNS.append((
        compile_classifier_regex(
            rf',\s*{_part}\b',
            re.I,
            classifier_id="fi.metadata.verb_norm.comma",
            enable_prefilter=False,
        ),
        f', {_pres}',
    ))
    _VERB_NORM_PATTERNS.append((
        compile_classifier_regex(
            rf'\bsekä\s+{_part}\b',
            re.I,
            classifier_id="fi.metadata.verb_norm.seka",
            enable_prefilter=False,
        ),
        f'sekä {_pres}',
    ))
    _VERB_NORM_PATTERNS.append((
        compile_classifier_regex(
            rf'\bja\s+{_part}\b',
            re.I,
            classifier_id="fi.metadata.verb_norm.ja",
            enable_prefilter=False,
        ),
        f'ja {_pres}',
    ))


_SPLIT_STRUCTURAL_VERB_REPAIRS: list[tuple[re.Pattern[str], str]] = [
    (
        compile_classifier_regex(
            r"\bmuute\s+taan\b",
            re.I,
            classifier_id="fi.metadata.split_structural_verb",
            enable_prefilter=False,
        ),
        "muutetaan",
    ),
]


# Some historical amendment XML contains a malformed section marker immediately
# after the parent statute citation, e.g. ``(772/92) 6 ) seuraavasti:`` where
# the section sign was lost and only a stray closing parenthesis remains.
_LEADING_SECTION_MARKER_AFTER_CITATION_RE = re.compile(
    r"(\(\s*\d+/\d+\s*\)\s*)(\d+\s*[a-z]?)\s*\)(?=\s+seuraavasti\b)",
    re.IGNORECASE,
)


def _repair_leading_section_marker_after_citation(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        label = re.sub(r"\s+", "", match.group(2))
        return f"{match.group(1)}{label} §"

    return _LEADING_SECTION_MARKER_AFTER_CITATION_RE.sub(_repl, text)


# ---------------------------------------------------------------------------
# Johtolause extraction
# ---------------------------------------------------------------------------

# Strips cross-law descriptive context from johtolause text.
#
# Pattern: "muutetaan [description with §:n / §:ssä refs to another law's
# sections] ([CITATION]) N ja M § seuraavasti:"
#
# The section references before the explicit citation are descriptive (they
# describe the subject-matter context of the cited statute, e.g. "valmiuslain
# 106 §:n 1 momentissa... säädettyjen toimivaltuuksien käyttöönotosta annetun
# valtioneuvoston asetuksen"), NOT the amendment targets. The amendment targets
# (bare nominative "N § seuraavasti:") appear AFTER the citation.
#
# Fix: keep the verb + citation + targets, drop the pre-citation description.
# The citation is preserved so citation_routing still works.
# Anti-backtracking: the lazy ``.{0,400}?`` before a literal ``(`` re-expands
# at every intermediate position on inputs that contain ``(`` runs but no
# trailing citation, re-trying the suffix from each.  The tempered-possessive
# fill ``(?:(?!CITE).){0,400}+`` consumes the same ≤400-char window but cannot
# backtrack: it greedily advances until the first position where the citation
# (the original literal suffix) matches, which is exactly the position the lazy
# form converged on.  Match semantics are identical (verified by 400k-input
# fuzz + a full Finlex corpus replay); the 400-char cap is load-bearing
# (real johtolause citations sit up to exactly 400 chars after the §-ref).
_CROSS_LAW_DESC_PAT = compile_classifier_regex(
    r'(?:§:[nä]|§:ss[aä])(?:(?!\(\s*\d{3,4}/\d{4}\s*\)).){0,400}+\(\s*(\d{3,4}/\d{4})\s*\)',
    re.DOTALL,
    classifier_id="fi.metadata.cross_law_desc_pat",
    required_literals=("/",),
)
FI_CROSS_LAW_DESCRIPTION_STRIP_RULE_ID = (
    "fi.metadata.cross_law_description_strip.v1"
)
_AS_AMENDED_QUALIFIER_PAT = compile_classifier_regex(r"\bsellais(?:ena|ina)(?:\s+kuin|,\s+kuin)\b", re.IGNORECASE, classifier_id="fi.metadata.as_amended_qualifier_pat")
_NOMINATIVE_TARGET_PAT = re.compile(r'\d+\s*(?:ja\s+\d+\s*)?§(?!\s*:)')
# Anti-backtracking: the old unbounded lazy gap ``(.+?)`` before the distant
# ``tule…kuitenkin voimaan`` anchor expands to end-of-text from every subject
# word (``Lain``/``Sen``/…) on non-matching input — O(N²)+ on long text with
# many subject words and no anchor (measured ~23 s on a 112 KB adversarial
# input).  Two defences, mirroring the codebase convention (cf.
# divergence_heuristics._REPEAL_PRIOR_WORDING_BANNER_RE): (1) the gap is bounded
# to 2000 characters and account for each located sentence independently.
# The separate narrower readers retain their literal guard before scanning.
_SCOPED_COMMENCEMENT_RE = re.compile(
    r"(?:(?:Tämän\s+)?(?:Lain|Asetuksen|Päätöksen)|Sen)\s+(.{1,2000}?)\s+"
    r"tule(?:vat|e)\s+(?:kuitenkin\s+voimaan|voimaan(?:\s+kuitenkin)?)(?:\s+(?:jo|vasta))?\s+"
    r"(\d{1,2})\s+päivänä\s+([a-zäöå]+)\s+(\d{4})",
    re.IGNORECASE,
)
_COMMENCEMENT_SENTENCE_BOUNDARY_RE = compile_classifier_regex(
    r"(?<=[.!?])\s+", classifier_id="fi.metadata.commencement_sentence_boundary",
)
_SCOPED_COMMENCEMENT_PREDICATE_RE = compile_classifier_regex(
    r"\btule(?:vat|e) (?:(?:kuitenkin|kuinkin|myöhemmin) )?voimaan\b"
    r"|\btule(?:vat|e) [^.!?;]{1,100} (?:osalta|poiketen|lukuun ottamatta|lukuunottamatta) voimaan\b",
    re.IGNORECASE, classifier_id="fi.metadata.scoped_commencement_predicate",
)
_LABELED_COMMENCEMENT_UNIT_RE = compile_classifier_regex(
    r"\b(?:[0-9]{1,4}|[IVXLCDM]{1,8})(?: [a-zäöå])? "
    r"(?:luku|luvut|luvun|lukujen|momentti|momentit|momentin|momenttien|"
    r"pykälä|pykälät|pykälän|pykälää|pykälien|"
    r"kohta|kohdat|kohdan|kohtaa|kohtien|alakohta|alakohdat|alakohdan|alakohtien|"
    r"osa|osat|osan|osien|liite|liitteet|liitteen|liitteiden)\b"
    r"|\bliit(?:e|teet) (?:[0-9]{1,4}|[IVXLCDM]{1,8})\b",
    re.IGNORECASE, classifier_id="fi.metadata.labeled_commencement_unit",
)
_SCOPED_COMMENCEMENT_INSTRUMENT_RE = compile_classifier_regex(
    r"\bvoimaantulosta säädetään\b|\bsäädetään erikseen [^.!?;]{1,500} voimaantulosta\b",
    re.IGNORECASE, classifier_id="fi.metadata.scoped_commencement_instrument",
)
_ELIDED_COMMENCEMENT_RELATION_RE = compile_classifier_regex(
    r" (?:(?:jo|vasta) |[0-9]{1,2} päivänä\b)",
    re.IGNORECASE, classifier_id="fi.metadata.elided_commencement_relation",
)
_COMMENCEMENT_CITED_EFFECT_RE = compile_classifier_regex(
    r"\b(?:sovelletaan|on noudatettava|kumoutuu|lakkaa olemasta voimassa|"
    r"on voimassa|ovat voimassa|voidaan ilmoittaa rekisteröitäväksi|"
    r"tarkoitetut tulossopimukset)\b",
    re.IGNORECASE, classifier_id="fi.metadata.commencement_cited_effect",
)
_SCOPED_APPLICATION_COMMENCEMENT_RE = re.compile(
    r"(?:Tämän\s+lain|Lain|Asetuksen|Päätöksen|Sen)\s+(.{1,2000}?)\s+"
    r"sovelletaan\s+kuitenkin\s+"
    r"(\d{1,2})\s+päivänä\s+([a-zäöå]+)\s+(\d{4})",
    re.IGNORECASE,
)
_COMMENCEMENT_SUBSECTION_REF_RE = re.compile(
    r"(?:(?P<chapter>\d+\s*[a-z]?)\s+luvun\s+)?"
    r"(?P<section>\d+\s*[a-z]?)\s*§\s*:\s*n\s+"
    r"(?P<subsections>\d+(?:\s*(?:\u2013|-)\s*\d+)?"
    r"(?:\s*(?:,|ja|sekä)\s*\d+(?:\s*(?:\u2013|-)\s*\d+)?)*)"
    r"\s+moment",
    re.IGNORECASE,
)
_COMMENCEMENT_SUBSECTION_LIST_SPLIT_RE = compile_classifier_regex(
    r"\s*(?:,|ja|sekä)\s*",
    classifier_id="fi.metadata.commencement_subsection_list_split",
    enable_prefilter=False,
)
_COMMENCEMENT_SUBSECTION_RANGE_RE = compile_classifier_regex(
    r"(\d+)\s*(?:\u2013|-)\s*(\d+)",
    classifier_id="fi.metadata.commencement_subsection_range",
    enable_prefilter=True,
)
_COMMENCEMENT_SUBSECTION_LABEL_RE = compile_classifier_regex(
    r"\d+",
    classifier_id="fi.metadata.commencement_subsection_label",
    enable_prefilter=True,
)
_CHAPTER_EXPIRY_RE = compile_classifier_regex(
    r"(?:Lain|Asetuksen)\s+(\d+)\s+luku\s+(?:on|ovat)\s+voimassa\s+"
    r"(\d{1,2})\s+päivään\s+([a-zäöå]+)\s+(\d{4})",
    re.IGNORECASE | re.DOTALL,
    classifier_id="fi.metadata.chapter_expiry",
    enable_prefilter=True,
)
_EFFECTIVE_DATE_RE = re.compile(
    r"Tämä\s+(?:laki|asetus|päätös)\s+tulee\s+voimaan\s*"
    # Older Finlex entry-into-force clauses may state the ordinary date as
    # "unless otherwise provided below" before the date.  The phrase is a
    # scope qualifier, not a second commencement date; keep it inside the
    # owning sentence recognizer so the first law-wide date remains visible.
    r"(?:,\s*jollei\s+jäljempänä\s+toisin\s+säädetä\s*,\s*)?"
    # The date lexer below owns the calendar forms; this locator only binds
    # the date to the law-wide commencement sentence.
    r"(?:\d{1,2}\s+päivänä\s+[a-zäöå]+\s+\d{4}"
    r"|\d{1,2}\.\s?\d{1,2}\.\s?\d{4})",
    re.IGNORECASE,
)
_APPLICATION_DATE_RE = compile_classifier_regex(
    r"Tätä\s+(?:lakia|asetusta|päätöstä)\s+sovelletaan\s+"
    r"(\d{1,2})\s+päivästä\s+([a-zäöå]+)\s+(\d{4})\s+lukien",
    re.IGNORECASE,
    classifier_id="fi.metadata.application_date",
    enable_prefilter=True,
)
_DECREE_SET_COMMENCEMENT_RE = re.compile(
    r"Tämä\s+(?:laki|asetus|päätös)\s+tulee\s+voimaan\s+"
    r"(?:valtioneuvoston\s+)?asetuksella\s+säädettävänä\s+ajankohtana",
    re.IGNORECASE,
)
_SIGNATURE_DATE_RE = compile_classifier_regex(
    r"Helsingissä\s+(\d{1,2})\s+päivänä\s+([a-zäöå]+)\s+(\d{4})",
    re.IGNORECASE,
    classifier_id="fi.metadata.signature_date",
    enable_prefilter=True,
)
_DOC_NUMBER_YEAR_RE = compile_classifier_regex(
    r"/(\d{4})\b",
    classifier_id="fi.metadata.doc_number_year",
    enable_prefilter=True,
)
_WHITESPACE_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="fi.metadata.whitespace",
    enable_prefilter=False,
)
_COMMENCEMENT_REPEAL_REF_RE = re.compile(
    r"(?P<section>\d+\s*[a-z]?)\s*§\s*:\s*n\s+kumoaminen\b",
    re.IGNORECASE,
)


def _scoped_commencement_guard(text: str) -> bool:
    """Cheap literal pre-guard for ``_SCOPED_COMMENCEMENT_RE``.

    ``kuitenkin`` and either ``voimaan`` or ``sovelletaan`` are mandatory
    literals of the anchor, so
    text lacking either can never match.  Running this O(n) substring check
    first keeps the regex off non-matching input entirely — the key defence
    against the bounded-but-still-superlinear matching path on long text.
    """
    lo = text.lower()
    return "kuitenkin" in lo and ("voimaan" in lo or "sovelletaan" in lo)


def _strip_cross_law_description_with_map(
    text: str,
) -> tuple[str, tuple[int, ...] | None]:
    """Strip a leading cross-law description and retain its source char map.

    The returned map is positional: ``map[index]`` names the source character
    that produced output character ``index``.  It is present only when the
    named acquisition strip actually fired; identity input returns ``None`` so
    callers do not mistake a no-op for a normalization.
    """

    m = _CROSS_LAW_DESC_PAT.search(text)
    if not m:
        return text, None
    if _AS_AMENDED_QUALIFIER_PAT.search(m.group(0)):
        return text, None
    after_start = m.end()
    after = text[after_start:]
    if not _NOMINATIVE_TARGET_PAT.search(after):
        return text, None
    # lawvm-regex: owning_parser leading-verb capture for the johtolause cross-law strip; structural lexer over already-classified text, mints no op
    verb_m = re.match(r'^\s*(\w+)\s+', text)
    out: list[str] = []
    char_map: list[int] = []
    if verb_m:
        for offset, character in enumerate(verb_m.group(1)):
            out.append(character)
            char_map.append(verb_m.start(1) + offset)
        out.append(" ")
        char_map.append(verb_m.end(1))
    cite_id = m.group(1)
    open_paren = m.start(0) + m.group(0).rfind("(")
    close_paren = m.end(0) - 1
    out.append("(")
    char_map.append(open_paren)
    for offset, character in enumerate(cite_id):
        out.append(character)
        char_map.append(m.start(1) + offset)
    out.append(")")
    char_map.append(close_paren)
    for offset, character in enumerate(after):
        out.append(character)
        char_map.append(after_start + offset)
    return "".join(out), tuple(char_map)


def _strip_cross_law_description(text: str) -> str:
    """Remove cross-law descriptive context that precedes a citation.

    When the johtolause describes *which* statute it amends via a long phrase
    containing §:n / §:ssä references (genitive/locative — not targets), and
    then gives the actual section targets AFTER a (YYYY/NNN) citation, the
    pre-citation description confuses the structural parser.

    Example (2021/194 → 2021/186):
        "muutetaan valmiuslain 106 §:n 1 momentissa ja 107 §:ssä säädettyjen
         toimivaltuuksien käyttöönotosta annetun valtioneuvoston asetuksen
         (186/2021) 2 ja 3 § seuraavasti:"
    →
        "muutetaan (186/2021) 2 ja 3 § seuraavasti:"
    """
    stripped, _ = _strip_cross_law_description_with_map(text)
    return stripped


def _element_text(node: "etree._Element") -> str:
    return etree.tostring(node, method="text", encoding="unicode").strip()


# Enacting-clause provenance blocks that can carry operative amendment
# instructions. Both `*-originals` variants are included: Finlex occasionally
# misfiles an operative clause (e.g. `lisätään ... uusi 14 a luku`) onto the
# tail of a `-originals` provenance block, and omitting one silently DROPS that
# instruction — the whole reason 1997/145's chapter-insert (14a/17) never
# reached the parser. Keep the `insertions`/`substitutions` families symmetric.
_ENACTING_BLOCK_NAMES = (
    "substitutions",
    "substitutions-originals",
    "repeals",
    "insertions",
    "insertions-originals",
)
_ENACTING_BLOCK_PREDICATE = " or ".join(
    f"@name='{name}'" for name in _ENACTING_BLOCK_NAMES
)


class FinlandOperativeClauseSelectionStatus(StrEnum):
    """Whether acquisition selected a structural operative clause."""

    SELECTED = "selected"
    WITHHELD = "withheld"


class FinlandEnactingBlockRole(StrEnum):
    SUBSTITUTIONS = "substitutions"
    ORIGINAL_CITATION = "substitutions-originals"
    INSERTIONS = "insertions"


@dataclass(frozen=True, slots=True)
class FinlandEnactingBlockBinding:
    role: FinlandEnactingBlockRole
    xml_path: tuple[tuple[str, str], ...]
    byte_span: tuple[int, int]


@dataclass(frozen=True, slots=True)
class FinlandOperativeClauseSelection:
    """Acquisition-owned structural selection for one operative clause.

    The single substitutions profile carries its existing path chain.
    The composed profile carries every block, including its original citation,
    in byte order. This selection is source evidence.
    """

    selection_status: FinlandOperativeClauseSelectionStatus
    rule_id: str
    formula_xml_path: tuple[tuple[str, str], ...] = ()
    block_container_xml_path: tuple[tuple[str, str], ...] = ()
    block_xml_path: tuple[tuple[str, str], ...] = ()
    candidate_count: int = 0
    detail: str = ""
    composed_blocks: tuple[FinlandEnactingBlockBinding, ...] = ()
    composed_formula_byte_span: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.selection_status, FinlandOperativeClauseSelectionStatus):
            raise TypeError("selection status must be FinlandOperativeClauseSelectionStatus")
        if type(self.rule_id) is not str or not self.rule_id:
            raise ValueError("selection rule_id must be non-empty text")
        if type(self.candidate_count) is not int or self.candidate_count < 0:
            raise ValueError("selection candidate_count must be a non-negative integer")
        for field_name in (
            "formula_xml_path",
            "block_container_xml_path",
            "block_xml_path",
        ):
            path = getattr(self, field_name)
            if type(path) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
            for step in path:
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or type(step[1]) is not str
                    or not step[0]
                    or not step[1]
                ):
                    raise ValueError(f"{field_name} contains an invalid XML path step")
        if type(self.detail) is not str or len(self.detail) > 400:
            raise ValueError("selection detail must be bounded text")
        if type(self.composed_blocks) is not tuple or any(
            type(block) is not FinlandEnactingBlockBinding for block in self.composed_blocks
        ):
            raise TypeError("composed_blocks must be a tuple of enacting block bindings")
        if self.composed_blocks:
            if (
                self.selection_status is not FinlandOperativeClauseSelectionStatus.SELECTED
                or self.rule_id != FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID
                or self.candidate_count != len(FinlandEnactingBlockRole)
                or tuple(block.role for block in self.composed_blocks)
                != tuple(FinlandEnactingBlockRole)
                or not self.formula_xml_path
                or self.block_container_xml_path
                or self.block_xml_path
                or self.composed_formula_byte_span is None
                or self.detail
            ):
                raise ValueError("invalid composed enacting clause selection")
            return
        if (
            self.composed_formula_byte_span is not None
            or self.rule_id == FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID
        ):
            raise ValueError("composed enacting clause selection requires block bindings")
        if self.selection_status is FinlandOperativeClauseSelectionStatus.SELECTED:
            if self.candidate_count != 1:
                raise ValueError("a selected clause must have exactly one candidate")
            if not (
                self.formula_xml_path
                and self.block_container_xml_path
                and self.block_xml_path
            ):
                raise ValueError("a selected clause must carry all structural paths")
            if self.detail:
                raise ValueError("a selected clause cannot carry a withholding detail")
        elif any(
            (
                self.formula_xml_path,
                self.block_container_xml_path,
                self.block_xml_path,
            )
        ):
            raise ValueError("a withheld clause cannot carry selected structural paths")

    @property
    def selected(self) -> bool:
        return self.selection_status is FinlandOperativeClauseSelectionStatus.SELECTED


FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID = (
    "fi.metadata.enacting_clause_operative_block_selection.v1"
)
FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID = "fi.metadata.composed_enacting_clause.v1"

_COMPOSED_ORIGINAL_HEADING_CITATION = compile_classifier_regex(
    r"sellaisena kuin niistä on [1-9][0-9]{0,5} §:n otsikko "
    r"laissa [1-9][0-9]{0,5}/[0-9]{4}, ja",
    classifier_id="fi.composed_enacting_clause.original_heading_citation",
)


def _metadata_local_name(element: "etree._Element") -> str:
    tag = element.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].split(":", 1)[-1]


def _metadata_expanded_name(element: "etree._Element") -> str:
    """Return the namespace-expanded element name used in transient paths."""

    tag = element.tag
    if not isinstance(tag, str) or not tag:
        return ""
    if tag.startswith("{") and "}" in tag:
        return tag
    return tag.rsplit(":", 1)[-1]


def _metadata_source_xml_path(
    element: "etree._Element",
) -> tuple[tuple[str, str], ...]:
    """Return a transient sibling-coordinate path for acquisition selection."""

    parts: list[tuple[str, str]] = []
    current: etree._Element | None = element
    while current is not None:
        expanded = _metadata_expanded_name(current)
        parent = current.getparent()
        if parent is None:
            ordinal = 0
        else:
            current_index = next(
                index
                for index, sibling in enumerate(parent)
                if sibling is current
            )
            ordinal = sum(
                1
                for sibling in list(parent)[:current_index]
                if isinstance(sibling.tag, str)
                and _metadata_expanded_name(sibling) == expanded
            )
        if not expanded:
            raise ValueError("source XML path cannot contain an unnamed element")
        parts.append((expanded, str(ordinal)))
        current = parent
    return tuple(reversed(parts))


def _metadata_is_supported_formula(element: "etree._Element") -> bool:
    parent = element.getparent()
    if parent is None:
        return False
    act = parent.getparent()
    return (
        not _metadata_has_qualified_name_attribute(element)
        and _metadata_local_name(parent) == "preamble"
        and act is not None
        and _metadata_local_name(act) == "act"
    )


def _metadata_has_qualified_name_attribute(element: "etree._Element") -> bool:
    """Reject namespaced or colliding ``name`` attributes at this seam."""

    return any(
        isinstance(key, str)
        and key != "name"
        and key.rsplit("}", 1)[-1].split(":", 1)[-1] == "name"
        for key in element.attrib
    )


def is_composed_enacting_clause(
    formula: "etree._Element",
    blocks: tuple["etree._Element", ...],
) -> bool:
    """Check the closed XML layout before assigning any roles to blocks."""
    if tuple(block.get("name") for block in blocks) != tuple(FinlandEnactingBlockRole):
        return False
    substitutions, original, insertions = blocks
    substitution_container = substitutions.getparent()
    insertion_container = insertions.getparent()
    if substitution_container is None or insertion_container is None or len(formula) != 3:
        return False
    introduction = formula[0]
    namespace = etree.QName(formula).namespace
    prefix = f"{{{namespace}}}" if namespace else ""
    return (
        tuple(formula) == (introduction, substitution_container, insertion_container)
        and introduction.tag == f"{prefix}p"
        and not introduction.attrib
        and not len(introduction)
        and " ".join((introduction.text or "").split()) == "Eduskunnan päätöksen mukaisesti"
        and tuple(substitution_container) == (substitutions, original)
        and tuple(insertion_container) == (insertions,)
        and all(
            node.tag == f"{prefix}blockContainer"
            and not node.attrib
            and not (node.text or "").strip()
            for node in (substitution_container, insertion_container)
        )
        and not (formula.text or "").strip()
        and all(not (node.tail or "").strip() for node in (*formula, *blocks))
        and all(
            block.tag == f"{prefix}block" and set(block.attrib) == {"name"}
            for block in blocks
        )
        and tuple(child.tag for child in substitutions) == (
            f"{prefix}i", f"{prefix}affectedDocument",
        )
        and tuple(child.tag for child in insertions) == (f"{prefix}i",)
        and all(
            not len(block[0]) and not block[0].attrib and not (block.text or "").strip()
            and (block[0].text or "").strip() == verb
            for block, verb in ((substitutions, "muutetaan"), (insertions, "lisätään"))
        )
        and not len(substitutions[1])
        and set(substitutions[1].attrib) == {"href"}
        and not len(original)
        and _COMPOSED_ORIGINAL_HEADING_CITATION.fullmatch(
            " ".join((original.text or "").split())
        ) is not None
    )


def get_johtolause_source_selection_from_tree(
    tree: "etree._Element",
) -> FinlandOperativeClauseSelection:
    """Return structural selection for the single-block coordinate profile."""
    return _johtolause_source_selection(tree, source_bytes=None)


def _johtolause_source_selection(
    tree: "etree._Element",
    *,
    source_bytes: bytes | None,
) -> FinlandOperativeClauseSelection:
    """Expose the existing operative-clause choice as typed source evidence.

    ``get_johtolause_from_tree`` remains the compatibility text extractor.  This
    companion records the structural branch. The composed profile requires
    source bytes to bind all three blocks to physical coordinates.
    """

    if not isinstance(tree, etree._Element):
        raise TypeError("tree must be an lxml element")
    formula_candidates = cast(
        list[etree._Element],
        tree.xpath("//*[local-name()='formula' and @name='enactingClause']"),
    )
    formulas = [element for element in formula_candidates if _metadata_is_supported_formula(element)]
    if len(formulas) != 1:
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
            rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
            candidate_count=len(formulas),
            detail=(
                "operative enactingClause structural selection is absent"
                if not formulas
                else "operative enactingClause structural selection is ambiguous"
            ),
        )

    formula = formulas[0]
    blocks: list[etree._Element] = []
    for element in formula.iterdescendants():
        if (
            _metadata_local_name(element) == "block"
            and element.get("name") in _ENACTING_BLOCK_NAMES
            and not _metadata_has_qualified_name_attribute(element)
        ):
            blocks.append(element)
    if (
        source_bytes is not None
        and is_composed_enacting_clause(formula, tuple(blocks))
        and len(formula_candidates) == 1
    ):
        from lawvm.finland.source_revision_physical_occurrence import (
            extract_xml_physical_spans,
        )

        formula_path = _metadata_source_xml_path(formula)
        block_paths = tuple(_metadata_source_xml_path(block) for block in blocks)
        spans = {
            span.xml_path: (span.byte_offset, span.byte_offset + span.byte_len)
            for span in extract_xml_physical_spans(
                source_bytes, xml_paths=frozenset((formula_path, *block_paths))
            )
        }
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.SELECTED,
            rule_id=FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID,
            formula_xml_path=formula_path,
            candidate_count=len(blocks),
            composed_blocks=tuple(
                FinlandEnactingBlockBinding(role=role, xml_path=path, byte_span=spans[path])
                for role, path in zip(FinlandEnactingBlockRole, block_paths, strict=True)
            ),
            composed_formula_byte_span=spans[formula_path],
        )
    if len(blocks) != 1:
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
            rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
            candidate_count=len(blocks),
            detail=(
                "operative substitutions block is absent"
                if not blocks
                else "operative substitutions block selection is ambiguous"
            ),
        )

    block = blocks[0]
    block_container = block.getparent()
    if (
        block_container is None
        or _metadata_local_name(block_container) != "blockContainer"
        or block_container.getparent() is not formula
    ):
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
            rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
            detail="operative amendment block is outside the supported formula branch",
        )
    if block.get("name") != "substitutions":
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
            rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
            candidate_count=1,
            detail="operative amendment block is outside the substitutions coordinate profile",
        )

    block_text = _formula_block_text(formula)
    outside_blocks = _formula_outside_blocks_text(formula)
    if not block_text or finlex_formula_has_operative_cue(outside_blocks):
        return FinlandOperativeClauseSelection(
            selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
            rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
            candidate_count=1,
            detail=(
                "the compatibility extractor selected formula-level text rather "
                "than one substitutions block"
            ),
        )

    return FinlandOperativeClauseSelection(
        selection_status=FinlandOperativeClauseSelectionStatus.SELECTED,
        rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        formula_xml_path=_metadata_source_xml_path(formula),
        block_container_xml_path=_metadata_source_xml_path(block_container),
        block_xml_path=_metadata_source_xml_path(block),
        candidate_count=1,
    )


def get_johtolause_source_selection(
    xml_bytes: bytes,
) -> FinlandOperativeClauseSelection:
    """Return acquisition-owned structural selection for amendment XML bytes."""

    if type(xml_bytes) is not bytes:
        raise TypeError("xml_bytes must be exactly bytes")
    return _johtolause_source_selection(
        parse_corpus_xml(xml_bytes), source_bytes=xml_bytes
    )


def _formula_block_text(formula_el: "etree._Element") -> str:
    blocks = cast(
        list[etree._Element],
        formula_el.xpath(
            f".//*[local-name()='block' and ({_ENACTING_BLOCK_PREDICATE})]"
        ),
    )
    return " ".join(_element_text(block) for block in blocks if _element_text(block))


def _formula_outside_blocks_text(formula_el: "etree._Element") -> str:
    formula_copy = copy.deepcopy(formula_el)
    for node in cast(
        list[etree._Element],
        formula_copy.xpath(".//*[local-name()='blockContainer' or local-name()='block']"),
    ):
        parent = node.getparent()
        if parent is not None:
            parent.remove(node)
    return _element_text(formula_copy)


def _operative_body_repeal_candidate(tree: "etree._Element") -> str:
    body = tree.find(".//{*}body")
    if body is None:
        return ""

    if body.xpath(
        ".//*[local-name()='section' or local-name()='chapter' or "
        "local-name()='part' or local-name()='article' or local-name()='subsection' or "
        "local-name()='paragraph' or local-name()='point' or local-name()='item']"
    ):
        return ""

    body_copy = copy.deepcopy(body)
    for node in cast(
        list[etree._Element],
        body_copy.xpath(
            ".//*[local-name()='hcontainer' and ("
            "@name='conclusions' or @name='signatures' or @name='attachments' or "
            "@name='entryIntoForce' or @name='entryIntoForceStart' or "
            "@name='preliminaryWork')]"
        ),
    ):
        parent = node.getparent()
        if parent is not None:
            parent.remove(node)

    raw = _element_text(body_copy)
    # lawvm-regex: prefilter cheap literal presence guard before the body-repeal candidate path; no op minted here
    if not finlex_repeal_has_operative_cue(raw):
        return ""
    return _strip_cross_law_description(raw)


def get_operative_body_repeal_candidate(xml_bytes: bytes) -> str:
    """Extract a body-prose repeal clause when no structured operative body exists."""
    tree = parse_corpus_xml(xml_bytes)
    return get_operative_body_repeal_candidate_from_tree(tree)


def get_operative_body_repeal_candidate_from_tree(tree: "etree._Element") -> str:
    """Extract a body-prose repeal clause from an already parsed amendment tree."""
    return _operative_body_repeal_candidate(tree)


class _LruCacheInfo(NamedTuple):
    hits: int
    misses: int
    maxsize: int | None
    currsize: int


class _JohtolauseCache:
    """Bounded johtolause memo keyed by a digest, not the XML bytes object."""

    maxsize = 512

    def __init__(self) -> None:
        self._values: OrderedDict[bytes, str] = OrderedDict()
        self._hits = 0
        self._misses = 0

    def __call__(self, xml_bytes: bytes) -> str:
        """Extract the enacting clause (johtolause) from amendment XML bytes."""

        digest = hashlib.blake2b(xml_bytes, digest_size=16).digest()
        cached = self._values.get(digest)
        if cached is not None:
            self._hits += 1
            self._values.move_to_end(digest)
            return cached
        self._misses += 1
        result = get_johtolause_from_tree(parse_corpus_xml(xml_bytes))
        self._values[digest] = result
        if len(self._values) > self.maxsize:
            self._values.popitem(last=False)
        return result

    def cache_clear(self) -> None:
        self._values.clear()
        self._hits = 0
        self._misses = 0

    def cache_info(self) -> _LruCacheInfo:
        return _LruCacheInfo(self._hits, self._misses, self.maxsize, len(self._values))


get_johtolause = _JohtolauseCache()


def get_johtolause_from_tree(tree: "etree._Element") -> str:
    """Extract the enacting clause (johtolause) from an already parsed tree."""
    # Strip editorial corrigendum footnotes before extracting clause text. A
    # <span class="corrigendum"> wraps the CORRECTED (operative) wording and
    # carries an <authorialNote> holding only the SUPERSEDED original text
    # ("Merkitty kohta oikaistu (v. N), alkuperäinen sanamuoto kuului: ...").
    # Flattening that note into the johtolause leaks superseded section labels
    # (false drops) and splices noise between live tokens (e.g. "tilalle <note>
    # uusi 6 momentti"), breaking the parse. The corrigendum history itself is
    # captured separately by corrigendum.extract_inline_corrections (Population
    # A); all corpus authorialNotes live inside corrigendum spans, so dropping
    # them all is safe and equivalent. When the caller owns the parsed tree,
    # restore notes afterward so source-model consumers keep the full witness.
    removed_notes: list[tuple[etree._Element, etree._Element, int]] = []
    for _note in cast(list[etree._Element], tree.xpath(".//*[local-name()='authorialNote']")):
        _parent = _note.getparent()
        if _parent is not None:
            removed_notes.append((_note, _parent, _parent.index(_note)))
            _parent.remove(_note)
    try:
        formula = cast(list[etree._Element], tree.xpath("//*[local-name()='formula' and @name='enactingClause']"))
        if formula:
            formula_text = _element_text(formula[0])
            block_text = _formula_block_text(formula[0])
            raw = formula_text
            if block_text:
                outside_blocks = _formula_outside_blocks_text(formula[0])
                if not finlex_formula_has_operative_cue(outside_blocks):
                    raw = block_text
            return _strip_cross_law_description(raw)
        blocks = cast(list[etree._Element], tree.xpath(
            f"//*[local-name()='block' and ({_ENACTING_BLOCK_PREDICATE})]"
        ))
        raw = " ".join(_element_text(block) for block in blocks if _element_text(block))
        return _strip_cross_law_description(raw)
    finally:
        for note, parent, index in reversed(removed_notes):
            parent.insert(index, note)


def _normalize_johtolause_verbs(text: str) -> str:
    """Normalise structural johtolause text for downstream parsers.

    This keeps scope intentionally limited to parser-facing text normalization:
    verb-form normalization plus narrow source-pathology repairs that recover
    malformed identifiers without rewriting legal body text.
    """
    out = _normalize_fi_parse_text(text)
    out = _repair_leading_section_marker_after_citation(out)
    for pat, repl in _SPLIT_STRUCTURAL_VERB_REPAIRS:
        out = pat.sub(repl, out)
    for pat, repl in _VERB_NORM_PATTERNS:
        out = pat.sub(repl, out)
    return out


# ---------------------------------------------------------------------------
# Amendment and statute date extraction
# ---------------------------------------------------------------------------

# Section/chapter-scoped expiry ("Lain X § ovat/on voimassa N päivään MONTH
# YYYY"). Used only to DETECT a scoped form for diagnostics; v1 does not lift
# scoped expiry into a statute-level bound.
SECTION_SCOPED_EXPIRY_RE = re.compile(
    r'(?:Lain|Asetuksen|Päätöksen)\s+[\d\w\s,–:§]+?'
    r'\s*§\s+(?:ovat|on)\s+voimassa\s+'
    r'(?P<datetail>\d{1,2}\s+päivään\s+[a-zäöå]+\s+\d{4})',
    flags=re.IGNORECASE,
)

# Chapter-scoped expiry ("Lain N luku on voimassa ..."). Detection only.
CHAPTER_SCOPED_EXPIRY_RE = re.compile(
    r'(?:Lain|Asetuksen|Päätöksen)\s+[\d\w\s,–]+?\bluku\s+(?:ovat|on)\s+voimassa',
    flags=re.IGNORECASE,
)


# Sentence remainder after "Tämä laki/asetus/päätös ... on voimassa". The
# terminal date expression is parsed from this remainder so intervening words
# survive ("voimassa julkaisemispäivästä vuoden 1918 loppuun", "voimassa
# tammikuun 1 päivästä joulukuun 31 päivään 1917", "voimassa toistaiseksi,
# ei kuitenkaan kauvemmin kuin 1 päivään toukokuuta 1918"). This is matched
# against ONE sentence at a time (see parse_whole_law_validity), never across
# a sentence boundary: "Tämä laki tulee voimaan X. Lain 3 §:n 1 momentti on
# voimassa ..." must not bind the whole-law subject to the section-scoped
# validity clause of the NEXT sentence.
WHOLE_LAW_VALIDITY_REMAINDER_RE = re.compile(
    r'Tämä\s+(?:\w+\s+){0,2}(?:laki|asetus|päätös)'
    r'.{0,120}?\bon\s+voimassa\s+(.{0,160})',
    flags=re.IGNORECASE,
)

# NOTE deliberately NOT matched: the two-sentence bare-subject form "Tämä
# asetus tulee voimaan X. Asetus/Laki on voimassa Y." In an amendment's
# voimaantulosäännös the bare act-word subject of a follow-on sentence
# refers to the TARGET statute, not to the amendment itself (1992/272
# regression: "Laki on voimassa vuoden 1993 loppuun" stated the amended
# 1990/1105's validity; treating the PERMANENT amendment as temporary
# reverted its ops after 1993). 1992/884 → 1990/912 is the same class.
# Whole-law subjecthood requires the explicit "Tämä ..." in the same
# sentence as "on voimassa".

# The conservative default above is correct for amendment texts. An original
# whole-work source is a different context: its own voimaantulosäännös cannot
# refer to a prior target act, so the bare act-word follow-on is same-act.
# Callers that have established that context opt in explicitly.
BARE_ACT_VALIDITY_REMAINDER_RE = compile_classifier_regex(
    r'(?:Laki|Asetus|Päätös)\s+on\s+voimassa\s+([^\s].{0,159}|)',
    flags=re.IGNORECASE,
    classifier_id="fi.fixed_term.bare_act_validity_remainder",
    required_literals=("voimassa",),
)
_ORIGINAL_ACT_COMMENCEMENT_CONTEXT_RE = compile_classifier_regex(
    r'(?:tulee|tuli|astuu|astui)\s+voimaan',
    flags=re.IGNORECASE,
    classifier_id="fi.fixed_term.original_act_commencement_context",
    required_literals=("voimaan",),
)
RULE_FI_FIXED_TERM_BARE_SUBJECT_SAME_ACT = (
    "fi_fixed_term_bare_act_subject_same_act"
)

# Sentence boundary. A bare [^.] window would truncate dotted numeric dates
# ("1.1.1993"), so cut at period + space + capital/digit instead.
_VALIDITY_REMAINDER_SENTENCE_BOUNDARY_RE = compile_classifier_regex(
    r'(?<=[.!?])\s+(?=[A-ZÄÖÅ0-9§])',
    classifier_id="fi.metadata.validity_remainder_sentence_boundary",
    enable_prefilter=True,
)

# Partitive month token, typo-tolerant: "joulukuuta" plus the recurring
# Finlex source typos "joulukuutta" (doubled t) and the hyphenation artifact
# "joulukuu-ta". Resolved through fi_partitive_month_number, which folds the typo
# forms before the FI_MONTH_MAP lookup — an unknown month still yields no
# candidate. "loppuun" likewise tolerates the observed "lopuun" typo via
# lop?puun in the *_END patterns.
_MONTH_PARTITIVE_PAT = r'[a-zäöå]+kuu(?:t?ta|-ta)'

# Terminal date forms inside the remainder. (\s* before "päivään" tolerates
# the observed missing-space typo "31päivään".)
_VALIDITY_DAY_FIRST_RE = compile_classifier_regex(
    r'(\d{1,2})\.?\s*päivään\s+(' + _MONTH_PARTITIVE_PAT + r')\s+(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_day_first",
    enable_prefilter=True,
)
# Essive day form as a validity end ("on voimassa 31 päivänä joulukuuta 2006
# (saakka)"). In the remainder after "on voimassa" the essive date is the
# terminal bound; commencement essives live before "on voimassa". The
# (?!\s+annet) lookahead excludes act-citation dates ("3 päivänä toukokuuta
# 1927 annettu laki"), which are references, not bounds.
_VALIDITY_DAY_ESSIVE_RE = compile_classifier_regex(
    r'(\d{1,2})\.?\s*päivänä\s+(' + _MONTH_PARTITIVE_PAT + r')\s+(\d{4})'
    r'(?!\s+annet)',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_day_essive",
    enable_prefilter=True,
)
# Dotted numeric, possibly a range; the last date is the terminal bound
# ("voimassa 1.1.1994-31.12.1994", "voimassa 31.12.1996 saakka").
_VALIDITY_DOTTED_NUMERIC_RE = compile_classifier_regex(
    r'\b(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_dotted_numeric",
    enable_prefilter=True,
)
# Day + partitive month + year + saakka ("15 toukokuuta 1992 saakka").
_VALIDITY_SAAKKA_RE = compile_classifier_regex(
    r'(\d{1,2})\.?\s+(' + _MONTH_PARTITIVE_PAT + r')\s+(\d{4})\s+(?:saakka|asti)',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_saakka",
    enable_prefilter=True,
)
_RELATIVE_ONE_YEAR_VALIDITY_RE = compile_classifier_regex(
    r"(?:yhden )?vuoden(?: ajan)? voimaantulosta",
    classifier_id="fi_fixed_term_relative_one_year_from_commencement",
    required_literals=("vuoden", "voimaantulosta"),
)
# Bare day + partitive month + year, no case word ("31 maaliskuuta 2022",
# "31. joulukuuta 1998"). Checked LAST so the more specific families win
# position ties (max() keeps the first maximal candidate). The (?!\s+annet)
# lookahead excludes act-citation dates ("15 toukokuuta 1992 annetun lain").
_VALIDITY_BARE_DAY_MONTH_RE = compile_classifier_regex(
    r'(\d{1,2})\.?\s+(' + _MONTH_PARTITIVE_PAT + r')\s+(\d{4})(?!\s+annet)',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_bare_day_month",
    enable_prefilter=True,
)
# Month-genitive + year + loppuun ("joulukuun 1995 loppuun").
_VALIDITY_MONTH_YEAR_END_RE = compile_classifier_regex(
    r'([a-zäöå]+kuun)\s+(\d{4})\s+lop?puun',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_month_year_end",
    enable_prefilter=True,
)
# Old-style month-first genitive: "joulukuun 31 päivään 1917".
_VALIDITY_MONTH_FIRST_RE = compile_classifier_regex(
    r'([a-zäöå]+kuun)\s+(\d{1,2})\s+päivään\s+(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_month_first",
    enable_prefilter=True,
)
# Genitive month + day + päivän + year + loppuun ("maaliskuun 28 päivän 1992
# loppuun (saakka)") — end of the named DAY.
_VALIDITY_MONTH_DAY_GEN_END_RE = compile_classifier_regex(
    r'([a-zäöå]+kuun)\s+(\d{1,2})\s+päivän\s+(\d{4})\s+lop?puun',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_month_day_gen_end",
    enable_prefilter=True,
)
# Day + päivän loppuun + partitive month + year ("31 päivän loppuun
# joulukuuta 2003 asti") — end of the named DAY, month after.
_VALIDITY_DAY_END_MONTH_RE = compile_classifier_regex(
    r'(\d{1,2})\.?\s*päivän\s+lop?puun\s+(' + _MONTH_PARTITIVE_PAT + r')\s+(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_day_end_month",
    enable_prefilter=True,
)
_VALIDITY_YEAR_END_RE = compile_classifier_regex(
    r'vuoden\s+(\d{4})\s+lop?puun',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_year_end",
    enable_prefilter=True,
)
# Month-end forms: "vuoden 1989 maaliskuun loppuun" / "joulukuun loppuun 1988".
_VALIDITY_YEAR_MONTH_END_RE = compile_classifier_regex(
    r'vuoden\s+(\d{4})\s+([a-zäöå]+kuun)\s+lop?puun',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_year_month_end",
    enable_prefilter=True,
)
_VALIDITY_MONTH_END_YEAR_RE = compile_classifier_regex(
    r'([a-zäöå]+kuun)\s+lop?puun\s+(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_month_end_year",
    enable_prefilter=True,
)
# Anaphoric year-end: "sanotun/mainitun vuoden loppuun" — end of the year
# already named earlier in the sentence ("tulee voimaan ... 1987 ja on
# voimassa sanotun vuoden loppuun").
_VALIDITY_SAID_YEAR_END_RE = compile_classifier_regex(
    r'(?:sanotun|mainitun)\s+vuoden\s+loppuun',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_said_year_end",
    enable_prefilter=True,
)

# Anaphora antecedents: a year is plausible ONLY when it terminates a
# commencement/validity date expression in the same sentence ("1 päivänä
# maaliskuuta 1987", "vuonna 1987", "1.3.1987"). Statute/HE/section citations
# ("(123/1986)", "1986/123") are never antecedents and are masked out before
# this scan.
_VALIDITY_ANTECEDENT_YEAR_RE = compile_classifier_regex(
    r'\d{1,2}\.?\s+päivänä\s+[a-zäöå]+kuuta\s+(\d{4})'
    r'|vuonna\s+(\d{4})'
    r'|\b\d{1,2}\.\s?\d{1,2}\.\s?(\d{4})',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_antecedent_year",
    enable_prefilter=True,
)
_STATUTE_CITATION_RE = compile_classifier_regex(
    r'\b\d{1,4}/\d{2,4}\b',
    classifier_id="fi.metadata.statute_citation",
    enable_prefilter=True,
)

# Toistaiseksi hard-cap phrases ("toistaiseksi, ei kuitenkaan kau(v)emmin
# kuin ..." / "toistaiseksi, enintään ..."). The stated date is an OUTER CAP
# on an otherwise open-ended validity, not a stated expiry day.
_VALIDITY_TOISTAISEKSI_RE = compile_classifier_regex(
    r'\btoistaiseksi\b',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_toistaiseksi",
    enable_prefilter=True,
)
_VALIDITY_CAP_KAUEMMIN_RE = compile_classifier_regex(
    r'ei\s+kuitenkaan\s+kau[uv]emmin\s+kuin',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_cap_kauemmin",
    enable_prefilter=True,
)
_VALIDITY_CAP_ENINTAAN_RE = compile_classifier_regex(
    r'\benintään\b',
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.validity_cap_enintaan",
    enable_prefilter=True,
)

# Genitive month names ("tammikuun") alongside the partitive FI_MONTH_MAP
# keys ("tammikuuta").
FI_MONTH_GENITIVE_MAP = FI_MONTH_GENITIVE_TO_NUMBER

# Per-grammar-family rule ids carried onto the extracted bound (one id per
# date-expression family below, plus the anaphoric family).
RULE_FI_FIXED_TERM_DAY_FIRST = "fi_fixed_term_day_first_paivaan"
RULE_FI_FIXED_TERM_DAY_ESSIVE = "fi_fixed_term_day_essive"
RULE_FI_FIXED_TERM_BARE_DAY_MONTH = "fi_fixed_term_bare_day_month"
RULE_FI_FIXED_TERM_MONTH_FIRST = "fi_fixed_term_month_first_genitive"
RULE_FI_FIXED_TERM_MONTH_DAY_GEN_END = "fi_fixed_term_month_day_genitive_end"
RULE_FI_FIXED_TERM_DAY_END_MONTH = "fi_fixed_term_day_end_month"
RULE_FI_FIXED_TERM_YEAR_END = "fi_fixed_term_year_end"
RULE_FI_FIXED_TERM_YEAR_MONTH_END = "fi_fixed_term_year_month_end"
RULE_FI_FIXED_TERM_MONTH_END_YEAR = "fi_fixed_term_month_end_year"
RULE_FI_FIXED_TERM_MONTH_YEAR_END = "fi_fixed_term_month_year_end"
RULE_FI_FIXED_TERM_DOTTED_NUMERIC = "fi_fixed_term_dotted_numeric"
RULE_FI_FIXED_TERM_SAAKKA = "fi_fixed_term_saakka"
RULE_FI_FIXED_TERM_ANAPHORIC_YEAR_END = "fi_fixed_term_anaphoric_same_sentence_year_end"
RULE_FI_FIXED_TERM_RELATIVE_ONE_YEAR = (
    "fi_fixed_term_relative_one_year_from_commencement"
)


@dataclass(frozen=True, slots=True)
class WholeLawValidityParse:
    """Structured parse of one whole-law validity clause.

    Either ``valid_until`` is set (the clause states a parseable bound), or
    ``ambiguous_years`` is non-empty (the anaphoric form matched but more than
    one same-sentence antecedent year is plausible — the caller must block,
    never guess). ``bound_kind`` distinguishes a stated expiry day from a
    toistaiseksi outer cap; an upper_cap bound can be terminated earlier.
    """

    valid_until: dt.date | None
    rule_id: str
    bound_kind: 'Literal["stated_expiry", "upper_cap"]'
    source_phrase_kind: str | None
    earlier_termination_possible: bool
    effective_from: dt.date | None = None
    antecedent_text: str | None = None
    antecedent_span: tuple[int, int] | None = None
    ambiguous_years: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class CommencementExpiryOverride:
    """Typed expiry override parsed from an amended commencement provision."""

    target_mid: str
    labels: frozenset[str] | None
    expiry: dt.date
    fallback_effective: dt.date | None = None
    chapter: str | None = None


class CommencementTemporalQualifier(StrEnum):
    """Typed relation carried by a scoped fixed commencement clause."""

    UNMARKED = "unmarked"
    JO = "jo"
    VASTA = "vasta"


@dataclass(frozen=True, slots=True)
class ExactAddressCommencementOverride:
    """One canonical fixed commencement for exact legal addresses."""

    target_statute: str
    addresses: tuple[LegalAddress, ...]
    effective_date: dt.date
    temporal_qualifier: "CommencementTemporalQualifier"
    source_clause: str = ""

    def __post_init__(self) -> None:
        if type(self.target_statute) is not str or not self.target_statute:
            raise ValueError(
                "exact-address commencement requires target statute"
            )
        if (
            not self.addresses
            or any(
                type(address) is not LegalAddress
                for address in self.addresses
            )
        ):
            raise ValueError(
                "exact-address commencement requires typed addresses"
            )
        if type(self.effective_date) is not dt.date:
            raise TypeError(
                "exact-address commencement requires exact date"
            )
        if (
            type(self.temporal_qualifier)
            is not CommencementTemporalQualifier
        ):
            raise TypeError(
                "exact-address commencement requires a typed temporal qualifier"
            )


@dataclass(frozen=True, slots=True)
class TemporarySectionExpiryOverride:
    """Typed section-scoped fixed-term expiry override."""

    target_mid: str
    labels: frozenset[str]
    expiry: dt.date
    # A chapter-qualified voimaantulosäännös reference (``7 luvun 5 a §``)
    # must retain its structural owner.  ``None`` means the source named
    # section labels without a chapter qualifier and the normal target scope
    # remains authoritative.
    chapter: str | None = None


def _anaphoric_antecedent_years(
    text: str, anaphor_abs_start: int
) -> list[tuple[int, str, tuple[int, int]]]:
    """Return plausible antecedent (year, text, span) triples for an anaphoric
    "sanotun/mainitun vuoden loppuun" at absolute offset ``anaphor_abs_start``.

    Same-sentence only, and only years that terminate a commencement/validity
    date expression; statute citations are masked out (span offsets preserved)
    so "(123/1986)" can never supply the year.
    """
    sentence_start = 0
    # lawvm-regex: owning_parser V-validity sentence segmenter scoping the anaphoric antecedent; structural split, no op
    for boundary in _VALIDITY_REMAINDER_SENTENCE_BOUNDARY_RE.finditer(
        text, 0, anaphor_abs_start
    ):
        sentence_start = boundary.end()
    sentence = text[sentence_start:anaphor_abs_start]
    masked = _STATUTE_CITATION_RE.sub(lambda c: " " * len(c.group(0)), sentence)
    out: list[tuple[int, str, tuple[int, int]]] = []
    # lawvm-regex: owning_parser V-validity anaphoric antecedent-year recognizer over masked sentence text
    for m in _VALIDITY_ANTECEDENT_YEAR_RE.finditer(masked):
        year = int(next(g for g in m.groups() if g))
        span = (sentence_start + m.start(), sentence_start + m.end())
        out.append((year, sentence[m.start() : m.end()], span))
    return out


def parse_whole_law_validity(
    text: str, *, bare_subject_same_act: bool = False
) -> WholeLawValidityParse | None:
    """Parse the whole-law validity bound stated in ``text``, if any.

    ``text`` must already be normalised with ``_normalize_fi_parse_text``.
    Recognises the whole-act forms: day-month-year ("31 päivään joulukuuta
    2020"), old-style month-first genitive ("joulukuun 31 päivään 1917"),
    year-end shorthand ("vuoden YYYY loppuun"), month-end forms, dotted
    numeric dates/ranges, saakka/asti forms, the anaphoric "sanotun vuoden
    loppuun" (same-sentence commencement antecedent only), and the
    toistaiseksi hard-cap form ("toistaiseksi, ei kuitenkaan kau(v)emmin kuin
    1 päivään toukokuuta 1918" → bound_kind="upper_cap"). Bare "toistaiseksi"
    states no bound and yields None. ``valid_until`` is the inclusive bound;
    callers convert to the exclusive cutoff. Section/chapter-scoped forms are
    intentionally excluded.

    ``bare_subject_same_act`` opts into the two-sentence original-act form
    "Tämä asetus tulee voimaan X. Asetus on voimassa Y." Only callers that
    have established the source is the original whole work (not an
    amendment) may set it. The default stays conservative because an
    amendment's bare follow-on subject may name the target statute.
    """
    # Per-sentence matching: the whole-law subject and its validity clause
    # must live in the SAME sentence (see WHOLE_LAW_VALIDITY_REMAINDER_RE
    # and the bare-subject NOTE above it).
    # lawvm-regex: owning_parser V-validity per-sentence split for the whole-law remainder anchor
    boundaries = list(_VALIDITY_REMAINDER_SENTENCE_BOUNDARY_RE.finditer(text))
    starts = [0] + [b.end() for b in boundaries]
    ends = [b.start() for b in boundaries] + [len(text)]
    m = None
    bare_anchor = False
    match_start = 0
    match_end = len(text)
    for index, (start, end) in enumerate(zip(starts, ends, strict=True)):
        # lawvm-regex: owning_parser V-validity whole-law validity remainder anchor (canonical owner)
        m = WHOLE_LAW_VALIDITY_REMAINDER_RE.search(text, start, end)
        if (
            m is None
            and bare_subject_same_act
            and index > 0
        ):
            sentence = text[start:end]
            previous = text[starts[index - 1] : ends[index - 1]]
            # Only a follow-on sentence after an explicit commencement may be
            # the same act. A standalone bare sentence has no antecedent.
            if (
                "tämä" not in sentence.casefold()
                and _ORIGINAL_ACT_COMMENCEMENT_CONTEXT_RE.search(previous) is not None
                and SECTION_SCOPED_EXPIRY_RE.search(sentence) is None
                and CHAPTER_SCOPED_EXPIRY_RE.search(sentence) is None
            ):
                m = BARE_ACT_VALIDITY_REMAINDER_RE.search(text, start, end)
                bare_anchor = m is not None
        if m is not None:
            match_start = start
            match_end = end
            break
    if m is None:
        return None
    sentence_text = text[match_start:match_end]
    remainder = m.group(1)
    effective_match = match_fi_date(
        sentence_text[: m.start(1) - match_start],
        forms={FiDateForm.ESSIVE},
        tolerate_finlex_typos=True,
        tolerate_dotted_day=True,
    )

    # (position-in-remainder, parse) candidates; the latest-positioned date
    # expression is the terminal bound (a start-range like "tammikuun 1
    # päivästä" precedes it in the sentence).
    candidates: list[tuple[int, WholeLawValidityParse]] = []

    def _add(pos: int, rule_id: str, year: int, month: int, day: int) -> None:
        try:
            date = dt.date(year, month, day)
        except ValueError:
            return
        candidates.append(
            (
                pos,
                WholeLawValidityParse(
                    valid_until=date,
                    rule_id=rule_id,
                    bound_kind="stated_expiry",
                    source_phrase_kind=None,
                    earlier_termination_possible=False,
                ),
            )
        )

    # lawvm-regex: owning_parser V-validity canonical FI fixed-term date grammar (per-form RULE_FI_FIXED_TERM_* recognizer battery over already-classified remainder)
    md = _VALIDITY_DAY_FIRST_RE.search(remainder)
    if md:
        month = fi_partitive_month_number(md.group(2), tolerate_finlex_typos=True)
        if month is not None:
            _add(md.start(), RULE_FI_FIXED_TERM_DAY_FIRST,
                 int(md.group(3)), month, int(md.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (day-essive arm)
    mde = _VALIDITY_DAY_ESSIVE_RE.search(remainder)
    if mde:
        month = fi_partitive_month_number(mde.group(2), tolerate_finlex_typos=True)
        if month is not None:
            _add(mde.start(), RULE_FI_FIXED_TERM_DAY_ESSIVE,
                 int(mde.group(3)), month, int(mde.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (month-first genitive arm)
    mm = _VALIDITY_MONTH_FIRST_RE.search(remainder)
    if mm:
        month = FI_MONTH_GENITIVE_MAP.get(mm.group(1).lower())
        if month is not None:
            _add(mm.start(), RULE_FI_FIXED_TERM_MONTH_FIRST,
                 int(mm.group(3)), month, int(mm.group(2)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (month-day genitive-end arm)
    mdg = _VALIDITY_MONTH_DAY_GEN_END_RE.search(remainder)
    if mdg:
        month = FI_MONTH_GENITIVE_MAP.get(mdg.group(1).lower())
        if month is not None:
            _add(mdg.start(), RULE_FI_FIXED_TERM_MONTH_DAY_GEN_END,
                 int(mdg.group(3)), month, int(mdg.group(2)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (day-end month arm)
    mdem = _VALIDITY_DAY_END_MONTH_RE.search(remainder)
    if mdem:
        month = fi_partitive_month_number(mdem.group(2), tolerate_finlex_typos=True)
        if month is not None:
            _add(mdem.start(), RULE_FI_FIXED_TERM_DAY_END_MONTH,
                 int(mdem.group(3)), month, int(mdem.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (year-end shorthand arm)
    my = _VALIDITY_YEAR_END_RE.search(remainder)
    if my:
        _add(my.start(), RULE_FI_FIXED_TERM_YEAR_END, int(my.group(1)), 12, 31)
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (year-month-end arm)
    mym = _VALIDITY_YEAR_MONTH_END_RE.search(remainder)
    if mym:
        month = FI_MONTH_GENITIVE_MAP.get(mym.group(2).lower())
        if month is not None:
            year = int(mym.group(1))
            _add(mym.start(), RULE_FI_FIXED_TERM_YEAR_MONTH_END,
                 year, month, calendar.monthrange(year, month)[1])
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (month-end year arm)
    mmy = _VALIDITY_MONTH_END_YEAR_RE.search(remainder)
    if mmy:
        month = FI_MONTH_GENITIVE_MAP.get(mmy.group(1).lower())
        if month is not None:
            year = int(mmy.group(2))
            _add(mmy.start(), RULE_FI_FIXED_TERM_MONTH_END_YEAR,
                 year, month, calendar.monthrange(year, month)[1])
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (dotted-numeric arm)
    for mdot in _VALIDITY_DOTTED_NUMERIC_RE.finditer(remainder):
        _add(mdot.start(), RULE_FI_FIXED_TERM_DOTTED_NUMERIC,
             int(mdot.group(3)), int(mdot.group(2)), int(mdot.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (saakka/asti arm)
    ms = _VALIDITY_SAAKKA_RE.search(remainder)
    if ms:
        month = fi_partitive_month_number(ms.group(2), tolerate_finlex_typos=True)
        if month is not None:
            _add(ms.start(), RULE_FI_FIXED_TERM_SAAKKA,
                 int(ms.group(3)), month, int(ms.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (month-year-end arm)
    mmye = _VALIDITY_MONTH_YEAR_END_RE.search(remainder)
    if mmye:
        month = FI_MONTH_GENITIVE_MAP.get(mmye.group(1).lower())
        if month is not None:
            year = int(mmye.group(2))
            _add(mmye.start(), RULE_FI_FIXED_TERM_MONTH_YEAR_END,
                 year, month, calendar.monthrange(year, month)[1])
    # Bare day-month-year LAST: the more specific families above win position
    # ties because max() keeps the first maximal candidate.
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (bare day-month-year arm)
    mb = _VALIDITY_BARE_DAY_MONTH_RE.search(remainder)
    if mb:
        month = fi_partitive_month_number(mb.group(2), tolerate_finlex_typos=True)
        if month is not None:
            _add(mb.start(), RULE_FI_FIXED_TERM_BARE_DAY_MONTH,
                 int(mb.group(3)), month, int(mb.group(1)))
    # lawvm-regex: owning_parser V-validity fixed-term date grammar (anaphoric "sanotun vuoden loppuun" arm)
    msaid = _VALIDITY_SAID_YEAR_END_RE.search(remainder)
    if msaid:
        antecedents = _anaphoric_antecedent_years(text, m.start(1) + msaid.start())
        years = sorted({a[0] for a in antecedents})
        if len(years) == 1:
            year, antecedent_text, antecedent_span = antecedents[-1]
            try:
                date = dt.date(year, 12, 31)
            except ValueError:
                date = None
            if date is not None:
                candidates.append(
                    (
                        msaid.start(),
                        WholeLawValidityParse(
                            valid_until=date,
                            rule_id=RULE_FI_FIXED_TERM_ANAPHORIC_YEAR_END,
                            bound_kind="stated_expiry",
                            source_phrase_kind=None,
                            earlier_termination_possible=False,
                            antecedent_text=antecedent_text,
                            antecedent_span=antecedent_span,
                        ),
                    )
                )
        elif len(years) > 1:
            candidates.append(
                (
                    msaid.start(),
                    WholeLawValidityParse(
                        valid_until=None,
                        rule_id=RULE_FI_FIXED_TERM_ANAPHORIC_YEAR_END,
                        bound_kind="stated_expiry",
                        source_phrase_kind=None,
                        earlier_termination_possible=False,
                        ambiguous_years=tuple(years),
                    ),
                )
            )
        # 0 plausible antecedents: the anaphor contributes nothing; the clause
        # falls through to the blocking-unparseable path unless another date
        # expression resolves it.
    if (
        not candidates
        and effective_match is not None
        and _RELATIVE_ONE_YEAR_VALIDITY_RE.match(remainder) is not None
    ):
        start = effective_match.value
        try:
            end_exclusive = start.replace(year=start.year + 1)
        except ValueError:
            end_exclusive = start.replace(year=start.year + 1, day=28)
        return WholeLawValidityParse(
            valid_until=end_exclusive - dt.timedelta(days=1),
            rule_id=RULE_FI_FIXED_TERM_RELATIVE_ONE_YEAR,
            bound_kind="stated_expiry",
            source_phrase_kind="voimassa_vuoden_voimaantulosta",
            earlier_termination_possible=False,
            effective_from=start,
        )
    if not candidates:
        return None
    parse = max(candidates, key=lambda item: item[0])[1]
    if bare_anchor:
        parse = WholeLawValidityParse(
            valid_until=parse.valid_until,
            rule_id=parse.rule_id,
            bound_kind=parse.bound_kind,
            source_phrase_kind=RULE_FI_FIXED_TERM_BARE_SUBJECT_SAME_ACT,
            earlier_termination_possible=parse.earlier_termination_possible,
            effective_from=parse.effective_from,
            antecedent_text=parse.antecedent_text,
            antecedent_span=parse.antecedent_span,
            ambiguous_years=parse.ambiguous_years,
        )

    # Toistaiseksi cap classification (V3): "toistaiseksi, ei kuitenkaan
    # kau(v)emmin kuin <date>" / "toistaiseksi, enintään <date>" makes the
    # parsed date an OUTER CAP on an open-ended validity, terminable earlier.
    # lawvm-regex: owning_parser V-validity upper-cap classifier (toistaiseksi) over already-classified remainder
    if parse.valid_until is not None and _VALIDITY_TOISTAISEKSI_RE.search(remainder):
        phrase_kind: str | None = None
        # lawvm-regex: owning_parser V-validity cap-phrase discriminator (kau(v)emmin kuin)
        if _VALIDITY_CAP_KAUEMMIN_RE.search(remainder):
            phrase_kind = "toistaiseksi_ei_kauemmin_kuin"
        # lawvm-regex: owning_parser V-validity cap-phrase discriminator (enintään)
        elif _VALIDITY_CAP_ENINTAAN_RE.search(remainder):
            phrase_kind = "toistaiseksi_enintaan"
        if phrase_kind is not None:
            parse = WholeLawValidityParse(
                valid_until=parse.valid_until,
                rule_id=parse.rule_id,
                bound_kind="upper_cap",
                source_phrase_kind=phrase_kind,
                earlier_termination_possible=True,
                effective_from=effective_match.value if effective_match is not None else None,
                antecedent_text=parse.antecedent_text,
                antecedent_span=parse.antecedent_span,
            )
    elif parse.valid_until is not None and effective_match is not None:
        parse = WholeLawValidityParse(
            valid_until=parse.valid_until,
            rule_id=parse.rule_id,
            bound_kind=parse.bound_kind,
            source_phrase_kind=parse.source_phrase_kind,
            earlier_termination_possible=parse.earlier_termination_possible,
            effective_from=effective_match.value,
            antecedent_text=parse.antecedent_text,
            antecedent_span=parse.antecedent_span,
            ambiguous_years=parse.ambiguous_years,
        )
    return parse


def whole_law_expiry_date_from_text(
    text: str, *, bare_subject_same_act: bool = False
) -> dt.date | None:
    """Date-only view of ``parse_whole_law_validity`` (kept for callers that
    need just the inclusive ``valid_until``)."""
    parse = parse_whole_law_validity(
        text, bare_subject_same_act=bare_subject_same_act
    )
    if parse is None:
        return None
    return parse.valid_until


def _amendment_effective_date(tree: "etree._Element") -> dt.date | None:
    """Return effective date; delegates to _amendment_effective_date_with_step."""
    date, _step = _amendment_effective_date_with_step(tree)
    return date


def _amendment_expiry_date(
    tree: "etree._Element",
    *,
    raw_text: str | None = None,
) -> dt.date | None:
    """Return explicit expiry date for a temporary amendment when present.

    Whole-act validity supports an explicit day or a year-end shorthand.
    Provision-specific validity belongs to the typed section and provision
    expiry overrides, which retain the provision alongside its date.

    Date convention: the returned date is the prose-INCLUSIVE last in-force day
    ("on voimassa 30 päivään kesäkuuta 2023" = in force THROUGH June 30). Stamp
    sites writing kernel ``expires`` fields must convert via
    ``expires_on_from_valid_until``.
    """
    if raw_text is None:
        raw_text = etree.tostring(tree, method="text", encoding="unicode")
    if "voimassa" not in raw_text.casefold():
        return None
    full_text = _normalized_tree_text(tree, raw_text)
    # IMPORTANT: ALL patterns must be restricted to the entryIntoForce element,
    # not the full document text.  Some amendments MODIFY another statute's
    # voimaantulo clause and embed text like "Tämä laki on voimassa 31 päivään
    # joulukuuta 2020." or "Tämä asetus on voimassa vuoden 2012 loppuun." as
    # body content.  Searching full_text would falsely match that replaced content
    # and tag the AMENDING act itself as temporary (e.g. 2016/87 amending 2009/738
    # section 12; 2009/1362 amending another statute's voimaantulo clause).
    #
    # We extract text from <hcontainer name="entryIntoForce"> (the amendment's
    # own commencement element).  If that element is absent we fall back to
    # full_text so old-format statutes without the AKN element still work.
    eit_text = _normalized_entry_into_force_text(tree, full_text)

    return whole_law_expiry_date_from_text(eit_text)


def _normalize_textual_statute_id(raw: str) -> str | None:
    raw = raw.strip()
    m = re.fullmatch(r'(\d{1,4})/(\d{4})', raw)
    if not m:
        return None
    left, right = m.groups()
    left_int = int(left)
    right_int = int(right)
    if 1800 <= left_int <= 2100 and not (1800 <= right_int <= 2100):
        return f"{left_int}/{right_int}"
    return f"{right_int}/{left_int}"


def _statute_id_from_doc_number(tree: "etree._Element") -> str | None:
    doc_number_el = tree.find('.//{*}docNumber')
    if doc_number_el is None:
        return None
    return _normalize_textual_statute_id(
        etree.tostring(doc_number_el, method="text", encoding="unicode").strip()
    )


def _separate_commencement_target_statute_id(
    tree: "etree._Element",
    *,
    entry_text: str | None = None,
) -> str | None:
    """Return the exact target id named by a deferred cross-source clause.

    This is only a clause-family classifier plus the owning document identity;
    it does not grant a date or replay authority.  The later typed witness
    admission remains the sole owner of cross-source commencement.
    """

    if entry_text is None:
        entry_text = _normalized_entry_into_force_text(tree)
    if _SEPARATE_COMMENCEMENT_CLAUSE_RE.search(entry_text) is None:
        return None
    return _statute_id_from_doc_number(tree)


def _date_from_fi_day_month_year_match(match: re.Match[str]) -> dt.date | None:
    return parse_fi_day_month_year(
        match.group("day"),
        match.group("month"),
        match.group("year"),
    )


def _section_label_for_source_ref(section: "etree._Element") -> str:
    num_el = section.find("./{*}num")
    if num_el is None:
        return ""
    label = _normalize_fi_parse_text(etree.tostring(num_el, method="text", encoding="unicode"))
    label = label.strip().removesuffix("§").strip()
    return label


def _separate_commencement_witnesses_from_tree(
    *,
    commencement_statute_id: str,
    tree: "etree._Element",
    source_bytes: bytes,
) -> tuple[SeparateCommencementLawWitness, ...]:
    witnesses: list[SeparateCommencementLawWitness] = []
    source_year = _statute_id_year_for_separate_commencement_scan(
        commencement_statute_id
    )
    for section in tree.findall('.//{*}section'):
        section_text = _normalize_fi_parse_text(
            etree.tostring(section, method="text", encoding="unicode")
        )
        folded_section_text = section_text.casefold()
        if (
            "tulevat voimaan" not in folded_section_text
            and "tulee voimaan" not in folded_section_text
        ):
            continue
        source_provision_ref = commencement_statute_id
        section_label = _section_label_for_source_ref(section)
        if section_label:
            source_provision_ref = f"{commencement_statute_id}/{section_label}"

        if source_year is not None:
            for paragraph in section.findall(".//{*}p"):
                paragraph_text = etree.tostring(
                    paragraph,
                    method="text",
                    encoding="unicode",
                ).strip()
                clauses = tuple(
                    extract_meta_surface_clauses(
                        paragraph_text,
                        source_year=source_year,
                    )
                )
                if len(clauses) != 1:
                    continue
                clause = clauses[0]
                if (
                    clause.text != paragraph_text
                    or clause.kind is not MetaClauseKind.COMMENCEMENT
                    or clause.scope is not MetaClauseScope.TARGET_INSTRUMENT
                    or clause.temporal_shape
                    is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
                    or not clause.target_instrument_id
                    or len(clause.target_instrument_version_ids) != 1
                ):
                    continue
                anchor = compute_source_anchor(
                    source_artifact_id=commencement_statute_id,
                    raw_bytes=source_bytes,
                    clause_text=clause.text,
                )
                if anchor is None:
                    continue
                target_version_id = clause.target_instrument_version_ids[0]
                witnesses.append(
                    SeparateCommencementLawWitness(
                        target_statute_id=target_version_id,
                        commencement_statute_id=commencement_statute_id,
                        source_provision_ref=source_provision_ref,
                        effective_date=dt.date.fromisoformat(
                            clause.effective_date
                        ),
                        rule_id=(
                            "fi_separate_commencement_"
                            "target_instrument_version_v1"
                        ),
                        source_text=clause.text,
                        source_anchor=anchor,
                        target_instrument_id=clause.target_instrument_id,
                        target_instrument_version_ids=(
                            clause.target_instrument_version_ids
                        ),
                    )
                )

        def _append_witnesses(
            *,
            cited_text: str,
            effective_date: dt.date,
            rule_id: str,
            source_provision_ref: str,
            source_text: str,
        ) -> None:
            # lawvm-regex: witness_only separate-commencement target-id extractor; emits SeparateCommencementLawWitness only, no replay-authoritative op
            for cited in _PAREN_STATUTE_ID_RE.finditer(cited_text):
                target_id = _normalize_textual_statute_id(cited.group("sid"))
                if target_id is None:
                    continue
                witnesses.append(
                    SeparateCommencementLawWitness(
                        target_statute_id=target_id,
                        commencement_statute_id=commencement_statute_id,
                        source_provision_ref=source_provision_ref,
                        effective_date=effective_date,
                        rule_id=rule_id,
                        source_text=source_text,
                    )
                )

        # lawvm-regex: witness_only C-commence separate-commencement-law list recognizer; produces witnesses only
        match = _SEPARATE_COMMENCEMENT_LIST_RE.search(section_text)
        if match:
            effective = _date_from_fi_day_month_year_match(match)
            if effective is not None:
                _append_witnesses(
                    cited_text=section_text[match.end():],
                    effective_date=effective,
                    rule_id="fi_separate_commencement_law_list",
                    source_provision_ref=source_provision_ref,
                    source_text=match.group(0).strip(),
                )

        # lawvm-regex: witness_only bounded commencement witness extractor over one source section
        for inline in _SEPARATE_COMMENCEMENT_INLINE_LIST_RE.finditer(section_text):
            effective = _date_from_fi_day_month_year_match(inline)
            if effective is None:
                continue
            _append_witnesses(
                cited_text=inline.group("subjects"),
                effective_date=effective,
                rule_id="fi_separate_commencement_decree_inline_list",
                source_provision_ref=source_provision_ref,
                source_text=inline.group(0).strip(),
            )
    return tuple(witnesses)


def _read_source_for_separate_commencement_scan(corpus: object, source_id: str) -> bytes | None:
    if isinstance(corpus, _InternalScanSourceReader):
        return corpus.read_source_for_internal_scan(source_id)
    from lawvm.corpus_store import CorpusStore

    return cast(CorpusStore, corpus).read_source(source_id)


def _normalize_statute_id_for_separate_commencement_target(raw: str) -> str | None:
    raw = raw.strip()
    text_id = _normalize_textual_statute_id(raw)
    if text_id is not None:
        return text_id
    m = re.fullmatch(r"(\d{4})/(\d{1,4})", raw)
    if m is None:
        return None
    return f"{int(m.group(1))}/{int(m.group(2))}"


def _target_statute_id_citation_bytes(target_statute_id: str) -> bytes | None:
    normalized = _normalize_statute_id_for_separate_commencement_target(target_statute_id)
    if normalized is None:
        return None
    year, number = normalized.split("/", 1)
    return f"{int(number)}/{year}".encode("ascii")


def _statute_id_year_for_separate_commencement_scan(statute_id: str) -> int | None:
    normalized = _normalize_statute_id_for_separate_commencement_target(statute_id)
    if normalized is None:
        return None
    year_text, _number = normalized.split("/", 1)
    return int(year_text)


def _source_id_is_at_or_after_separate_commencement_target_year(
    source_id: str,
    min_source_year: int | None,
) -> bool:
    if min_source_year is None:
        return True
    source_year = _statute_id_year_for_separate_commencement_scan(source_id)
    return source_year is not None and source_year >= min_source_year


_SEPARATE_COMMENCEMENT_BATCH: contextvars.ContextVar[
    dict[str, tuple[SeparateCommencementLawWitness, ...]] | None
] = contextvars.ContextVar(
    "lawvm_separate_commencement_batch",
    default=None,
)
_SEPARATE_COMMENCEMENT_TARGET_CACHE_MAX = 128
_SeparateCommencementTargetKey = tuple[tuple[str, ...], tuple[str, ...]]
_SEPARATE_COMMENCEMENT_TARGET_CACHE: weakref.WeakKeyDictionary[
    object,
    dict[
        _SeparateCommencementTargetKey,
        dict[str, tuple[SeparateCommencementLawWitness, ...]],
    ],
] = weakref.WeakKeyDictionary()


@contextmanager
def separate_commencement_witness_batch_scope() -> Generator[None]:
    """Enable a bounded replay-local cache for batched commencement witnesses."""

    existing = _SEPARATE_COMMENCEMENT_BATCH.get()
    if existing is not None:
        yield
        return
    token = _SEPARATE_COMMENCEMENT_BATCH.set({})
    try:
        yield
    finally:
        _SEPARATE_COMMENCEMENT_BATCH.reset(token)


def with_separate_commencement_witness_batch_scope(
    function: Callable[_P, _R],
) -> Callable[_P, _R]:
    """Decorate a replay boundary with the bounded witness batch cache."""

    @wraps(function)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with separate_commencement_witness_batch_scope():
            return function(*args, **kwargs)

    return wrapped


def _clear_separate_commencement_scan_tree_caches() -> None:
    """Release all metadata caches keyed by a short-lived parsed source root."""

    _normalized_tree_text_cache.clear()
    _temporary_provision_expiry_cache.clear()
    _temporary_section_expiry_cache.clear()


def _clear_separate_commencement_target_cache() -> None:
    """Clear the bounded corpus-keyed witness cache for isolated tests."""

    _SEPARATE_COMMENCEMENT_TARGET_CACHE.clear()


def clear_separate_commencement_witness_cache(corpus: object | None = None) -> None:
    """Invalidate typed commencement witnesses after a corpus source write.

    Replay-local cleanup intentionally retains these small, root-free values
    across amendment boundaries. A corpus refresh must invalidate only that
    corpus, however, or a newly fetched commencement act could leave a stale
    temporal witness in the next replay.
    """

    _separate_commencement_witness_index.cache_clear()
    _clear_separate_commencement_witnesses_for_target_cache()
    if corpus is None:
        _clear_separate_commencement_target_cache()
        return
    _SEPARATE_COMMENCEMENT_TARGET_CACHE.pop(corpus, None)


def clear_replay_source_caches() -> None:
    """Release source-root metadata caches at the replay lifecycle seam.

    The separate-commencement helpers already clear these caches around their
    own scans.  A complete replay can exercise other metadata paths as well,
    so the outer replay boundary calls this small public hook before the next
    statute enters the worker.  The bounded corpus-keyed commencement witness
    cache is intentionally not cleared here: it stores only immutable typed
    witnesses (never parsed roots or source bytes), and retaining it across
    amendment boundaries avoids rescanning the archive for every parent during
    a bench run.  A source refresh calls
    :func:`clear_separate_commencement_witness_cache` for its corpus; tests can
    call that same public hook when they need isolation.
    """

    _clear_separate_commencement_scan_tree_caches()


@lru_cache(maxsize=256)
def _separate_commencement_witnesses_for_target_cached(
    target_statute_id: str,
    corpus_key: tuple[object, ...],
) -> tuple[SeparateCommencementLawWitness, ...]:
    if not corpus_key:
        return ()
    normalized_target = _normalize_statute_id_for_separate_commencement_target(
        target_statute_id
    )
    batch = _SEPARATE_COMMENCEMENT_BATCH.get()
    if batch is not None and normalized_target is not None:
        cached = batch.get(normalized_target)
        if cached is not None:
            return cached
    from lawvm.finland.corpus import get_corpus

    target_citation = _target_statute_id_citation_bytes(target_statute_id)
    min_source_year = _statute_id_year_for_separate_commencement_scan(target_statute_id)
    if normalized_target is None or target_citation is None:
        return ()
    corpus = get_corpus()
    if isinstance(corpus, _BulkInternalScanSourceReader):
        source_rows = corpus.iter_source_bytes_for_internal_scan(min_year=min_source_year)
    else:
        source_rows = (
            (source_id, _read_source_for_separate_commencement_scan(corpus, source_id))
            for source_id in tuple(sorted(corpus.list_statute_ids()))
            if _source_id_is_at_or_after_separate_commencement_target_year(
                source_id,
                min_source_year,
            )
        )
    witnesses: list[SeparateCommencementLawWitness] = []
    for source_id, xml_bytes in source_rows:
        if (
            xml_bytes is None
            or target_citation not in xml_bytes
            or (
                b"tulevat voimaan" not in xml_bytes
                and b"tulee voimaan" not in xml_bytes
            )
        ):
            continue
        _clear_separate_commencement_scan_tree_caches()
        try:
            tree = parse_corpus_xml(xml_bytes)
            for witness in _separate_commencement_witnesses_from_tree(
                commencement_statute_id=source_id,
                tree=tree,
                source_bytes=xml_bytes,
            ):
                if witness.target_statute_id == normalized_target:
                    witnesses.append(witness)
        finally:
            _clear_separate_commencement_scan_tree_caches()
    return tuple(sorted(witnesses, key=lambda row: (row.effective_date, row.commencement_statute_id)))


def _separate_commencement_witnesses_for_target(
    target_statute_id: str,
) -> tuple[SeparateCommencementLawWitness, ...]:
    from lawvm.finland.corpus import get_corpus

    return _separate_commencement_witnesses_for_target_cached(
        target_statute_id,
        _commencement_corpus_cache_key(get_corpus()),
    )


def _clear_separate_commencement_witnesses_for_target_cache() -> None:
    _separate_commencement_witnesses_for_target_cached.cache_clear()


def _commencement_corpus_cache_key(corpus: object) -> tuple[object, ...]:
    """Fingerprint a path-bearing archive, otherwise the corpus object's id.

    Do not fall through to the default finlex path. A path-less test double
    would otherwise share the real archive's fingerprint.
    """

    from lawvm.finland.amendment_index import _corpus_source_fingerprint, _fingerprint_int

    saw_path = False
    archive = getattr(corpus, "_archive", None)
    for candidate in (archive, corpus):
        if candidate is None:
            continue
        for attr in ("path", "_path", "db_path", "_db_path", "filename", "_filename"):
            if getattr(candidate, attr, None) is not None:
                saw_path = True
                break
        if saw_path:
            break
    if saw_path:
        fingerprint = _corpus_source_fingerprint(cast("CorpusStore", corpus))
        if fingerprint is not None:
            return (
                "archive",
                str(fingerprint["path"]),
                _fingerprint_int(fingerprint["size"]),
                _fingerprint_int(fingerprint["mtime_ns"]),
            )
    return ("object", id(corpus))


class _SeparateCommencementWitnessIndex:
    """One commencement index per archive fingerprint, not the first corpus."""

    maxsize = 1

    def __init__(self) -> None:
        self._entries: dict[
            tuple[object, ...],
            dict[str, tuple[SeparateCommencementLawWitness, ...]],
        ] = {}
        self._hits = 0
        self._misses = 0

    def __call__(self) -> dict[str, tuple[SeparateCommencementLawWitness, ...]]:
        from lawvm.finland.corpus import get_corpus

        corpus = get_corpus()
        key = _commencement_corpus_cache_key(corpus)
        cached = self._entries.get(key)
        if cached is not None:
            self._hits += 1
            return cached
        self._misses += 1
        built = _scan_separate_commencement_witness_index(corpus)
        self._entries.clear()
        self._entries[key] = built
        return built

    def cache_clear(self) -> None:
        self._entries.clear()
        self._hits = 0
        self._misses = 0

    def cache_info(self) -> _LruCacheInfo:
        return _LruCacheInfo(self._hits, self._misses, self.maxsize, len(self._entries))


_separate_commencement_witness_index = _SeparateCommencementWitnessIndex()


def _scan_separate_commencement_witness_index(
    corpus: CorpusStore,
) -> dict[str, tuple[SeparateCommencementLawWitness, ...]]:
    index: dict[str, list[SeparateCommencementLawWitness]] = {}
    iter_source_bytes = getattr(corpus, "iter_source_bytes_for_internal_scan", None)
    if callable(iter_source_bytes):
        source_rows = iter_source_bytes()
    else:
        source_rows = (
            (source_id, _read_source_for_separate_commencement_scan(corpus, source_id))
            for source_id in tuple(sorted(corpus.list_statute_ids()))
        )
    for source_id, xml_bytes in source_rows:
        if (
            xml_bytes is None
            or (
                b"tulevat voimaan" not in xml_bytes
                and b"tulee voimaan" not in xml_bytes
            )
            or (
                # Keep the broad locator so target-instrument-version clauses
                # (which are not always parenthesized) remain in the index;
                # typed extraction owns the fact.
                # lawvm-regex: prefilter source-byte locator; a miss skips the source, a hit runs typed extraction
                _STATUTE_ID_BYTES_RE.search(xml_bytes) is None
            )
        ):
            continue
        # The metadata helpers retain a few bounded caches keyed by
        # ``id(tree)``.  The scan parses many short-lived roots, so an lxml
        # object-id can be reused while the index is being built.  Clear those
        # caches around each root; the index stores only typed witness values,
        # never a source tree, and therefore does not need to retain them.
        _clear_separate_commencement_scan_tree_caches()
        tree = parse_corpus_xml(xml_bytes)
        try:
            for witness in _separate_commencement_witnesses_from_tree(
                commencement_statute_id=source_id,
                tree=tree,
                source_bytes=xml_bytes,
            ):
                index.setdefault(witness.target_statute_id, []).append(witness)
        finally:
            _clear_separate_commencement_scan_tree_caches()
    return {
        target_id: tuple(sorted(rows, key=lambda row: (row.effective_date, row.commencement_statute_id)))
        for target_id, rows in index.items()
    }


def _separate_commencement_witness_index_for_targets(
    target_statute_ids: tuple[str, ...],
    *,
    list_only_target_statute_ids: tuple[str, ...] = (),
    corpus: "CorpusStore | None" = None,
) -> dict[str, tuple[SeparateCommencementLawWitness, ...]]:
    """Build a typed commencement index only for the requested target IDs.

    The historical all-target index parsed every source XML root before the
    typed extractor could discard unrelated statutes.  Replay selection already
    owns the finite pending target set, so use that set as a byte-level
    prefilter and parse only source artifacts that can mention one of those
    targets.  The byte check is routing evidence only; the same structural
    extractor below remains the sole witness producer and the caller retains the
    source-year admission filter.
    """

    valid_targets = tuple(
        dict.fromkeys(
            normalized
            for raw in target_statute_ids
            if (normalized := _normalize_statute_id_for_separate_commencement_target(raw))
        )
    )
    if not valid_targets:
        return {}
    list_only_targets = frozenset(list_only_target_statute_ids)
    if not list_only_targets.issubset(valid_targets):
        raise ValueError(
            "list-only separate-commencement targets must be normalized members "
            "of the requested target set"
        )
    # Benchmarks may deliberately build the complete typed index once before
    # forking workers.  Reuse that immutable value rather than rescanning the
    # archive for every parent; ordinary replay callers still take the bounded
    # target-local path below.
    if _separate_commencement_witness_index.cache_info().currsize:
        full_index = _separate_commencement_witness_index()
        return {
            target: (full_index[target] if target in full_index else ())
            for target in valid_targets
        }

    def _citation_bytes(targets: Iterable[str]) -> set[bytes]:
        citations: set[bytes] = set()
        for target in targets:
            year, number = target.split("/", 1)
            # Both forms are accepted by the typed source extractor's
            # identifier normalization (published corpus clauses use either
            # ordering).
            citations.add(f"{int(number)}/{int(year)}".encode("ascii"))
            citations.add(f"{int(year)}/{int(number)}".encode("ascii"))
        return citations

    broad_target_citations = _citation_bytes(
        target for target in valid_targets if target not in list_only_targets
    )
    list_target_citations = {
        citation
        for target in list_only_targets
        if (citation := _target_statute_id_citation_bytes(target)) is not None
    }
    # The list and inline-list witness owners extract target IDs only from
    # exact parenthesized citations via ``_PAREN_STATUTE_ID_RE``.  Routing
    # those already-typed list-only targets through the same bounded shape
    # avoids parsing unrelated source roots; it does not produce a witness.
    # Search the source bytes once for the whole finite target set.  Small
    # batches are common in replay (often one or two pending acts), and a few
    # literal ``bytes.__contains__`` checks avoid the regex engine's repeated
    # per-row bookkeeping on long XML blobs.  Keep one alternation for larger
    # batches so routing does not become O(targets * source-bytes).  Both paths
    # are routing evidence only; the typed tree extractor below owns witness
    # facts and replay authority.
    target_citation_literals = tuple(
        sorted(
            (
                *broad_target_citations,
                *(b"(" + citation + b")" for citation in list_target_citations),
            ),
            key=len,
            reverse=True,
        )
    )
    target_citation_pattern = (
        None
        if len(target_citation_literals) <= 8
        else re.compile(
            rb"(?:"
            + b"|".join(
                re.escape(literal) for literal in target_citation_literals
            )
            + rb")"
        )
    )

    if corpus is None:
        from lawvm.finland.corpus import get_corpus

        corpus = get_corpus()
    min_source_year = min(
        year
        for target in valid_targets
        if (year := _statute_id_year_for_separate_commencement_scan(target)) is not None
    )
    iter_source_bytes = getattr(corpus, "iter_source_bytes_for_internal_scan", None)
    if callable(iter_source_bytes):
        source_rows = iter_source_bytes(min_year=min_source_year)
    else:
        source_rows = (
            (source_id, _read_source_for_separate_commencement_scan(corpus, source_id))
            for source_id in tuple(sorted(corpus.list_statute_ids()))
            if _source_id_is_at_or_after_separate_commencement_target_year(
                source_id, min_source_year
            )
        )
    index: dict[str, list[SeparateCommencementLawWitness]] = {}
    wanted = frozenset(valid_targets)
    for source_id, xml_bytes in source_rows:
        if xml_bytes is None:
            continue
        if target_citation_pattern is None:
            # This is a routing prefilter only; the typed tree extractor below
            # remains the sole witness owner.  Avoid allocating a generator for
            # the common small-target batch (the cProfile hot path showed
            # ~139k generator iterations here for one corpus scan).
            has_target_citation = False
            for literal in target_citation_literals:
                if literal in xml_bytes:
                    has_target_citation = True
                    break
            if not has_target_citation:
                continue
        # lawvm-regex: prefilter finite target-literal presence; a miss skips the source, a hit runs the structural extractor
        elif target_citation_pattern.search(xml_bytes) is None:
            continue
        # Check the rare target citation before the broad commencement phrases.
        # This keeps the routing-only scan from searching both phrases in every
        # source that cannot mention one of the finite requested targets; the
        # structural extractor below remains the sole witness producer.
        if (
            b"tulevat voimaan" not in xml_bytes
            and b"tulee voimaan" not in xml_bytes
        ):
            continue
        tree = parse_corpus_xml(xml_bytes)
        # See the all-target index for why these caches are cleared around each
        # short-lived root.  This function stores typed witnesses only.
        _clear_separate_commencement_scan_tree_caches()
        try:
            for witness in _separate_commencement_witnesses_from_tree(
                commencement_statute_id=source_id,
                tree=tree,
                source_bytes=xml_bytes,
            ):
                if witness.target_statute_id in wanted:
                    index.setdefault(witness.target_statute_id, []).append(witness)
        finally:
            _clear_separate_commencement_scan_tree_caches()
    return {
        target_id: tuple(
            sorted(rows, key=lambda row: (row.effective_date, row.commencement_statute_id))
        )
        for target_id, rows in index.items()
    }


def separate_commencement_law_witness(
    target_statute_id: str,
) -> SeparateCommencementLawWitness | None:
    """Return the deterministic separate-law commencement witness for *target*.

    Finland has amendment acts whose own entry-into-force clause says only that
    commencement is enacted separately by law. A later voimaanpano act may list
    those amendment acts under a shared fixed date. This helper resolves only
    that explicit list shape; absent or ambiguous witnesses stay unresolved.
    """
    normalized_target = _normalize_statute_id_for_separate_commencement_target(
        target_statute_id
    )
    batch = _SEPARATE_COMMENCEMENT_BATCH.get()
    if batch is not None and normalized_target is not None:
        rows = (batch[normalized_target] if normalized_target in batch else ())
    else:
        rows = _separate_commencement_witnesses_for_target(target_statute_id)
    if len(rows) != 1:
        return None
    return rows[0]


def separate_commencement_law_witnesses_for_targets(
    target_statute_ids: Iterable[str],
    *,
    list_only_target_statute_ids: Iterable[str] = (),
) -> dict[str, tuple[SeparateCommencementLawWitness, ...]]:
    """Resolve several deferred-commencement targets in one source scan.

    The single-target resolver remains the public compatibility surface for
    callers that need one witness.  Replay selection already has a bounded set
    of candidate acts, however; scanning the archive once for that set avoids
    repeating the same read-only corpus walk for every pending act.  Typed
    selection may identify targets whose only supported witness family uses an
    exact parenthesized citation and pass them through
    ``list_only_target_statute_ids``.  That value narrows source-byte routing
    only: the structural extractor remains the sole witness producer.  The
    returned rows use the exact same typed extractor and ordering as the
    single-target path, and are empty for missing/ambiguous targets rather than
    granting any new authority.
    """

    normalized_targets = tuple(
        dict.fromkeys(
            normalized
            for raw in target_statute_ids
            if (normalized := _normalize_statute_id_for_separate_commencement_target(raw))
        )
    )
    if not normalized_targets:
        return {}
    normalized_list_only_targets: list[str] = []
    for raw in list_only_target_statute_ids:
        normalized = _normalize_statute_id_for_separate_commencement_target(raw)
        if normalized is None:
            raise ValueError(
                "list-only separate-commencement target must be a valid statute ID"
            )
        if normalized not in normalized_list_only_targets:
            normalized_list_only_targets.append(normalized)
    unknown_list_only_targets = set(normalized_list_only_targets).difference(
        normalized_targets
    )
    if unknown_list_only_targets:
        raise ValueError(
            "list-only separate-commencement targets must belong to the requested set"
        )
    target_citations = {
        target: _target_statute_id_citation_bytes(target)
        for target in normalized_targets
    }
    target_years = {
        target: _statute_id_year_for_separate_commencement_scan(target)
        for target in normalized_targets
    }
    valid_targets = tuple(
        target
        for target in normalized_targets
        if target_citations[target] is not None and target_years[target] is not None
    )
    if not valid_targets:
        return {target: () for target in normalized_targets}
    valid_target_years: dict[str, int] = {}
    for target in valid_targets:
        target_year = target_years[target]
        if target_year is not None:
            valid_target_years[target] = target_year

    from lawvm.finland.corpus import get_corpus

    corpus = get_corpus()
    cache_key: _SeparateCommencementTargetKey = (
        tuple(sorted(normalized_targets)),
        tuple(sorted(normalized_list_only_targets)),
    )
    corpus_cache = _SEPARATE_COMMENCEMENT_TARGET_CACHE.setdefault(corpus, {})
    cached = corpus_cache.get(cache_key)
    if cached is not None:
        resolved = dict(cached)
        batch = _SEPARATE_COMMENCEMENT_BATCH.get()
        if batch is not None:
            batch.update(resolved)
        return resolved

    # The index is built by the same typed tree extractor as the historical
    # target-local scan.  Filter its rows by the target/source-year relation
    # that the batch scan enforced; this keeps the optimization observational
    # and prevents an earlier commencement witness from becoming admissible.
    index = _separate_commencement_witness_index_for_targets(
        valid_targets,
        list_only_target_statute_ids=tuple(
            target
            for target in normalized_list_only_targets
            if target in valid_targets
        ),
        corpus=corpus,
    )
    resolved: dict[str, tuple[SeparateCommencementLawWitness, ...]] = {}
    for target in normalized_targets:
        target_year = valid_target_years.get(target)
        rows: list[SeparateCommencementLawWitness] = []
        for row in (index[target] if target in index else ()):
            source_year = _statute_id_year_for_separate_commencement_scan(
                row.commencement_statute_id
            )
            if (
                target_year is not None
                and source_year is not None
                and source_year >= target_year
            ):
                rows.append(row)
        resolved[target] = tuple(rows)
    if (
        cache_key not in corpus_cache
        and len(corpus_cache) >= _SEPARATE_COMMENCEMENT_TARGET_CACHE_MAX
    ):
        oldest_key = next(iter(corpus_cache))
        del corpus_cache[oldest_key]
    corpus_cache[cache_key] = dict(resolved)
    batch = _SEPARATE_COMMENCEMENT_BATCH.get()
    if batch is not None:
        batch.update(resolved)
    return resolved


def _expand_section_range(start: str, end: str) -> set[str]:
    """Expand an en-dash range like '16 a–16 g' into individual section labels.

    Both ``start`` and ``end`` have already been normalised (whitespace collapsed,
    NBSP replaced with space).  If the range cannot be parsed deterministically we
    return the two endpoints so callers at least cover the boundaries.
    """
    # Normalise: remove all spaces so '16 a' → '16a'
    s = re.sub(r'\s+', '', start).lower()
    e = re.sub(r'\s+', '', end).lower()

    # Fast path: identical endpoints
    if s == e:
        return {s}

    # Try to expand numeric-plus-optional-letter ranges, e.g. 16a–16g or 58i–58k
    m_s = re.fullmatch(r'(\d+)([a-z]?)', s)
    m_e = re.fullmatch(r'(\d+)([a-z]?)', e)
    if m_s and m_e and m_s.group(1) == m_e.group(1):
        # Same numeric base, letter suffix range: 16a … 16g
        base = m_s.group(1)
        l_s = m_s.group(2)
        l_e = m_e.group(2)
        if l_s and l_e and l_s <= l_e:
            return {f"{base}{chr(c)}" for c in range(ord(l_s), ord(l_e) + 1)}
    if m_s and m_e and m_s.group(2) and not m_e.group(2):
        # Alpha-start to later plain-number end: 52a … 55 → 52a, 53, 54, 55
        n_s = int(m_s.group(1))
        n_e = int(m_e.group(1))
        if n_s < n_e:
            return {f"{n_s}{m_s.group(2)}"} | {str(n) for n in range(n_s + 1, n_e + 1)}
    if m_s and m_e and not m_s.group(2) and not m_e.group(2):
        # Pure numeric range: 10–14
        n_s = int(m_s.group(1))
        n_e = int(m_e.group(1))
        if n_s <= n_e:
            return {str(n) for n in range(n_s, n_e + 1)}

    # Fallback: return both endpoints
    return {s, e}


def _parse_section_list_labels(raw: str) -> set[str]:
    """Parse a Finnish section-list string into a set of normalised labels.

    Handles:
    - simple lists:  ``5, 8 b, 11 ja 12``
    - sekä separator: ``87 a ja 89 a sekä 90``
    - en-dash ranges: ``16 a–16 g`` (U+2013)
    - em-dash ranges: ``43 a—43 c`` (U+2014, normalised to en-dash by caller)
    - NBSP / thin space within section numbers (normalised to space by caller)
    - complex multi-§ clauses: ``16 a–16 g ja 58 i–58 k §, 79 §:n 3 momentti sekä 87 a ja 89 a §``

    Callers are expected to pass text that has already been through
    ``_normalize_fi_parse_text``.  As belt-and-suspenders this function also
    applies that normalization in case it is called directly with raw XML text.
    """
    text = _normalize_fi_parse_text(raw)
    _EN_DASH = "–"
    text = text.replace("-", _EN_DASH).replace("―", _EN_DASH)

    # The contract: a Finnish section-list is a sequence of section items
    # separated by comma, semicolon, or the words "ja" / "sekä" ("and" /
    # "and also"). Each item is a section number, optionally an alpha suffix,
    # optionally an en-dash range, followed by a "§" marker and possibly a
    # pykälä/momentti qualifier ("§:n 3 momentti"). We want the section labels
    # only; the "§" marker and everything after it (the qualifier) is dropped.
    #
    # Split on the separators FIRST, then per item strip the "§" tail. This
    # is the principled inverse of the original code, which tried to strip the
    # "§" tail first with a single re.sub whose stop set was the negated char
    # class [^,;ja sekä–]. That char class was a coincidence, not a
    # contract: it negated the *characters* {j, a, s, e, k, ä, space} rather
    # than the *words* "ja"/"sekä", and it left the post-"§" qualifier text
    # (e.g. "3 momentti") in place to leak in as a bogus label like
    # "793momentti". Splitting on word-boundaried separators and truncating
    # each item at its "§" expresses the actual intent and drops the qualifier.
    # lawvm-regex: separator tokenizer for a FI section list; \b(?:ja|sekä)\b
    # matches the connective WORDS (not letters), [,;] the punctuation
    # separators; ranges (en-dash) stay intra-item and are expanded below.
    items = re.split(
        r"\s*(?:[,;]|\bja\b|\bsekä\b)\s*", text.strip(), flags=re.IGNORECASE
    )
    labels: set[str] = set()
    for item in items:
        # Drop the "§" marker and any trailing pykälä/momentti qualifier;
        # the section number (and any en-dash range / alpha suffix) precedes "§".
        item = item.split("§", 1)[0].strip()
        if not item:
            continue
        # Check for en-dash range (em-dash already normalised to en-dash above)
        if _EN_DASH in item:
            parts = item.split(_EN_DASH, 1)
            labels.update(_expand_section_range(parts[0].strip(), parts[1].strip()))
        else:
            norm = re.sub(r"\s+", "", item).lower()
            if norm:
                labels.add(norm)
    return labels


def _parse_scoped_section_label_groups(
    raw: str,
) -> tuple[tuple[str | None, frozenset[str]], ...]:
    """Parse section labels while preserving an explicit chapter qualifier.

    The expiry surface historically projected ``7 luvun 5 a §`` through the
    label-only helper and produced the bogus label ``7luvun5a``.  That loses
    both the section identity and the chapter scope.  Reuse the canonical body
    reference parser for the structural carrier, falling back to the legacy
    label tokenizer only when the reference grammar cannot prove a target.
    """
    normalized = _normalize_fi_parse_text(raw).strip()
    if not normalized:
        return ()
    parser_input = (
        normalized
        if normalized.rstrip().endswith("§")
        else f"{normalized} §"
    )
    parsed = parse_body_provision_tail(parser_input)
    grouped: dict[str | None, set[str]] = {}
    for target in parsed:
        section = _norm_num_token(target.section_label)
        if not section:
            continue
        chapter = _norm_num_token(target.chapter) if target.chapter else None
        grouped.setdefault(chapter, set()).add(section)
    if grouped:
        return tuple(
            (chapter, frozenset(labels))
            for chapter, labels in grouped.items()
            if labels
        )
    labels = _parse_section_list_labels(normalized)
    return ((None, frozenset(labels)),) if labels else ()


def _parse_whole_section_label_groups(
    raw: str,
) -> tuple[tuple[str | None, frozenset[str]], ...]:
    """Return only bare section targets, retaining any chapter qualifier."""
    normalized = _normalize_fi_parse_text(raw).strip()
    if not normalized:
        return ()
    parser_input = (
        normalized
        if normalized.rstrip().endswith("§")
        else f"{normalized} §"
    )
    parsed = parse_body_provision_tail(parser_input)
    grouped: dict[str | None, set[str]] = {}
    for target in parsed:
        if (
            target.subsection_num is not None
            or target.item_label is not None
            or target.subitem_label is not None
        ):
            continue
        section = _norm_num_token(target.section_label)
        if not section:
            continue
        chapter = _norm_num_token(target.chapter) if target.chapter else None
        grouped.setdefault(chapter, set()).add(section)
    if grouped:
        return tuple(
            (chapter, frozenset(labels))
            for chapter, labels in grouped.items()
            if labels
        )
    labels = _parse_section_list_labels(normalized)
    return ((None, frozenset(labels)),) if labels else ()


def _subsection_clause_section_labels(raw: str) -> set[str]:
    """Section labels for a subsection-scoped sunset clause's ``group(1)``.

    The subsection anchors (``… §:n N momentti …``) capture in ``group(1)``
    everything up to the last ``§:n``. Two shapes:

    * a SINGLE owning section ("51" from "Lain 51 §:n 5 momentti …") — emit it as
      the section-scoped granularity hint, exactly as before;
    * a MIXED multi-provision list (``group(1)`` carries an embedded ``§``, e.g.
      "3 §:n otsikko sekä 3 ja 4 momentti, 4 §:n …" or "1 §:n 2 momentti, … 11 §,
      … 22 §:n 1 momentti") — emit NOTHING here. The momentti/otsikko scopes are
      owned by the provision path + whole-section promotion guard, and any genuine
      whole-section run in the list ("58 c–58 h ja 59 a–59 e §") is already taken
      by the dedicated whole-section anchor (``_TEMPORARY_SECTION_EXPIRY_RE``);
      re-deriving labels here over-expires sections that keep most of their content
      (the bug EH1's correct section-list labels surfaced — the labels used to be
      harmless junk) and duplicates the whole-section anchor's expiries.
    """
    if "§" in raw:
        return set()
    return _parse_section_list_labels(raw)


_temporary_section_expiry_cache: dict[
    tuple[int, str, int],
    tuple[TemporarySectionExpiryOverride, ...],
] = {}


@dataclass(frozen=True, slots=True)
class TemporaryProvisionExpiryOverride:
    """Exact temporary-expiry scope for one structural provision target.

    Most fixed-term clauses name a section facet/subsection, but Finnish
    voimaantulosäännös text can also name a whole chapter (for example
    ``2 a luku``).  The target level is explicit: exactly one of ``section``
    or ``chapter`` is populated.  Keeping both on the same typed carrier lets
    the source parser remain one family while preventing a bare label from
    being interpreted at the wrong address level downstream.
    """

    target_mid: str
    section: str
    subsection: int | None
    special: str | None
    expiry: dt.date
    rule_id: str
    chapter: str | None = None

    def __post_init__(self) -> None:
        has_section = bool(self.section)
        has_chapter = bool(self.chapter)
        if has_section == has_chapter:
            raise ValueError(
                "temporary expiry override must name exactly one section or chapter"
            )
        if has_chapter and (self.subsection is not None or self.special is not None):
            raise ValueError(
                "chapter temporary expiry override cannot carry a subsection facet"
            )


@dataclass(frozen=True, slots=True)
class TemporarySectionApplicabilityWindow:
    """A section-scoped applicability window that bounds a temporary effect."""

    target_mid: str
    sections: frozenset[str]
    start: dt.date
    expiry: dt.date
    rule_id: str


_temporary_provision_expiry_cache: dict[tuple[int, str, int], tuple[TemporaryProvisionExpiryOverride, ...]] = {}
_TEMPORARY_SECTION_EXPIRY_TEXT_ANCHORS = (
    "voimassa",
    "väliaikaisesta muuttamisesta",
    "välisenä aikana",
)
_TEMPORARY_SECTION_CHARS = r"[\d\w\s,\-\u2013\u2015:§]"
_TEMPORARY_SECTION_CHARS_SIMPLE = r"[\d\w\s,\-\u2013\u2015]"
_TEMPORARY_SINGLE_SECTION_CHARS = r"[\dA-Za-zÄÖÅäöå\s]"
_TEMPORARY_CESSATION_SECTION_CHARS = r"[\dA-Za-zÄÖÅäöå\s,\u2013]+"
_TEMPORARY_CITED_COMMENCEMENT_RE = compile_classifier_regex(r"\(\s*(\d{1,4}/\d{4}|\d{4}/\d+)\s*\)\s+voimaantulosäänn", re.IGNORECASE, classifier_id="fi.metadata.temporary_cited_commencement_re")
_TEMPORARY_SECTION_EXPIRY_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+({_TEMPORARY_SECTION_CHARS}+?)\s*§"
    rf"(?:\s+ja\s+sen\s+edellä\s+oleva\s+väliotsikko)?"
    rf"(?:\s*sekä\s+({_TEMPORARY_SECTION_CHARS_SIMPLE}+?)\s*§[^.]*?(?=\s+(?:ovat|on)\s))?"
    rf"\s+(?:ovat|on)\s+voimassa\s+(?:\d{{1,2}}\s+päivästä\s+[a-zäöå]+\s+)?"
    rf"(?P<datetail>\d{{1,2}}\s+päivään\s+[a-zäöå]+\s+\d{{4}})",
    re.IGNORECASE,
)
_TEMPORARY_SECTION_APPLICABILITY_WINDOW_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+"
    rf"(?P<subject>{_TEMPORARY_SECTION_CHARS}+?\s*§(?::[a-zäöå]+)?)\s+"
    rf"sovelletaan\s+[^.]*?\bjoka\s+tapahtuu\s+"
    rf"(?P<startday>\d{{1,2}})\s+päivän\s+(?P<startmonth>[a-zäöå]+)\s+(?P<startyear>\d{{4}})\s+ja\s+"
    rf"(?P<endday>\d{{1,2}})\s+päivän\s+(?P<endmonth>[a-zäöå]+)\s+(?P<endyear>\d{{4}})\s+"
    rf"välisenä\s+aikana",
    re.IGNORECASE,
)
# Per-date split of a `_TEMPORARY_SECTION_EXPIRY_RE` match span (group 0). The
# anchor exposes only one ``datetail`` (its LAST date), which is correct when the
# whole coordinated list shares one date ("59 §:n 2 momentti ja 62 § ovat voimassa
# … 2025"). When the span instead carries MORE THAN ONE ``… (ovat|on) voimassa …
# <date>`` segment (sections coordinated by "ja"/"sekä" but each with its OWN date,
# e.g. "64 a §:n 3 momentti on voimassa … 2025 ja lain 127 f § on voimassa …
# 2027"), the single last-date cannot be attributed to every section. These two
# patterns let the override builder count the date segments and, only when >1,
# attribute each date to the sections in ITS segment. A single-date span is left
# to the unchanged whole-list path, so those cases stay byte-identical.
# lawvm-regex: per-date segmenter for a multi-date temporary-expiry span; section
# structure delegated to _parse_section_list_labels, date to the shared match_fi_date
_TEMPORARY_SECTION_EXPIRY_DATE_SEGMENT_RE = re.compile(
    r"(?:ovat|on)\s+voimassa\s+(?:\d{1,2}\s+päivästä\s+[a-zäöå]+\s+)?"
    r"\d{1,2}\s+päivään\s+[a-zäöå]+\s+\d{4}",
    re.IGNORECASE,
)
_TEMPORARY_SECTION_EXPIRY_PER_DATE_RE = re.compile(
    r"(?P<sections>.+?)\s*(?:ovat|on)\s+voimassa\s+"
    r"(?:\d{1,2}\s+päivästä\s+[a-zäöå]+\s+)?"
    r"(?P<datetail>\d{1,2}\s+päivään\s+[a-zäöå]+\s+\d{4})",
    re.IGNORECASE,
)
# Leading connective / cited-act head that a later per-date segment carries over
# from the preceding "ja lain …"/"sekä asetuksen …" join; stripped so the section
# tokenizer sees only the section list (e.g. "ja lain 127 f §" -> "127 f §").
_TEMPORARY_SECTION_EXPIRY_SEGMENT_HEAD_RE = compile_classifier_regex(
    r"^\s*(?:ja|sekä|,|;)\s+",
    re.IGNORECASE,
    classifier_id="fi.metadata.temporary_section_expiry_segment_head",
    enable_prefilter=False,
)
_TEMPORARY_SECTION_EXPIRY_SEGMENT_CITED_HEAD_RE = compile_classifier_regex(
    r"^(?:Lain|Asetuksen|Päätöksen|Sen)\s+",
    re.IGNORECASE,
    classifier_id="fi.metadata.temporary_section_expiry_segment_cited_head",
    enable_prefilter=False,
)
_TEMPORARY_ADDED_SECTION_EXPIRY_RE = re.compile(
    rf"(?:Lakiin|Asetukseen|Päätökseen)\s+väliaikaisesti\s+(?:lisätty|lisätyt)\s+"
    rf"({_TEMPORARY_SECTION_CHARS}+?)\s*§\s+"
    rf"(?:ovat|on)\s+voimassa\s+"
    rf"(\d{{1,2}})\s+päivään\s+([a-zäöå]+)\s+(\d{{4}})",
    re.IGNORECASE,
)
_TEMPORARY_SUBSECTION_EXPIRY_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+({_TEMPORARY_SECTION_CHARS}+?)\s*§:n\s+"
    rf"\d+\s+momentti\s+(?:ovat|on)\s+voimassa\s+"
    rf"(?P<datetail>\d{{1,2}}\s+päivään\s+[a-zäöå]+\s+\d{{4}})",
    re.IGNORECASE,
)
_TEMPORARY_CHAINED_SECTION_EXPIRY_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+(?P<section>{_TEMPORARY_SINGLE_SECTION_CHARS}+?)\s*§\s+on\s+voimassa\s+"
    rf"(?P<datetail>\d{{1,2}}\s+päivään\s+[a-zäöå]+\s+\d{{4}})"
    rf"(?P<chain>(?:\s+(?:ja|sekä)\s+{_TEMPORARY_SINGLE_SECTION_CHARS}+?\s*§\s+\d{{1,2}}\s+päivään\s+[a-zäöå]+\s+\d{{4}})+)",
    re.IGNORECASE,
)
_TEMPORARY_CHAINED_SECTION_EXPIRY_TAIL_RE = re.compile(
    rf"(?:ja|sekä)\s+(?P<section>{_TEMPORARY_SINGLE_SECTION_CHARS}+?)\s*§"
    rf"(?:\s+ja\s+sen\s+edellä\s+oleva\s+väliotsikko)?\s+"
    rf"(?P<datetail>\d{{1,2}}\s+päivään\s+[a-zäöå]+\s+\d{{4}})",
    re.IGNORECASE,
)
_TEMPORARY_CHAINED_PROVISION_EXPIRY_TAIL_RE = re.compile(
    r"(?:ja|sekä)\s+"
    r"(?P<subject>[^.]+?§:n\s+[^.]+?)\s+"
    r"(?P<datetail>\d{1,2}\s+päivään\s+[a-zäöå]+\s+\d{4})",
    re.IGNORECASE,
)
_TEMPORARY_SECTION_YEAR_END_EXPIRY_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+({_TEMPORARY_SECTION_CHARS}+?)\s*§\s+(?:ovat|on)\s+voimassa\s+(?P<datetail>vuoden\s+\d{{4}}\s+loppuun)",
    re.IGNORECASE,
)
_TEMPORARY_SUBSECTION_YEAR_END_EXPIRY_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Sen)\s+({_TEMPORARY_SECTION_CHARS}+?)\s*§:n\s+"
    rf"\d+\s+momentti\s+(?:ovat|on)\s+voimassa\s+(?P<datetail>vuoden\s+\d{{4}}\s+loppuun)",
    re.IGNORECASE,
)
_TEMPORARY_SECTION_CESSATION_RE = re.compile(
    rf"(?:Lain|Asetuksen|Päätöksen|Tämän lain)\s+({_TEMPORARY_CESSATION_SECTION_CHARS})\s*§\s+lakkaa\s+olemasta\s+voimassa\s*,?\s+kun\s+tämä\s+laki\s+tulee\s+muilta\s+osin\s+voimaan",
    re.IGNORECASE,
)
# Section numbers are fixed-length alternations. A repeat whose body contains
# another quantifier (optional spaces, optional ``ja``) is the catastrophic
# title-list shape, and ``compile_classifier_regex`` rejects that nesting.
_TITLE_SECTION_TOKEN = (
    r"(?:"
    r"\d\d\d\d[ \t\u00a0][a-z](?![a-z])|\d\d\d[ \t\u00a0][a-z](?![a-z])|"
    r"\d\d[ \t\u00a0][a-z](?![a-z])|\d[ \t\u00a0][a-z](?![a-z])|"
    r"\d\d\d\d[a-z](?![a-z])|\d\d\d[a-z](?![a-z])|\d\d[a-z](?![a-z])|\d[a-z](?![a-z])|"
    r"\d\d\d\d|\d\d\d|\d\d|\d"
    r")"
)
_TITLE_SECTION_SEPARATOR = (
    r"(?:,[ \t\u00a0]|,|[ \t\u00a0]ja[ \t\u00a0]|[ \t\u00a0]sekä[ \t\u00a0]|[ \t\u00a0])"
)
_TEMPORARY_TITLE_SCOPED_SECTION_RE = compile_classifier_regex(
    rf"({_TITLE_SECTION_TOKEN}(?:{_TITLE_SECTION_SEPARATOR}{_TITLE_SECTION_TOKEN}){{0,40}})"
    rf"\s{{0,4}}§:n\s+väliaikaisesta\s+muuttamisesta",
    re.IGNORECASE,
    classifier_id="fi.metadata.temporary_title_scoped_section",
)
_TEMPORARY_TITLE_SECTION_LABEL_RE = compile_classifier_regex(
    r"\d+\s*(?:[a-z](?![a-z]))?",
    classifier_id="fi.metadata.temporary_title_section_label",
    enable_prefilter=False,
)
_LEADING_CHAPTER_CONTEXT_RE = re.compile(r"^\s*(?:[\d\w]+\s+)*luvun\s+", re.IGNORECASE)
# Sentence ANCHOR (§1.11 cheap prefilter, not a structural parser): locates a
# scoped temporary-expiry sentence and splits it into the SUBJECT span (the
# provision reference, handed to the shared sub-ref grammar) and the DATE-tail
# span (handed to the canonical expiry-date extractor). The anchor itself does
# NOT parse provision structure or build a calendar date — both are delegated:
#   * subject  -> references.sections.parse_body_provision_tail (sections +
#                 momentti coordination/ranges/letter-suffix) + an otsikko
#                 facet detector on each section's ``§:n …`` clause;
#   * datetail -> temporal_lowering._extract_expiry_date_from_text (the canonical
#                 ``NN päivä[äa]n Kkkuuta YYYY`` recognizer reused across the
#                 temporal family).
# The ``päivästä`` start-of-range arm before the date is tolerated and skipped so
# the bound is read from the terminal date, exactly as before.
_TEMPORARY_EXPIRY_SENTENCE_RE = re.compile(
    r"(?:(?:Lain|Asetuksen|Päätöksen|Sen)\s+|"
    r"(?:Lakiin|Asetukseen|Päätökseen)\s+väliaikaisesti\s+(?:lisätty|lisätyt)\s+)"
    r"(?P<subject>[^.]+?)\s+"
    r"(?:ovat|on)\s+voimassa\s+"
    r"(?:\d{1,2}\s+päivästä\s+[a-zäöå]+\s+)?"
    r"(?P<datetail>\d{1,2}\s+päivään\s+[a-zäöå]+\s+\d{4})",
    re.IGNORECASE,
)

# Chapter references in a scoped fixed-term sentence are parsed through the
# same typed body-reference grammar as section/provision references below.  The
# regex is only a bounded locator for the candidate span; it does not mint a
# target or expiry on its own (AGENTS.md §1.11).
_TEMPORARY_CHAPTER_REF_RE = re.compile(
    r"\b\d+\s*[a-z]?\s+luku\b",
    re.IGNORECASE,
)

# Otsikko (heading) facet detector for one section's ``N §:n …`` clause body.
_OTSIKKO_FACET_RE = compile_classifier_regex(
    r"\botsikko\b",
    flags=re.IGNORECASE,
    classifier_id="fi.metadata.otsikko_facet",
    enable_prefilter=True,
)


def _temporary_provision_expiry_overrides(
    tree: "etree._Element",
    source_statute_id: str,
    *,
    raw_text: str | None = None,
) -> tuple[TemporaryProvisionExpiryOverride, ...]:
    """Return exact subsection/facet expiry overrides from scoped sunset text.

    This covers mixed clauses such as:
    ``Asetuksen 3 §:n otsikko sekä 3 ja 4 momentti, 4 §:n 3 ja 4 momentti
    ... ovat voimassa 31 päivään joulukuuta 2025``.
    """
    eit_els = tree.findall('.//{*}hcontainer[@name="entryIntoForce"]')
    raw_text = (
        " ".join(etree.tostring(el, method="text", encoding="unicode") for el in eit_els)
        if eit_els
        else raw_text if raw_text is not None else etree.tostring(tree, method="text", encoding="unicode")
    )
    cache_key = (id(tree), source_statute_id, hash(raw_text))
    cached = _temporary_provision_expiry_cache.get(cache_key)
    if cached is not None:
        return cached
    if "voimassa" not in raw_text.casefold():
        _temporary_provision_expiry_cache[cache_key] = ()
        return ()
    text = _normalize_fi_parse_text(raw_text)
    overrides: list[TemporaryProvisionExpiryOverride] = []
    seen: set[tuple[str, str, int | None, str | None, str, str]] = set()

    def _append_subject_overrides(subject: str, expiry: dt.date) -> None:
        # DATE: delegate to the canonical temporal-family expiry-date extractor.
        # The anchor constrained the tail to ``NN päivään Kkkuuta YYYY`` so the
        # extractor reads exactly that bound (no earlier essive date can shadow).
        #
        # SUBJECT: split into per-section ``N §:n …`` clauses (the facet scope),
        # then delegate the section + momentti structure of each clause to the
        # shared sub-ref grammar. Only ``§:n``-bodied facets are owned here
        # (otsikko + momentti); whole-section / bare-``§`` scopes are handled by
        # _temporary_section_expiry_overrides, so they are NOT emitted here.
        # lawvm-regex: owning_parser V-expiry per-section ``N §:n …`` clause splitter; section/momentti structure delegated to the shared sub-ref grammar, this only segments the facet scope
        for scoped in re.finditer(
            r'(?P<section>\d+\s*[a-z]?)\s*§:n\s+'
            r'(?P<body>.*?)(?=(?:,\s*|\s+ja\s+|\s+sekä\s+)\d+\s*[a-z]?\s*§:n|$)',
            subject,
            flags=re.IGNORECASE,
        ):
            section = _norm_num_token(scoped.group("section"))
            body = scoped.group("body")
            if not section:
                continue
            # lawvm-regex: owning_parser V-expiry otsikko-facet discriminator over the already-segmented clause body
            if _OTSIKKO_FACET_RE.search(body):
                key = (
                    source_statute_id,
                    section,
                    None,
                    "otsikko",
                    expiry.isoformat(),
                    "",
                )
                if key not in seen:
                    seen.add(key)
                    overrides.append(
                        TemporaryProvisionExpiryOverride(
                            target_mid=source_statute_id,
                            section=section,
                            subsection=None,
                            special="otsikko",
                            expiry=expiry,
                            rule_id="fi_temporary_exact_provision_expiry",
                        )
                    )
            # Momentti subsections: parse the section's clause through the shared
            # body sub-ref grammar and keep this section's subsection targets.
            for target in parse_body_provision_tail(f"{section} §:n {body}"):
                if target.section_label != section or target.subsection_num is None:
                    continue
                subsection = target.subsection_num
                key = (
                    source_statute_id,
                    section,
                    subsection,
                    None,
                    expiry.isoformat(),
                    "",
                )
                if key in seen:
                    continue
                seen.add(key)
                overrides.append(
                    TemporaryProvisionExpiryOverride(
                        target_mid=source_statute_id,
                        section=section,
                        subsection=subsection,
                        special=None,
                        expiry=expiry,
                        rule_id="fi_temporary_exact_provision_expiry",
                    )
                )

        # Chapter-scoped sunset clauses share this subject span with section
        # facets (``... 18 §:n 2 momentti, 2 a luku ja 22 §:n ...``).
        # Locate only the chapter-shaped candidate, then let the canonical
        # provision-reference parser prove that it is a chapter target before
        # admitting the typed override.
        for chapter_match in _TEMPORARY_CHAPTER_REF_RE.finditer(subject):
            chapter_targets = parse_body_provision_tail(chapter_match.group(0))
            for target in chapter_targets:
                if not target.chapter:
                    continue
                chapter = _norm_num_token(target.chapter)
                if not chapter:
                    continue
                key = (source_statute_id, "", None, None, expiry.isoformat(), chapter)
                if key in seen:
                    continue
                seen.add(key)
                overrides.append(
                    TemporaryProvisionExpiryOverride(
                        target_mid=source_statute_id,
                        section="",
                        subsection=None,
                        special=None,
                        expiry=expiry,
                        rule_id="fi_temporary_exact_chapter_expiry",
                        chapter=chapter,
                    )
                )

    # lawvm-regex: owning_parser V-expiry §1.11 sentence ANCHOR (subject+datetail split); subject → parse_body_provision_tail, datetail → _extract_expiry_date_from_text — both already delegated, this only locates the clause
    for sunset in _TEMPORARY_EXPIRY_SENTENCE_RE.finditer(text):
        iso_expiry = _extract_expiry_date_from_text(sunset.group("datetail"))
        if not iso_expiry:
            continue
        expiry = dt.date.fromisoformat(iso_expiry)
        _append_subject_overrides(sunset.group("subject"), expiry)
        tail_start = sunset.end()
        tail_end = text.find(".", tail_start)
        if tail_end == -1:
            tail_end = len(text)
        sentence_tail = text[tail_start:tail_end]
        # lawvm-regex: owning_parser bounded same-sentence temporary-provision expiry tail
        for chained in _TEMPORARY_CHAINED_PROVISION_EXPIRY_TAIL_RE.finditer(sentence_tail):
            chained_iso_expiry = _extract_expiry_date_from_text(chained.group("datetail"))
            if not chained_iso_expiry:
                continue
            _append_subject_overrides(
                chained.group("subject"),
                dt.date.fromisoformat(chained_iso_expiry),
            )
    result = tuple(overrides)
    _temporary_provision_expiry_cache[cache_key] = result
    return result


def _whole_section_labels_from_body_ref_text(raw: str) -> set[str]:
    """Return only bare whole-section refs from a Finnish body-reference span."""
    labels: set[str] = set()
    for target in parse_body_provision_tail(raw):
        if (
            target.subsection_num is None
            and target.item_label is None
            and target.subitem_label is None
        ):
            labels.add(target.section_label)
    return labels


def _source_section_direct_subsection_labels(
    tree: "etree._Element",
    section_label: str,
) -> set[int]:
    """Return direct subsection labels present in a source payload section."""
    wanted = _norm_num_token(section_label)
    if not wanted:
        return set()
    for section in tree.findall(".//{*}body//{*}section"):
        if _norm_num_token(_section_label_for_source_ref(section)) != wanted:
            continue
        labels: set[int] = set()
        for index, subsection in enumerate(section.findall("./{*}subsection"), start=1):
            num_el = subsection.find("./{*}num")
            if num_el is None:
                labels.add(index)
                continue
            num_text = _normalize_fi_parse_text(
                etree.tostring(num_el, method="text", encoding="unicode")
            )
            # lawvm-regex: witness_only lexical subsection-number extraction from a single num element
            num_match = re.search(r"\d+", num_text)
            if num_match is not None:
                labels.add(int(num_match.group(0)))
        return labels
    return set()


def _temporary_section_applicability_windows(
    expiry_scan_text: str,
    target_mid: str,
) -> tuple[TemporarySectionApplicabilityWindow, ...]:
    """Return section-scoped applicability windows from entry-into-force text.

    The regex is only a bounded sentence anchor. Provision structure is
    delegated to ``parse_body_provision_tail`` through
    ``_whole_section_labels_from_body_ref_text``.
    """
    scan_casefold = expiry_scan_text.casefold()
    if "välisenä aikana" not in scan_casefold or "sovelletaan" not in scan_casefold:
        return ()
    windows: list[TemporarySectionApplicabilityWindow] = []
    seen: set[tuple[str, frozenset[str], str, str]] = set()
    # lawvm-regex: owning_parser V-expiry applicability-window sentence ANCHOR; subject -> parse_body_provision_tail, dates -> parse_fi_day_month_year
    for match in _TEMPORARY_SECTION_APPLICABILITY_WINDOW_RE.finditer(expiry_scan_text):
        start = parse_fi_day_month_year(
            match.group("startday"),
            match.group("startmonth"),
            match.group("startyear"),
        )
        expiry = parse_fi_day_month_year(
            match.group("endday"),
            match.group("endmonth"),
            match.group("endyear"),
        )
        if start is None or expiry is None:
            continue
        sections = frozenset(_whole_section_labels_from_body_ref_text(match.group("subject")))
        if not sections:
            continue
        key = (target_mid, sections, start.isoformat(), expiry.isoformat())
        if key in seen:
            continue
        seen.add(key)
        windows.append(
            TemporarySectionApplicabilityWindow(
                target_mid=target_mid,
                sections=sections,
                start=start,
                expiry=expiry,
                rule_id="fi_temporary_section_applicability_window",
            )
        )
    return tuple(windows)


def _temporary_section_expiry_overrides(
    tree: "etree._Element",
    source_statute_id: str,
    *,
    raw_text: str | None = None,
) -> tuple[TemporarySectionExpiryOverride, ...]:
    """Return all section-scoped expiry override metadata when present.

    Real compile/replay paths should consume this plural form so multiple scoped
    sunset clauses in one amendment are not truncated.

    Date convention: every returned expiry is the prose-INCLUSIVE last in-force
    day ("ovat voimassa 30 päivään kesäkuuta 2023" = in force THROUGH June 30).
    Stamp sites must convert to the kernel's exclusive ``expires`` cutoff via
    ``expires_on_from_valid_until`` (the ``lakkaa olemasta voimassa, kun tämä
    laki tulee muilta osin voimaan`` branch subtracts one day below to honour
    this contract, because that clause names the first day NOT in force).
    """
    if raw_text is None:
        raw_text = etree.tostring(tree, method="text", encoding="unicode")
    cache_key = (id(tree), source_statute_id, hash(raw_text))
    cached = _temporary_section_expiry_cache.get(cache_key)
    if cached is not None:
        return cached
    raw_text_casefold = raw_text.casefold()
    if not any(anchor in raw_text_casefold for anchor in _TEMPORARY_SECTION_EXPIRY_TEXT_ANCHORS):
        _temporary_section_expiry_cache[cache_key] = ()
        return ()
    full_text = _normalized_tree_text(tree, raw_text)
    full_text_casefold = full_text.casefold()
    overrides: list[TemporarySectionExpiryOverride] = []
    # Multiple surface clauses can contribute disjoint label groups to the
    # same target/scope/date (for example ``... § sekä 91 §:n ...``).  Keep
    # one typed carrier for that semantic scope so the legacy singular API and
    # downstream consumers cannot accidentally observe only the first group.
    merged_index: dict[tuple[str, str | None, dt.date], int] = {}

    def _append_override(
        target_mid: str,
        labels: set[str] | frozenset[str],
        expiry: dt.date,
        *,
        chapter: str | None = None,
    ) -> None:
        if not labels:
            return
        frozen_labels = frozenset(labels)
        normalized_chapter = _norm_num_token(chapter) if chapter else None
        key = (target_mid, normalized_chapter, expiry)
        existing_index = merged_index.get(key)
        if existing_index is not None:
            existing = overrides[existing_index]
            merged_labels = existing.labels | frozen_labels
            if merged_labels != existing.labels:
                overrides[existing_index] = TemporarySectionExpiryOverride(
                    target_mid=existing.target_mid,
                    labels=merged_labels,
                    expiry=existing.expiry,
                    chapter=existing.chapter,
                )
            return
        merged_index[key] = len(overrides)
        overrides.append(
            TemporarySectionExpiryOverride(
                target_mid=target_mid,
                labels=frozen_labels,
                expiry=expiry,
                chapter=normalized_chapter,
            )
        )

    def _append_reference_override(
        target_mid: str,
        raw_reference: str,
        expiry: dt.date,
    ) -> None:
        for chapter, labels in _parse_scoped_section_label_groups(raw_reference):
            _append_override(
                target_mid,
                set(labels),
                expiry,
                chapter=chapter,
            )

    target_mid_from_cited = source_statute_id
    if "voimaantulosäänn" in full_text_casefold:
        # lawvm-regex: owning_parser V-expiry cited-commencement target-id discriminator gated on "voimaantulosäänn"; id parse delegated to _normalize_textual_statute_id, no date/lifecycle minted here
        cited = _TEMPORARY_CITED_COMMENCEMENT_RE.search(full_text)
        if cited:
            norm = _normalize_textual_statute_id(cited.group(1))
            if norm:
                target_mid_from_cited = norm
    expiry_scan_text = (
        full_text
        if target_mid_from_cited != source_statute_id
        else _normalized_entry_into_force_text(tree, full_text)
    )
    expiry_scan_casefold = expiry_scan_text.casefold()

    if "päivään" in expiry_scan_casefold:
        # lawvm-regex: owning_parser V-expiry section-scoped sunset clause LOCATOR; date lexed by shared match_fi_date below, labels by _parse_section_list_labels — anchor only
        for m in _TEMPORARY_SECTION_EXPIRY_RE.finditer(expiry_scan_text):
            span = m.group(0)
            # A coordinated list sharing one date keeps the whole-list path (the
            # anchor's single ``datetail`` is correct for every section). A span
            # carrying more than one ``… voimassa … <date>`` segment means each
            # coordinated section has its OWN date, so the last-date attribution
            # would be wrong; split per date and attribute each date to the
            # sections in its own segment.
            # A span carrying more than one "… voimassa … <date>" segment means each
            # coordinated section has its OWN date; split per date (anchor only — the
            # dates are lexed by match_fi_date, labels by _parse_section_list_labels).
            # lawvm-regex: owning_parser V-expiry multi-date detector — counts voimassa-date segments to decide per-date split; anchor/counter only
            if len(_TEMPORARY_SECTION_EXPIRY_DATE_SEGMENT_RE.findall(span)) > 1:
                # lawvm-regex: owning_parser V-expiry per-date segment locator — splits span into (sections, datetail) per date; anchor only
                for seg in _TEMPORARY_SECTION_EXPIRY_PER_DATE_RE.finditer(span):
                    seg_expiry = match_fi_date(
                        seg.group("datetail"), forms={FiDateForm.ALLATIVE}
                    )
                    if seg_expiry is None:
                        continue
                    sections = _TEMPORARY_SECTION_EXPIRY_SEGMENT_HEAD_RE.sub(
                        "", seg.group("sections")
                    )
                    sections = _TEMPORARY_SECTION_EXPIRY_SEGMENT_CITED_HEAD_RE.sub(
                        "", sections
                    )
                    _append_reference_override(
                        target_mid_from_cited,
                        sections,
                        seg_expiry.value,
                    )
                continue
            expiry_match = match_fi_date(
                m.group("datetail"), forms={FiDateForm.ALLATIVE}
            )
            if expiry_match is None:
                continue
            expiry = expiry_match.value
            _append_reference_override(
                target_mid_from_cited,
                m.group(1),
                expiry,
            )
            if m.group(2):
                _append_reference_override(
                    target_mid_from_cited,
                    m.group(2),
                    expiry,
                )
            tail_start = m.end()
            tail_end = expiry_scan_text.find(".", tail_start)
            if tail_end == -1:
                tail_end = len(expiry_scan_text)
            sentence_tail = expiry_scan_text[tail_start:tail_end]
            # lawvm-regex: owning_parser V-expiry chained-sunset tail after a normal plural "ovat voimassa" head; date via match_fi_date, labels via _parse_section_list_labels; anchor only
            for m_tail in _TEMPORARY_CHAINED_SECTION_EXPIRY_TAIL_RE.finditer(sentence_tail):
                tail_match = match_fi_date(
                    m_tail.group("datetail"), forms={FiDateForm.ALLATIVE}
                )
                if tail_match is None:
                    continue
                _append_reference_override(
                    target_mid_from_cited,
                    m_tail.group("section"),
                    tail_match.value,
                )

        # lawvm-regex: owning_parser bounded temporary added-section expiry recognizer
        for m_added in _TEMPORARY_ADDED_SECTION_EXPIRY_RE.finditer(expiry_scan_text):
            expiry = parse_fi_day_month_year(
                m_added.group(2),
                m_added.group(3),
                m_added.group(4),
            )
            if expiry is None:
                continue
            for chapter, labels in _parse_whole_section_label_groups(
                m_added.group(1)
            ):
                _append_override(
                    target_mid_from_cited,
                    set(labels),
                    expiry,
                    chapter=chapter,
                )

        # Section/subsection-scoped sunset, e.g.
        # "Lain 51 §:n 5 momentti on voimassa 31 päivään joulukuuta 2023."
        # The expiry is still section-scoped for replay stamping: the amendment op
        # target carries the exact subsection/item granularity.
        # lawvm-regex: owning_parser V-expiry subsection-scoped sunset clause LOCATOR; date via shared match_fi_date below — anchor only
        for m in _TEMPORARY_SUBSECTION_EXPIRY_RE.finditer(expiry_scan_text):
            expiry_match = match_fi_date(
                m.group("datetail"), forms={FiDateForm.ALLATIVE}
            )
            if expiry_match is None:
                continue
            expiry = expiry_match.value
            # Single owning section -> {N}; mixed multi-provision clause -> nothing
            # (subsection scopes owned by the provision path; any genuine whole
            # sections are taken by the dedicated whole-section anchor above).
            _append_override(
                target_mid_from_cited,
                _subsection_clause_section_labels(m.group(1)),
                expiry,
            )

        # Chained same-sentence temporary sunset where only the first section repeats
        # "on voimassa", e.g.:
        #   "Lain 90 a § on voimassa 31 päivään heinäkuuta 2020 ja 99 a § 31 päivään
        #    toukokuuta 2021."
        # lawvm-regex: owning_parser V-expiry chained-sunset head clause LOCATOR; date via shared match_fi_date below — chain-split anchor only
        for m_chain in _TEMPORARY_CHAINED_SECTION_EXPIRY_RE.finditer(expiry_scan_text):
            first_match = match_fi_date(
                m_chain.group("datetail"), forms={FiDateForm.ALLATIVE}
            )
            if first_match is not None:
                _append_reference_override(
                    target_mid_from_cited,
                    m_chain.group("section"),
                    first_match.value,
                )
            tail = m_chain.group("chain")
            # lawvm-regex: owning_parser V-expiry chained-sunset tail clause LOCATOR; date via shared match_fi_date below — anchor only
            for m_tail in _TEMPORARY_CHAINED_SECTION_EXPIRY_TAIL_RE.finditer(tail):
                tail_match = match_fi_date(
                    m_tail.group("datetail"), forms={FiDateForm.ALLATIVE}
                )
                if tail_match is None:
                    continue
                _append_reference_override(
                    target_mid_from_cited,
                    m_tail.group("section"),
                    tail_match.value,
                )

    for window in _temporary_section_applicability_windows(
        expiry_scan_text,
        target_mid_from_cited,
    ):
        _append_override(window.target_mid, set(window.sections), window.expiry)

    if "vuoden" in expiry_scan_casefold and "loppuun" in expiry_scan_casefold:
        # lawvm-regex: owning_parser V-expiry section year-end (vuoden YYYY loppuun) sunset LOCATOR; year-end arm lexed by shared match_fi_date below — anchor only
        for m_yend in _TEMPORARY_SECTION_YEAR_END_EXPIRY_RE.finditer(expiry_scan_text):
            yend_match = match_fi_date(
                m_yend.group("datetail"), forms={FiDateForm.YEAR_END}
            )
            if yend_match is None:
                continue
            expiry = yend_match.value
            _append_reference_override(
                target_mid_from_cited,
                m_yend.group(1),
                expiry,
            )

        # lawvm-regex: owning_parser V-expiry subsection year-end sunset LOCATOR; year-end arm via shared match_fi_date below — anchor only
        for m_yend_moment in _TEMPORARY_SUBSECTION_YEAR_END_EXPIRY_RE.finditer(expiry_scan_text):
            yend_match = match_fi_date(
                m_yend_moment.group("datetail"), forms={FiDateForm.YEAR_END}
            )
            if yend_match is None:
                continue
            expiry = yend_match.value
            # Subsection-scoped year-end sunset: same single-owning-section /
            # mixed-clause discipline as the päivään subsection path above.
            _append_override(
                target_mid_from_cited,
                _subsection_clause_section_labels(m_yend_moment.group(1)),
                expiry,
            )

    if "lakkaa" in expiry_scan_casefold and "muilta osin" in expiry_scan_casefold:
        # lawvm-regex: owning_parser V-expiry cessation (lakkaa … muilta osin) SCOPE LOCATOR; date comes from the typed _amendment_effective_date(tree), labels from _parse_section_list_labels — no date lexed from raw text here
        for m_lakkaa in _TEMPORARY_SECTION_CESSATION_RE.finditer(expiry_scan_text):
            cessation_date = _amendment_effective_date(tree)
            if cessation_date is None:
                continue
            # "lakkaa olemasta voimassa, kun tämä laki tulee muilta osin voimaan":
            # the section ceases to be in force ON the act's effective date, so that
            # date is the first day NOT in force (an exclusive cutoff). The override
            # contract carries the INCLUSIVE last in-force day, so subtract one day;
            # the stamp-site conversion (+1) then restores the cessation date.
            expiry = cessation_date - dt.timedelta(days=1)
            _append_reference_override(
                source_statute_id,
                m_lakkaa.group(1),
                expiry,
            )

    if target_mid_from_cited == source_statute_id:
        whole_section_labels = {
            label
            for override in overrides
            for label in override.labels
        }
        by_section: dict[str, dict[int, dt.date]] = {}
        for override in _temporary_provision_expiry_overrides(
            tree,
            source_statute_id,
            raw_text=raw_text,
        ):
            if override.subsection is None or override.special is not None:
                continue
            by_section.setdefault(override.section, {})[override.subsection] = override.expiry
        for section, subsection_expiries in by_section.items():
            if section in whole_section_labels:
                continue
            if re.fullmatch(r"\d+[a-zäöå]+", section) is None:
                continue
            source_subsections = _source_section_direct_subsection_labels(tree, section)
            if source_subsections and source_subsections <= set(subsection_expiries):
                _append_override(
                    source_statute_id,
                    {section},
                    max(subsection_expiries[sub] for sub in source_subsections),
                )

    title_el = tree.find(".//{*}docTitle")
    title_text = (
        _normalize_fi_parse_text(etree.tostring(title_el, method="text", encoding="unicode"))
        if title_el is not None
        else ""
    )
    if title_text and "väliaikaisesta muuttamisesta" in title_text.casefold():
        expiry = _amendment_expiry_date(tree)
        if expiry is not None:
            title_labels: set[str] = set()
            # Match the full "N [, M]* [ja|sekä] M §:n väliaikaisesta muuttamisesta"
            # pattern to capture all section labels, including leading ones in
            # "6 ja 12 §:n väliaikaisesta muuttamisesta" style titles.
            # lawvm-regex: owning_parser V-expiry title-scoped "väliaikaisesta muuttamisesta" clause LOCATOR over the docTitle
            for match in _TEMPORARY_TITLE_SCOPED_SECTION_RE.finditer(title_text):
                # Extract individual section labels: digit(s) + optional single
                # letter that is not the start of "ja"/"sekä" (handled by (?![a-z])).
                # lawvm-regex: owning_parser section-label tokenizer inside the matched title clause; lexer-shaped
                for sec_str in _TEMPORARY_TITLE_SECTION_LABEL_RE.findall(match.group(1)):
                    title_labels.add(_norm_num_token(sec_str.strip()))
            title_labels.discard("")
            _append_override(source_statute_id, title_labels, expiry)

    result = tuple(overrides)
    _temporary_section_expiry_cache[cache_key] = result
    return result


def _temporary_section_expiry_override(
    tree: "etree._Element",
    source_statute_id: str,
) -> TemporarySectionExpiryOverride | None:
    """Return section-scoped expiry override metadata when present.

    Covers both:
    - direct temporary section clauses in the amendment itself
    - later acts that amend a prior amendment act's voimaantulosäännös

    The section list may contain en-dash ranges (e.g. ``16 a–16 g``), NBSP
    characters inside section numbers, and ``sekä`` as a list separator.  The
    regex captures everything between the statute-type word and the final
    ``§ ovat/on voimassa`` anchor, and also handles section-selective
    ``lakkaa olemasta voimassa`` clauses used by temporary amendments.
    Also covers mixed title shapes where the amendment's own voimaantulo uses a
    whole-act sunset but the title explicitly scopes temporariness to only some
    targets, for example ``25 §:n muuttamisesta ja 51 §:n väliaikaisesta
    muuttamisesta``.
    """
    overrides = _temporary_section_expiry_overrides(tree, source_statute_id)
    return overrides[0] if overrides else None


FI_SCOPED_COMMENCEMENT_SCOPE_RULE_ID = "fi.metadata.scoped_commencement_scope.v1"
"""Rule id carried by every refused scoped-commencement sentence."""

ScopedCommencementRefusalReason = Literal[
    "scoped_commencement_source_boundary_unproved",
    "scoped_commencement_payload_boundary_unproved",
    "scoped_commencement_date_unparsed",
    "scoped_commencement_clause_unparsed",
    "scoped_commencement_subject_unparsed",
    "scoped_commencement_tail_unparsed",
    "section_range_not_fully_parsed",
    "section_range_lettered_members_unenumerated",
    "section_commencement_dates_conflict",
    "chapter_commencement_dates_conflict",
    "chapter_section_commencement_overlap_unresolved",
]


@dataclass(frozen=True, slots=True)
class SectionCommencementOverride:
    """Whole-section targets that one scoped-commencement sentence defers."""

    target_statute: str
    chapter_sections: tuple[tuple[str | None, frozenset[str]], ...]
    effective_date: dt.date

    def chapter_section_map(self) -> dict[str | None, set[str]]:
        return {chapter: set(sections) for chapter, sections in self.chapter_sections}


@dataclass(frozen=True, slots=True)
class ChapterCommencementOverride:
    """Fixed commencement of the chapters named by one owned source clause."""

    target_statute: str
    chapter_labels: frozenset[str]
    effective_date: dt.date
    source_clause: str
    source_locator: str


@dataclass(frozen=True, slots=True)
class ScopedCommencementRefusal:
    """A scoped-commencement sentence whose scope is not honoured."""

    reason_code: ScopedCommencementRefusalReason
    clause_text: str
    rule_id: str = FI_SCOPED_COMMENCEMENT_SCOPE_RULE_ID


@dataclass(frozen=True, slots=True)
class ScopedCommencementOverrides:
    """Every scoped-commencement sentence of one act, honoured or refused.

    Each honoured sentence carries its chapter, section or exact-address
    scope. A refused sentence contributes no override.
    """

    chapters: tuple[ChapterCommencementOverride, ...] = ()
    sections: tuple[SectionCommencementOverride, ...] = ()
    exact_addresses: tuple[ExactAddressCommencementOverride, ...] = ()
    refusals: tuple[ScopedCommencementRefusal, ...] = ()
    source_unit: "EnactedScopedCommencementUnit | None" = None


@dataclass(frozen=True, slots=True)
class EnactedScopedCommencementUnit:
    """An enacted XML unit that owns the commencement text."""

    text: str
    source_locator: str
    payload_section: str | None = None
    has_quoted_content: bool = False
    rule_id: str = "fi.metadata.enacted_scoped_commencement_source.v1"


def _untagged_enacted_scoped_commencement_unit(
    tree: "etree._Element",
) -> EnactedScopedCommencementUnit | None:
    """Select a bounded trailer separated from the numbered payload."""
    namespace = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
    if tree.tag != f"{{{namespace}}}akomaNtoso":
        return None
    wrappers = tree.findall(
        './akn:act[@name="main"][@contains="originalVersion"]/akn:body/'
        'akn:hcontainer[@name="statuteProvisionsWrapper"]',
        namespaces={"akn": namespace},
    )
    if len(wrappers) != 1:
        return None
    formula = get_johtolause_from_tree(tree)
    if not finlex_formula_has_operative_cue(formula) or "voimaantulo" in formula.casefold():
        return None
    wrapper = wrappers[0]
    members = list(wrapper)
    separators = [
        index for index, node in enumerate(members)
        if node.tag == f"{{{namespace}}}hcontainer"
        and dict(node.attrib) == {"name": "horizontalRule"}
        and not len(node) and not (node.text or "").strip()
    ]
    if len(separators) == 1 and 0 < separators[0] < len(members) - 1:
        index = separators[0]
        if _section_label_for_source_ref(members[index - 1]):
            trailer = members[index + 1:]
            paragraphs = tuple(_unnumbered_plain_subsection_text(node) for node in trailer)
            if all(paragraphs) and _starts_with_own_fixed_commencement(paragraphs[0]):
                text = " ".join(paragraphs)
                if _scoped_commencement_guard(text):
                    return EnactedScopedCommencementUnit(
                        text=text, source_locator=tree.getroottree().getelementpath(trailer[0]),
                    )
        return None
    if separators or not members:
        return None
    final = members[-1]
    heading = final.findtext("./{*}heading") or ""
    if (
        final.tag != f"{{{namespace}}}section"
        or not _section_label_for_source_ref(final)
        or len(final) < 4
        or not heading.strip()
        or "voimaantulo" in heading.casefold()
        or "siirtymäsäännö" in heading.casefold()
        or final[-2].tag != f"{{{namespace}}}subsection"
        or final[-2].find("./{*}paragraph/{*}num") is None
    ):
        return None
    substantive = _WHITESPACE_RE.sub(
        " ", etree.tostring(final[-2], method="text", encoding="unicode")
    ).strip()
    paragraph = _unnumbered_plain_subsection_text(final[-1])
    if not substantive.endswith(".") or not _starts_with_own_fixed_commencement(paragraph):
        return None
    remainder = paragraph.partition(".")[2].strip()
    # The final numbered provision carries a separate unnumbered paragraph
    # with the enactment's fixed date followed only by scoped date sentences.
    # Keep prose outside that closed construction in the undecided population.
    if not remainder or tuple(
        row.text for row in _scoped_commencement_sentence_candidates(remainder)
    ) != tuple(sentence.strip() for sentence in _COMMENCEMENT_SENTENCE_BOUNDARY_RE.split(remainder)):
        return None
    locator = tree.getroottree().getelementpath(final[-1])
    return EnactedScopedCommencementUnit(
        text=paragraph, source_locator=locator,
        payload_section=_norm_num_token(_section_label_for_source_ref(final)),
    )


def _unnumbered_plain_subsection_text(node: "etree._Element") -> str:
    if not isinstance(node.tag, str):
        return ""
    namespace = etree.QName(node).namespace
    if node.tag != f"{{{namespace}}}subsection" or node.attrib or len(node) != 1:
        return ""
    content = node[0]
    if content.tag != f"{{{namespace}}}content" or content.attrib or len(content) != 1:
        return ""
    paragraph = content[0]
    if paragraph.tag != f"{{{namespace}}}p" or paragraph.attrib or len(paragraph):
        return ""
    return _WHITESPACE_RE.sub(" ", _normalize_fi_parse_text(paragraph.text or "")).strip()


def _starts_with_own_fixed_commencement(text: str) -> bool:
    first, stop, _ = text.partition(".")
    # lawvm-regex: owning_parser locate the complete law-wide date clause.
    return bool(
        stop and _EFFECTIVE_DATE_RE.fullmatch(first)
        and match_fi_date(first, forms={FiDateForm.ESSIVE}) is not None
    )


def _tagged_commencement_units(tree: "etree._Element") -> tuple[EnactedScopedCommencementUnit, ...]:
    """Read entry-into-force units directly owned by the act body."""
    namespace = etree.QName(tree).namespace
    prefix = f"{{{namespace}}}" if namespace else ""
    if tree.tag == f"{prefix}akomaNtoso":
        owners = tree.findall(f'./{prefix}act[@name="main"]')
        if len(owners) != 1:
            return ()
        owner = owners[0]
    elif tree.tag == f"{prefix}act":
        owner = tree
    else:
        return ()
    paragraph_tag = f"{prefix}p"
    quote_tags = {f"{prefix}quotedStructure", f"{prefix}quotedText"}
    units: list[EnactedScopedCommencementUnit] = []
    for unit in owner.iterfind(f'./{prefix}body/{prefix}hcontainer[@name="entryIntoForce"]'):
        text: list[str] = []
        has_quoted_content = False
        # Preserve inline wording and tails. Space between adjacent paragraphs
        # marks their boundary without closing a predicate followed by a list.
        for event, node in etree.iterwalk(unit, events=("start", "end", "comment", "pi")):
            if event == "start":
                if node.tag == paragraph_tag:
                    text.append(" ")
                has_quoted_content |= node.tag in quote_tags
                text.append(node.text or "")
            elif node is not unit:
                if node.tag == paragraph_tag:
                    text.append(" ")
                text.append(node.tail or "")
        units.append(EnactedScopedCommencementUnit(
            text=_normalize_fi_parse_text("".join(text)),
            source_locator=tree.getroottree().getelementpath(unit),
            has_quoted_content=has_quoted_content,
        ))
    return tuple(units)


def _scoped_commencement_effective_overrides(
    tree: "etree._Element",
    source_statute_id: str,
) -> ScopedCommencementOverrides:
    """Return the scoped commencement overrides of one act's voimaantulo text.

    Read each scoped sentence in the owned source unit. Sections and exact
    descendant addresses use the shared provision-reference grammar. Chapter
    sentences use the same date relation and the chapter arm of that grammar.
    An unsupported date, incomplete subject or conflicting date is retained
    with its clause and withholds the source attempt at preflight.
    """
    units = _tagged_commencement_units(tree)
    source_unit = None
    if not units:
        source_unit = _untagged_enacted_scoped_commencement_unit(tree)
        if source_unit is None:
            text = _normalized_tree_text(tree)
            if not _scoped_commencement_guard(text):
                return ScopedCommencementOverrides()
            return ScopedCommencementOverrides(refusals=tuple(
                ScopedCommencementRefusal("scoped_commencement_source_boundary_unproved", row.text[:400])
                for row in _scoped_commencement_sentence_candidates(text, marked_only=True)
            ))
        units = (source_unit,)
    clauses = (
        (unit, row)
        for unit in units
        for row in _scoped_commencement_sentence_candidates(unit.text)
    )
    honoured: list[_HonouredScopedCommencement] = []
    refusals: list[ScopedCommencementRefusal] = []
    previous_bound_unit: EnactedScopedCommencementUnit | None = None
    previous_bound_clause = ""
    for unit, row in clauses:
        sentence = row.text
        clause_text = sentence.removesuffix(".")[:400]
        anaphoric = sentence.casefold().startswith("sen ")
        unbound_anaphora = anaphoric and not (
            row.follows_own_commencement_inline
            or (unit is previous_bound_unit and row.previous_text == previous_bound_clause)
            or _proves_own_commencement_antecedent(row.previous_text)
        )
        if unit.has_quoted_content or unbound_anaphora:
            refusals.append(ScopedCommencementRefusal(
                "scoped_commencement_source_boundary_unproved", clause_text,
            ))
            continue
        if "§" not in sentence:
            chapter_claim = _read_chapter_commencement_sentence(sentence)
            if chapter_claim is None:
                refusals.append(ScopedCommencementRefusal("scoped_commencement_clause_unparsed", clause_text))
            else:
                chapters, effective = chapter_claim
                honoured.append(_HonouredScopedCommencement(
                    clause_text=clause_text,
                    chapter=ChapterCommencementOverride(
                        target_statute=source_statute_id,
                        chapter_labels=chapters,
                        effective_date=effective,
                        source_clause=clause_text,
                        source_locator=unit.source_locator,
                    ),
                ))
                previous_bound_unit = unit
                previous_bound_clause = row.source_text
            continue
        # lawvm-regex: owning_parser — anchor at the complete sentence’s subject.
        match = _SCOPED_COMMENCEMENT_RE.match(sentence)
        if match is None:
            reason = (
                "scoped_commencement_date_unparsed"
                if _has_marked_scoped_commencement_verb(sentence.casefold())
                else "scoped_commencement_clause_unparsed"
            )
            refusals.append(ScopedCommencementRefusal(reason, clause_text))
            continue
        subject = match.group(1).strip()
        tail = sentence[match.end():].removesuffix(".").strip()
        parsed_subject = parse_body_provision_tail_spanned(subject)
        subject_closed = _scoped_commencement_subject_is_closed(subject, parsed_subject)
        if anaphoric and not tail and subject_closed:
            # A parsed same-act subject can remain an antecedent even when
            # its mix of actions has no single temporal rewrite.
            previous_bound_unit = unit
            previous_bound_clause = row.source_text
        if "kumoami" in subject.casefold() and not _has_marked_scoped_commencement_verb(sentence.casefold()):
            # The existing exact-address carrier does not distinguish a
            # repeal from another write to the same address.
            refusals.append(ScopedCommencementRefusal("scoped_commencement_subject_unparsed", clause_text))
            continue
        chapter_section_map, refusal_reason = _scoped_commencement_whole_sections(
            subject, tree
        )
        exact_row = _section_subsection_commencement_effective_override_from_match(
            match,
            source_statute_id,
        )
        effective = parse_fi_day_month_year(
            match.group(2), match.group(3), match.group(4)
        )
        if refusal_reason is None and tail.strip():
            refusal_reason = "scoped_commencement_tail_unparsed"
        if refusal_reason is None and effective is None:
            refusal_reason = "scoped_commencement_date_unparsed"
        if refusal_reason is None and (
            not subject_closed
            or not _scoped_commencement_subject_covered(parsed_subject, chapter_section_map, exact_row)
        ):
            refusal_reason = "scoped_commencement_subject_unparsed"
        if refusal_reason is not None:
            refusals.append(
                ScopedCommencementRefusal(
                    reason_code=refusal_reason,
                    clause_text=clause_text,
                )
            )
            continue
        if effective is None or (not chapter_section_map and exact_row is None):
            continue
        honoured.append(
            _HonouredScopedCommencement(
                clause_text=clause_text,
                sections=(
                    SectionCommencementOverride(
                        target_statute=source_statute_id,
                        chapter_sections=tuple(
                            (chapter, frozenset(labels))
                            for chapter, labels in chapter_section_map.items()
                        ),
                        effective_date=effective,
                    )
                    if chapter_section_map
                    else None
                ),
                exact_addresses=exact_row,
            )
        )
        previous_bound_unit = unit
        previous_bound_clause = row.source_text

    conflicts: dict[int, ScopedCommencementRefusalReason] = {}
    for (i, left), (j, right) in combinations(enumerate(honoured), 2):
        reason = _scoped_commencement_conflict(left, right)
        if reason is not None:
            conflicts.setdefault(i, reason)
            conflicts.setdefault(j, reason)
    refusals.extend(
        ScopedCommencementRefusal(conflicts[index], sentence.clause_text)
        for index, sentence in enumerate(honoured) if index in conflicts
    )
    kept = tuple(sentence for index, sentence in enumerate(honoured) if index not in conflicts)
    chapter_overrides: list[ChapterCommencementOverride] = []
    seen_chapters: set[str] = set()
    for sentence in kept:
        if (chapter := sentence.chapter) is None:
            continue
        new_labels = chapter.chapter_labels - seen_chapters
        if new_labels:
            chapter_overrides.append(replace(chapter, chapter_labels=new_labels))
            seen_chapters.update(new_labels)
    if source_unit is not None and source_unit.payload_section is not None and (
        not kept or chapter_overrides or any(
            label == source_unit.payload_section
            for sentence in kept for address in sentence.addresses
            for kind, label in address.path if kind == "section"
        )
    ):
        refusals.append(ScopedCommencementRefusal(
            "scoped_commencement_payload_boundary_unproved", source_unit.text[:400],
        ))
    return ScopedCommencementOverrides(
        chapters=tuple(chapter_overrides),
        sections=tuple(s.sections for s in kept if s.sections is not None),
        exact_addresses=tuple(
            s.exact_addresses for s in kept if s.exact_addresses is not None
        ),
        refusals=tuple(refusals),
        source_unit=source_unit,
    )


@dataclass(frozen=True, slots=True)
class _HonouredScopedCommencement:
    """One accepted sentence and the structural scopes it names."""

    clause_text: str
    sections: SectionCommencementOverride | None = None
    exact_addresses: ExactAddressCommencementOverride | None = None
    chapter: ChapterCommencementOverride | None = None

    @property
    def addresses(self) -> tuple[LegalAddress, ...]:
        if self.chapter is not None:
            return tuple(
                LegalAddress(path=(("chapter", label),))
                for label in sorted(self.chapter.chapter_labels)
            )
        sections = self.sections.chapter_section_map() if self.sections is not None else {}
        exact = self.exact_addresses.addresses if self.exact_addresses is not None else ()
        return (*_whole_commencement_addresses(sections), *exact)

    @property
    def effective_date(self) -> dt.date:
        if self.chapter is not None:
            return self.chapter.effective_date
        if self.sections is not None:
            return self.sections.effective_date
        assert self.exact_addresses is not None
        return self.exact_addresses.effective_date


def _scoped_commencement_conflict(
    left: _HonouredScopedCommencement, right: _HonouredScopedCommencement,
) -> ScopedCommencementRefusalReason | None:
    same_date = left.effective_date == right.effective_date
    different_levels = (left.chapter is None) != (right.chapter is None)
    if (same_date and not different_levels) or not any(
        _commencement_addresses_overlap(a, b) for a, b in product(left.addresses, right.addresses)
    ):
        return None
    if different_levels:
        # Whole-chapter and narrower rewrites must not assign the same
        # operation to two temporal groups, even when the dates coincide.
        return "chapter_section_commencement_overlap_unresolved"
    if left.chapter is not None:
        return "chapter_commencement_dates_conflict"
    return "section_commencement_dates_conflict"


def _commencement_addresses_overlap(left: LegalAddress, right: LegalAddress) -> bool:
    left_path, right_path = left.path, right.path
    if len(left_path) == 1 and left_path[0][0] == "chapter":
        # A section without a chapter coordinate cannot prove disjointness.
        return right_path[0][0] != "chapter" or left_path[0] == right_path[0]
    if len(right_path) == 1 and right_path[0][0] == "chapter":
        return left_path[0][0] != "chapter" or right_path[0] == left_path[0]
    if left_path[0][0] == "chapter" and right_path[0][0] != "chapter":
        left_path = left_path[1:]
    elif right_path[0][0] == "chapter" and left_path[0][0] != "chapter":
        right_path = right_path[1:]
    shared = min(len(left_path), len(right_path))
    return (
        left_path[:shared] == right_path[:shared]
        and (left.special is right.special or left.special is None or right.special is None)
    )


def _scoped_commencement_subject_is_closed(subject: str, parsed: BodyTailParse) -> bool:
    return bool(parsed.targets) and subject[len(parsed.consumed_text):].strip() in {"", "kumoaminen"}


def _scoped_commencement_subject_covered(
    parsed: BodyTailParse,
    whole_sections: dict[str | None, set[str]],
    exact: ExactAddressCommencementOverride | None,
) -> bool:
    source_paths = {_commencement_address_from_body_target(target) for target in parsed.targets}
    covered = set(exact.addresses) if exact is not None else set()
    covered.update(_whole_commencement_addresses(whole_sections))
    return bool(covered) and source_paths == covered


def _whole_commencement_addresses(whole_sections: dict[str | None, set[str]]) -> tuple[LegalAddress, ...]:
    addresses: list[LegalAddress] = []
    for chapter, sections in whole_sections.items():
        prefix = (("chapter", chapter),) if chapter is not None else ()
        addresses.extend(LegalAddress(path=(*prefix, ("section", section))) for section in sorted(sections))
    return tuple(addresses)


def _has_marked_scoped_commencement_verb(folded: str) -> bool:
    return "tulee kuitenkin voimaan" in folded or "tulevat kuitenkin voimaan" in folded


def _is_scoped_commencement_candidate(sentence: str) -> bool:
    folded = sentence.casefold()
    if "§" in sentence and _has_marked_scoped_commencement_verb(folded):
        return True
    for match in _SCOPED_COMMENCEMENT_PREDICATE_RE.finditer(sentence):
        if "§" in match[0] or _LABELED_COMMENCEMENT_UNIT_RE.search(match[0]):
            return True
        before = folded[:match.start()].rstrip()
        after = folded[match.end():].lstrip()
        _head, section, context = before.rpartition("§")
        if not section and (unit := _LABELED_COMMENCEMENT_UNIT_RE.search(before)):
            section = unit[0]
            context = before[unit.end():]
            if context == "," and section.endswith(("kohdan", "luvun", "momentin", "osan", "liitteen")):
                # A closing genitive citation in an interrupted whole-act
                # subject does not make the cited unit its own subject.
                continue
        earlier, condition, _ = before.rpartition(", kun ")
        if (
            section
            and (not before.endswith((" laki", " asetus", " päätös")) or " osalta " in context)
            and not (before.startswith("tämä laki, jolla kumotaan ") and before.endswith("§,"))
            and not (
                "minkä jälkeen " in before and after.startswith(("sellaisena", "sellaisina"))
            )
            and _COMMENCEMENT_CITED_EFFECT_RE.search(context) is None
            and not (
                condition and earlier.endswith(("kumoutuu samana päivänä", "lakkaa olemasta voimassa"))
            )
        ):
            return True
    if instrument := _SCOPED_COMMENCEMENT_INSTRUMENT_RE.search(sentence):
        if not folded[:instrument.start()].rstrip().endswith(("tämän lain", "tämän asetuksen", "tämän päätöksen")):
            return True
    marker = folded.find("§")
    if folded.startswith(("tämä laki", "tämä asetus", "tämä päätös")):
        return False
    if marker < 0:
        unit = _LABELED_COMMENCEMENT_UNIT_RE.search(sentence)
        if unit is None:
            return False
        marker = unit.start()
    relation = _ELIDED_COMMENCEMENT_RELATION_RE.search(sentence, marker)
    if relation is None:
        return False
    subject = folded[:relation.start()]
    for prefix in ("tämän lain ", "tämän asetuksen ", "lain ", "asetuksen ", "päätöksen ", "sen "):
        subject = subject.removeprefix(prefix)
    parsed = parse_body_provision_tail_spanned(subject)
    if parsed.targets and parsed.consumed_text == subject:
        return True
    return "§" not in subject and _LABELED_COMMENCEMENT_UNIT_RE.fullmatch(subject) is not None


_OWN_SCOPED_COMMENCEMENT_PREFIXES = (
    "Tämän lain ", "Tämän asetuksen ", "Tämän päätöksen ",
    "Lain ", "Asetuksen ", "Päätöksen ", "Sen ",
)


def _following_scoped_commencement_sentence(text: str) -> str:
    """Separate a new own-law sentence joined to the complete law-wide date."""
    # lawvm-regex: owning_parser — a dated whole-act clause is the left boundary.
    head = _EFFECTIVE_DATE_RE.match(text)
    if head is None or match_fi_date(head[0]) is None:
        return text
    suffix = text[head.end():]
    if not suffix.startswith((".", " ")):
        return text
    following = suffix.removeprefix(".").lstrip()
    return following if following.startswith(_OWN_SCOPED_COMMENCEMENT_PREFIXES) else text


@dataclass(frozen=True, slots=True)
class _ScopedCommencementSentence:
    text: str
    source_text: str
    previous_text: str
    follows_own_commencement_inline: bool


def _proves_own_commencement_antecedent(sentence: str) -> bool:
    """Identify an immediately preceding, explicitly self-referential commencement."""
    cue = recognize_commencement_cue(sentence)
    if cue is None or cue.scope is not MetaClauseScope.LAW_WIDE or cue.char_start != 0:
        return False
    # The date is not used here. Its closed surface shows that no competing
    # instrument was introduced by the antecedent sentence.
    clause = sentence.removesuffix(".")
    # lawvm-regex: owning_parser validate one complete decree-set commencement.
    if _DECREE_SET_COMMENCEMENT_RE.fullmatch(clause):
        return True
    # Older sources can put the essive marker before the date.
    tail = clause[cue.char_end:].strip().casefold()
    words = tail.split()
    if len(words) == 4 and words[0] == "päivänä":
        return parse_fi_day_month_year(words[1], words[2], words[3]) is not None
    # lawvm-regex: owning_parser bind the dated, explicitly own-law commencement.
    head = _EFFECTIVE_DATE_RE.match(clause)
    if head is None or match_fi_date(head[0]) is None:
        return False
    suffix = clause[head.end():].strip().casefold()
    if not suffix:
        return True
    for prefix in ("ja on voimassa ", "ja se on voimassa "):
        if suffix.startswith(prefix):
            expiry = suffix.removeprefix(prefix)
            expiry_date = match_fi_date(expiry, forms={FiDateForm.ALLATIVE, FiDateForm.YEAR_END})
            return expiry_date is not None and expiry_date.start == 0 and expiry_date.end == len(expiry)
    return _owns_coordinated_application(suffix)


def _owns_coordinated_application(suffix: str) -> bool:
    """Close a self-application clause about aid granted or reviewed from the date."""
    prefix = "ja sitä sovelletaan siitä ja myöhäisemmästä ajankohdasta "
    if not suffix.startswith(prefix):
        return False
    qualifiers, separator, subject = suffix[len(prefix):].rpartition(" ")
    if not separator or subject != "tukeen":
        return False
    words = qualifiers.split()
    actions = {"myönnettävään", "tarkistettavaan"}
    return (
        len(words) == 1 and words[0] in actions
        or len(words) == 3
        and words[0] in actions and words[1] in {"ja", "tai"} and words[2] in actions
    )


def _scoped_commencement_sentence_candidates(
    text: str, *, marked_only: bool = False,
) -> tuple[_ScopedCommencementSentence, ...]:
    """Inventory scoped commencement with its physical sentence context."""
    if "§" not in text and (marked_only or _LABELED_COMMENCEMENT_UNIT_RE.search(text) is None):
        return ()
    candidates: list[_ScopedCommencementSentence] = []
    previous = ""
    for sentence in _COMMENCEMENT_SENTENCE_BOUNDARY_RE.split(text):
        normalized = _WHITESPACE_RE.sub(" ", sentence).strip()
        if not normalized:
            continue
        if "§" in normalized or (not marked_only and _LABELED_COMMENCEMENT_UNIT_RE.search(normalized) is not None):
            if marked_only:
                scoped = normalized
                interested = _has_marked_scoped_commencement_verb(normalized.casefold())
            else:
                scoped = _following_scoped_commencement_sentence(normalized)
                interested = _is_scoped_commencement_candidate(scoped)
            if interested:
                candidates.append(_ScopedCommencementSentence(
                    text=scoped, source_text=normalized, previous_text=previous,
                    follows_own_commencement_inline=scoped != normalized,
                ))
        previous = normalized
    return tuple(candidates)


def _scoped_commencement_whole_sections(
    refs_text: str,
    tree: "etree._Element",
) -> tuple[dict[str | None, set[str]], ScopedCommencementRefusalReason | None]:
    """Whole-section labels named by one scoped-commencement subject.

    A Finnish whole-section enumeration shares one terminal § sign:
    "51 a ja 51 b §" defers BOTH 51 a and 51 b, not just the label adjacent
    to the sign.  Subsection-scoped refs ("2 §:n 1 momentti") stay excluded
    via the §-colon lookahead.  A chain with a range ("27 a–27 c §",
    "15–18 §") is expanded by the shared provision-reference parser; it is
    refused when that parser does not consume the whole chain, or when the
    act's own body has a lettered section inside a numeric range that the
    expansion does not list (``9–13 §`` with a ``10 a §`` in the body).
    """
    chapter_section_map: dict[str | None, set[str]] = {}
    # lawvm-regex: owning_parser C-commence §-terminated section-chain recognizer over the located refs text; structural label extraction, no op
    for ref in re.finditer(
        r'(?:(?P<chapter>\d+\s*[a-z]?)\s+luvun\s+)?'
        r'(?P<sections>\d+\s*[a-z]?(?:(?:\s*(?:,|ja|sekä)\s+|\s{0,3}[–—-]\s{0,3})\d+\s*[a-z]?)*)\s*§'
        r'(?!\s*:)',
        refs_text,
        flags=re.IGNORECASE,
    ):
        chapter_raw = ref.group("chapter")
        sections_raw = ref.group("sections")
        if not sections_raw:
            continue
        chapter = re.sub(r'\s+', '', chapter_raw).lower() if chapter_raw else None
        if any(dash in sections_raw for dash in "–—-"):
            labels, refusal_reason = _expanded_commencement_section_range(
                sections_raw, tree
            )
            if refusal_reason is not None:
                return {}, refusal_reason
            chapter_section_map.setdefault(chapter, set()).update(labels)
            continue
        # lawvm-regex: owning_parser section-label tokenizer inside the matched section-chain; lexer-shaped
        for label_match in re.finditer(
            r'\d+(?:\s*[a-z](?![a-zåäö]))?', sections_raw, flags=re.IGNORECASE
        ):
            section = re.sub(r'\s+', '', label_match.group(0)).lower()
            if not section:
                continue
            chapter_section_map.setdefault(chapter, set()).add(section)
    return chapter_section_map, None


def _expanded_commencement_section_range(
    sections_raw: str,
    tree: "etree._Element",
) -> tuple[frozenset[str], ScopedCommencementRefusalReason | None]:
    """Expand one §-terminated chain that contains a range, or refuse it."""
    chain_text = f"{_WHITESPACE_RE.sub(' ', sections_raw).strip()} §"
    parsed = parse_body_provision_tail_spanned(chain_text)
    if (
        _WHITESPACE_RE.sub(" ", parsed.consumed_text).strip() != chain_text
        or not parsed.targets
        or any(
            not target.section_label
            or target.subsection_num is not None
            or target.item_label is not None
            or target.subitem_label is not None
            or target.facet is not None
            for target in parsed.targets
        )
    ):
        return frozenset(), "section_range_not_fully_parsed"
    labels = frozenset(target.section_label.lower() for target in parsed.targets)
    if parsed.numeric_section_intervals:
        body_labels = {
            _WHITESPACE_RE.sub("", _section_label_for_source_ref(section)).lower()
            for section in tree.iterfind(".//{*}body//{*}section")
        }
        for interval in parsed.numeric_section_intervals:
            for label in body_labels - labels:
                number = label.rstrip("abcdefghijklmnopqrstuvwxyzåäö")
                if (
                    number != label
                    and number.isdigit()
                    and interval.start_number <= int(number) < interval.end_number
                ):
                    return frozenset(), "section_range_lettered_members_unenumerated"
    return labels, None


def _read_chapter_commencement_sentence(sentence: str) -> tuple[frozenset[str], dt.date] | None:
    """Read a complete fixed-date sentence with only explicit chapter subjects."""
    # lawvm-regex: owning_parser — bind the same complete date relation used for sections.
    match = _SCOPED_COMMENCEMENT_RE.fullmatch(sentence.removesuffix("."))
    if match is None:
        return None
    subject = match.group(1).strip()
    parsed = parse_body_provision_tail_spanned(subject)
    if parsed.consumed_text != subject or any(row.section_label or not row.chapter for row in parsed.targets):
        return None
    chapters = frozenset(row.chapter for row in parsed.targets if row.chapter)
    effective = parse_fi_day_month_year(match.group(2), match.group(3), match.group(4))
    if not chapters or effective is None:
        return None
    return chapters, effective


def _section_subsection_commencement_effective_overrides_from_text(
    commencement_text: str,
    source_statute_id: str,
) -> tuple[ExactAddressCommencementOverride, ...]:
    """Parse every canonical exact-address commencement in one source unit.

    This is the total-accounting counterpart to the historical singular
    helper.  A recognized construction that cannot lower to a date and exact
    address invalidates the whole unit instead of disappearing beside a valid
    sibling.
    """

    eit_text = _normalize_fi_parse_text(commencement_text)
    if not _scoped_commencement_guard(eit_text):
        return ()
    # lawvm-regex: owning_parser exact-address commencement matcher over normalized source text
    matches = tuple(_SCOPED_COMMENCEMENT_RE.finditer(eit_text))
    if not matches:
        return ()
    rows: list[ExactAddressCommencementOverride] = []
    for match in matches:
        row = _section_subsection_commencement_effective_override_from_match(
            match,
            source_statute_id,
        )
        if row is None:
            return ()
        rows.append(row)
    return tuple(rows)


def _complete_section_subsection_commencement_effective_overrides_from_text(
    commencement_text: str,
    source_statute_id: str,
) -> tuple[ExactAddressCommencementOverride, ...]:
    """Parse an exact source unit only when no operative text remains."""

    eit_text = _normalize_fi_parse_text(commencement_text)
    rows = _section_subsection_commencement_effective_overrides_from_text(
        eit_text,
        source_statute_id,
    )
    if not rows:
        return ()
    # lawvm-regex: owning_parser exact-address commencement matcher parity check
    matches = tuple(_SCOPED_COMMENCEMENT_RE.finditer(eit_text))
    if len(rows) != len(matches):
        return ()
    for row, match in zip(rows, matches, strict=True):
        parsed_subject = parse_body_provision_tail_spanned(match.group(1))
        normalized_subject = _WHITESPACE_RE.sub(
            " ",
            match.group(1),
        ).strip(" \t\r\n,.;:!?")
        normalized_consumed = _WHITESPACE_RE.sub(
            " ",
            parsed_subject.consumed_text,
        ).strip(" \t\r\n,.;:!?")
        if (
            not normalized_consumed
            or normalized_consumed != normalized_subject
        ):
            return ()
        parsed_addresses: list[LegalAddress] = []
        for target in parsed_subject.targets:
            address = _commencement_address_from_body_target(target)
            if address is None:
                return ()
            parsed_addresses.append(address)
        if (
            not parsed_addresses
            or set(parsed_addresses) != set(row.addresses)
        ):
            return ()
    residual_parts: list[str] = []
    cursor = 0
    for match in matches:
        residual_parts.append(eit_text[cursor : match.start()])
        cursor = match.end()
    residual_parts.append(eit_text[cursor:])
    if any(part.strip(" \t\r\n.;:!?") for part in residual_parts):
        return ()
    return rows


def _section_subsection_commencement_effective_override_from_match(
    match: re.Match[str],
    source_statute_id: str,
) -> ExactAddressCommencementOverride | None:
    """Lower one match from the canonical scoped-commencement recognizer."""

    effective = parse_fi_day_month_year(match.group(2), match.group(3), match.group(4))
    if effective is None:
        return None

    addresses = _commencement_subject_exact_address_suffixes(match.group(1))

    if not addresses:
        return None
    normalized_surface = _WHITESPACE_RE.sub(
        " ",
        match.group(0).casefold(),
    )
    post_voimaan = normalized_surface.rsplit(" voimaan ", 1)
    if len(post_voimaan) != 2:
        return None
    relation_surface = post_voimaan[1]
    if relation_surface.startswith("jo "):
        temporal_qualifier = CommencementTemporalQualifier.JO
    elif relation_surface.startswith("vasta "):
        temporal_qualifier = CommencementTemporalQualifier.VASTA
    else:
        temporal_qualifier = CommencementTemporalQualifier.UNMARKED
    return ExactAddressCommencementOverride(
        target_statute=source_statute_id,
        addresses=addresses,
        effective_date=effective,
        temporal_qualifier=temporal_qualifier,
        source_clause=_WHITESPACE_RE.sub(" ", match.group(0)).strip()[:400],
    )


def _section_subsection_application_commencement_effective_override(
    tree: "etree._Element",
    source_statute_id: str,
) -> tuple[str, tuple[LegalAddress, ...], dt.date] | None:
    """Return exact child-address application-start overrides.

    This is intentionally narrower than ordinary transitional applicability
    prose.  The family exists for contingent temporary provisions whose legal
    text is carried by a parent payload before a decree-set commencement, while
    the provision itself applies only from a fixed date.
    """

    full_text = _normalized_tree_text(tree)
    eit_text = _normalized_entry_into_force_text(tree, full_text)

    if not _scoped_commencement_guard(eit_text):
        return None
    if "valtioneuvoston asetuksella" not in eit_text.lower():
        return None
    # lawvm-regex: owning_parser C-commence scoped-application clause LOCATOR (subsection-exact consumer); date/provision structure delegated downstream — anchor only
    match = _SCOPED_APPLICATION_COMMENCEMENT_RE.search(eit_text)
    if match is None:
        return None

    effective = parse_fi_day_month_year(match.group(2), match.group(3), match.group(4))
    if effective is None:
        return None

    addresses = _commencement_subject_exact_address_suffixes(match.group(1))

    if not addresses:
        return None
    return source_statute_id, addresses, effective


def _commencement_subject_exact_address_suffixes(subject_text: str) -> tuple[LegalAddress, ...]:
    """Parse exact delayed-commencement targets from the scoped subject text."""

    normalized = _WHITESPACE_RE.sub(" ", subject_text).strip()
    addresses: list[LegalAddress] = []
    seen: set[tuple[tuple[tuple[str, str], ...], FacetKind | None]] = set()
    cursor = 0
    while cursor < len(normalized):
        digit_pos = next((idx for idx in range(cursor, len(normalized)) if normalized[idx].isdigit()), -1)
        if digit_pos < 0:
            break
        parsed = parse_body_provision_tail_spanned(normalized[digit_pos:])
        if not parsed.consumed_text:
            cursor = digit_pos + 1
            continue
        consumed = parsed.consumed_text
        local_context = normalized[digit_pos : digit_pos + len(consumed) + 120]
        repeal_sections = _commencement_repeal_sections(local_context)
        for target in parsed.targets:
            address = _commencement_address_from_body_target(target)
            if address is None:
                continue
            if (
                address.special is None
                and address.path
                and address.path[-1][0] == "section"
                and address.path[-1][1] not in repeal_sections
            ):
                continue
            _append_commencement_address(addresses, seen, address)
        cursor = digit_pos + max(len(consumed), 1)
    return tuple(addresses)


def _commencement_repeal_sections(consumed_text: str) -> frozenset[str]:
    labels = {
        _WHITESPACE_RE.sub("", match.group("section")).lower()
        # lawvm-regex: owning_parser C-commence repeal-facet section-ref detector over already-consumed clause text
        for match in _COMMENCEMENT_REPEAL_REF_RE.finditer(consumed_text)
    }
    labels.discard("")
    return frozenset(labels)


def _commencement_address_from_body_target(target: BodyProvisionTarget) -> LegalAddress | None:
    section = _norm_num_token(target.section_label)
    if not section:
        return None
    path: list[tuple[str, str]] = []
    if target.chapter:
        path.append(("chapter", _norm_num_token(target.chapter)))
    path.append(("section", section))
    if target.subsection_num is not None:
        path.append(("subsection", str(target.subsection_num)))
    if target.item_label:
        path.append(("item", str(target.item_label)))
    if target.subitem_label:
        path.append(("subitem", str(target.subitem_label)))
    return LegalAddress(path=tuple(path), special=target.facet)


def _append_commencement_address(
    addresses: list[LegalAddress],
    seen: set[tuple[tuple[tuple[str, str], ...], FacetKind | None]],
    address: LegalAddress,
) -> None:
    key = (address.path, address.special)
    if key in seen:
        return
    seen.add(key)
    addresses.append(address)


def _expand_commencement_subsection_labels(text: str) -> tuple[str, ...]:
    labels: list[str] = []
    for part in _COMMENCEMENT_SUBSECTION_LIST_SPLIT_RE.split(text):
        part = part.strip()
        if not part:
            continue
        range_match = _COMMENCEMENT_SUBSECTION_RANGE_RE.fullmatch(part)
        if range_match is not None:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start <= end:
                labels.extend(str(value) for value in range(start, end + 1))
            continue
        if _COMMENCEMENT_SUBSECTION_LABEL_RE.fullmatch(part) is not None:
            labels.append(part)
    return tuple(labels)


def _infer_expiry_date_from_temporary_payload_text(text: str) -> dt.date | None:
    """Infer expiry for temporary payloads whose scope is limited to tax years.

    Some older temporary Finland amendments are marked only by title/formula
    (``väliaikaisesta muuttamisesta`` / ``väliaikaisesti``) and never state an
    explicit expiry in the commencement clause.  A common bounded family is a
    payload whose first sentence limits application to named tax years:

    - ``Vuosilta 1982 ja 1983 toimitettavissa verotuksissa ...``
    - ``Vuodelta 1984 toimitettavassa verotuksessa ...``
    - ``Vuoden 2000 verotuksessa ...``

    For these temporary tax-year windows, the latest named tax year is a safe
    sunset for PIT materialization: the provision is not current after the end
    of that year even though the source omitted a formal ``on voimassa``
    clause.

    Date convention: returns the INCLUSIVE last in-force day (Dec 31 of the
    latest named year); stamp sites convert via ``expires_on_from_valid_until``.
    """
    normalized = " ".join(_normalize_fi_parse_text(text).split())
    if not normalized:
        return None

    years: list[int] = []

    # The three alternatives start ``Vuosilta``, ``Vuodelta`` and ``Vuoden``, and
    # no alternative's match text contains another's start, so one pass finds
    # exactly the matches three passes would; only ``max(years)`` is consumed.
    # lawvm-regex: owning_parser V-expiry tax-year-window expiry inference (plural "Vuosilta … verotuksissa", singular "Vuodelta … verotuksessa", current-year "Vuoden … verotuksessa")
    for window in re.finditer(
        r"\b(?:"
        r"Vuosilta\s+(?P<plural_first>\d{4})(?:\s*(?:ja|sekä|\u2013|-)\s*(?P<plural_second>\d{4}))?\s+toimitettavissa\s+verotuksissa"
        r"|Vuodelta\s+(?P<singular>\d{4})\s+toimitettavassa\s+verotuksessa"
        r"|Vuoden\s+(?P<current>\d{4})\s+verotuksessa"
        r")\b",
        normalized,
        flags=re.IGNORECASE,
    ):
        years.extend(
            int(year)
            for year in window.group("plural_first", "plural_second", "singular", "current")
            if year
        )

    if not years:
        return None
    return dt.date(max(years), 12, 31)


def _expiry_date_precedes_effective_date(
    expiry_date: dt.date,
    effective_iso: str,
) -> bool:
    """Return whether a proposed expiry would make the interval born expired."""
    effective_date = _parse_iso_date(effective_iso)
    return effective_date is not None and expiry_date < effective_date


def _infer_section_expiry_from_temporary_body_text(
    tree: "etree._Element",
    section_label: str,
) -> dt.date | None:
    """Infer expiry from the text of one amendment-body section."""
    normalized_target = re.sub(r"[\s§]", "", _normalize_fi_parse_text(section_label)).lower()
    if not normalized_target:
        return None

    for section in tree.findall(".//{*}body//{*}section"):
        num_el = section.find("{*}num")
        if num_el is None:
            continue
        normalized_num = re.sub(
            r"[\s§]",
            "",
            _normalize_fi_parse_text(etree.tostring(num_el, method="text", encoding="unicode")),
        ).lower()
        if normalized_num != normalized_target:
            continue
        text = etree.tostring(section, method="text", encoding="unicode")
        inferred = _infer_expiry_date_from_temporary_payload_text(text)
        if inferred is not None:
            return inferred
    return None


def _commencement_expiry_override(
    tree: "etree._Element",
    source_statute_id: str,
    *,
    section_expiry_overrides: tuple[TemporarySectionExpiryOverride, ...] | None = None,
) -> CommencementExpiryOverride | None:
    """Return expiry override metadata for amended voimaantulosäännös clauses.

    If the amended commencement clause scopes expiry to specific sections, the
    returned label set contains those sections. Otherwise ``labels`` is ``None``
    and callers should treat the override as applying to all provisions emitted
    from the target source statute.

    Date convention: the returned expiry is the prose-INCLUSIVE last in-force
    day; stamp sites convert via ``expires_on_from_valid_until``.
    """
    scoped = (
        (section_expiry_overrides[0] if section_expiry_overrides else None)
        if section_expiry_overrides is not None
        else _temporary_section_expiry_override(tree, source_statute_id)
    )
    if scoped is not None and scoped.target_mid != source_statute_id:
        return CommencementExpiryOverride(
            target_mid=scoped.target_mid,
            labels=scoped.labels,
            expiry=scoped.expiry,
            chapter=scoped.chapter,
        )

    full_text = _normalized_tree_text(tree)
    # lawvm-regex: owning_parser C-commence cited-voimaantulosäännös target-id redirection; id parse delegated to _normalize_textual_statute_id, no date minted here
    cited = _TEMPORARY_CITED_COMMENCEMENT_RE.search(full_text)
    if not cited:
        return None
    target_mid = _normalize_textual_statute_id(cited.group(1))
    if not target_mid or target_mid == source_statute_id:
        return None
    validity = parse_whole_law_validity(full_text)
    expiry = validity.valid_until if validity is not None else _amendment_expiry_date(tree)
    if expiry is None:
        return None
    return CommencementExpiryOverride(
        target_mid=target_mid,
        labels=None,
        expiry=expiry,
        fallback_effective=validity.effective_from if validity is not None else None,
    )


def _chapter_expiry_from_base(
    tree: "etree._Element",
) -> tuple[str, dt.date] | None:
    """Return (chapter_label, expiry_date) if the base statute declares a chapter-scoped expiry.

    Matches patterns like:
      "Lain 9 luku on voimassa 31 päivään joulukuuta 2013."
    These appear in the voimaantulo section of the *base* statute (not amendments).

    Date convention: the returned date is the prose-INCLUSIVE last in-force
    day; any stamp site writing a kernel ``expires`` field must convert via
    ``expires_on_from_valid_until``.
    """
    full_text = _normalized_tree_text(tree)
    # lawvm-regex: owning_parser V-expiry chapter-scoped base-statute expiry clause LOCATOR; date lexed by parse_fi_day_month_year below — anchor only
    m = _CHAPTER_EXPIRY_RE.search(full_text)
    if not m:
        return None
    expiry = parse_fi_day_month_year(m.group(2), m.group(3), m.group(4))
    if expiry is None:
        return None
    return m.group(1), expiry


_ISSUE_DATE_UNSET = object()


def _amendment_effective_date_with_step(
    tree: "etree._Element",
    *,
    precomputed_issue_date: dt.date | None | object = _ISSUE_DATE_UNSET,
    resolve_separate_commencement: bool = True,
) -> "tuple[dt.date | None, str]":
    """Return (effective_date, step_used) where step_used is one of:
    'metadata'  — authoritative dateEntryIntoForce element (step 1)
    'text_regex' — extracted by Finnish voimaantulo sentence regex (step 2, #33)
    'contingent_text' — decree-set / contingent commencement detected in text
    'publication_date' — fell back to publication metadata (step 3, #33)
    'absent'    — no date found at all
    """
    # 1. Explicit dateEntryIntoForce metadata (most reliable when present)
    entry = tree.find('.//{*}dateEntryIntoForce')
    if entry is not None:
        parsed = _parse_iso_date(entry.get('date'))
        if parsed is not None:
            return parsed, 'metadata'
    if precomputed_issue_date is _ISSUE_DATE_UNSET:
        issued = _statute_issue_date(tree)
    else:
        issued = cast(dt.date | None, precomputed_issue_date)
    # 2. Text regex "Tämä laki tulee voimaan..." gives actual effective date
    #    (differs from issuance date — Finnish laws often enter force later).
    #
    #    Search the amendment's own entry-into-force container first. Whole-body
    #    scans can encounter replacement payload text earlier in document order
    #    (for example a replaced 8 § "Tämä asetus tulee voimaan..." clause)
    #    and then fall through to publication date, silently losing the
    #    amendment's real deferred commencement.
    full_text = _normalized_entry_into_force_text(tree)
    #    Sanity check: if extracted date < issuance date, the match is from the
    #    AMENDED statute's voimaantulo text (context in the amendment XML), not
    #    from the amendment itself.  Fall through to issuance date.
    # lawvm-regex: owning_parser E-effective effective-date sentence LOCATOR;
    # the shared Finnish date lexer owns the calendar form — anchor only
    m = _EFFECTIVE_DATE_RE.search(full_text)
    if m:
        date_match = match_fi_date(
            m.group(0),
            forms={FiDateForm.ESSIVE, FiDateForm.DOTTED},
        )
        text_date = date_match.value if date_match is not None else None
        # Sanity: effective date must be >= issuance date
        if text_date is not None and (issued is None or text_date >= issued):
            return text_date, 'text_regex'
    # lawvm-regex: owning_parser E-effective application-date sentence LOCATOR; date lexed by parse_fi_day_month_year below — anchor only
    m = _APPLICATION_DATE_RE.search(full_text)
    if m:
        text_date = parse_fi_day_month_year(m.group(1), m.group(2), m.group(3))
        if text_date is not None and (issued is None or text_date >= issued):
            return text_date, 'text_regex'
    # 2b. Decree-set or otherwise contingent commencement: we know the law was
    # not in force at issuance, but we do not know the actual force date yet.
    # lawvm-regex: owning_parser E-effective decree-set contingent-commencement discriminator (no date present)
    if _DECREE_SET_COMMENCEMENT_RE.search(full_text) is not None:
        return None, 'contingent_text'
    # lawvm-regex: owning_parser E-effective separate-commencement contingent discriminator (no date present)
    if _SEPARATE_COMMENCEMENT_CLAUSE_RE.search(full_text) is not None:
        target_id = _separate_commencement_target_statute_id(
            tree,
            entry_text=full_text,
        )
        if resolve_separate_commencement:
            if target_id is not None:
                witness = separate_commencement_law_witness(target_id)
                if witness is not None:
                    return witness.effective_date, 'separate_commencement_law'
        return None, 'contingent_text'
    # 3. Fall back to publication metadata (publication date, not effective date,
    #    but better than nothing when text regex fails or matched wrong text)
    if issued is not None:
        return issued, 'publication_date'
    return None, 'absent'


def _amendment_effective_date_for_comparability(
    tree: "etree._Element",
) -> dt.date | None:
    """Return amendment ordering date without global separate-law witness lookup.

    Bench-comparable oracle selection may inspect many candidate artifacts.  A
    separate-commencement clause can otherwise force construction of the global
    separate-law witness index, which reads the whole source corpus.  Treating
    that rare clause as unresolved for oracle comparability is conservative: it
    may reject an oracle candidate rather than accepting one through an
    expensive global side channel, while replay/temporal compilation still uses
    the full resolving path above.
    """
    date, _step = _amendment_effective_date_with_step(
        tree,
        resolve_separate_commencement=False,
    )
    return date


def _statute_issue_date(tree: "etree._Element") -> dt.date | None:
    """Return the best available publication/issuance date from an AKN XML tree."""
    doc_number_year: int | None = None
    doc_number_el = tree.find('.//{*}docNumber')
    if doc_number_el is not None:
        doc_number_text = etree.tostring(doc_number_el, method="text", encoding="unicode").strip()
        # lawvm-regex: owning_parser ID docNumber year lexer over the docNumber element text
        m = _DOC_NUMBER_YEAR_RE.search(doc_number_text)
        if m:
            try:
                doc_number_year = int(m.group(1))
            except ValueError:
                doc_number_year = None
    def _signature_date() -> dt.date | None:
        signatures_text = _normalize_fi_parse_text(
            " ".join(
                etree.tostring(el, method="text", encoding="unicode")
                for el in tree.findall('.//{*}hcontainer[@name="signatures"]')
            )
        )
        if not signatures_text:
            return None
        # lawvm-regex: owning_parser E-effective signature-date sentence LOCATOR; date lexed by parse_fi_day_month_year below — anchor only
        m = _SIGNATURE_DATE_RE.search(signatures_text)
        if not m:
            return None
        return parse_fi_day_month_year(m.group(1), m.group(2), m.group(3))

    fallback_issued_generated: dt.date | None = None
    for el in tree.findall('.//{*}FRBRdate'):
        parsed = _parse_iso_date(el.get('date'))
        if parsed is None:
            continue
        name = el.get('name')
        if name == 'dateIssued':
            if (
                doc_number_year is not None
                and parsed.year != doc_number_year
            ):
                signature_date = _signature_date()
                if signature_date is not None and signature_date.year == doc_number_year:
                    return signature_date
            return parsed
        if name == 'datePublished':
            return parsed
        if name == 'dateIssuedGenerated' and fallback_issued_generated is None:
            fallback_issued_generated = parsed
    return fallback_issued_generated


# ---------------------------------------------------------------------------
# Statute identifier helpers
# ---------------------------------------------------------------------------

def _statute_id_sort_key(statute_id: str) -> tuple[int, int, str]:
    """Sort key for statute IDs of the form YYYY/NNN."""
    year, num = statute_id.split('/', 1)
    # lawvm-regex: owning_parser ID statute-id sort-key lexer over an already-split id component
    m = re.match(r'^(\d+)', num)
    num_int = int(m.group(1)) if m else 0
    return (int(year), num_int, num)
