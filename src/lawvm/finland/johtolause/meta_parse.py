"""meta_parse — Extract meta/effect/temporal surface clauses from johtolause text.

Phase 7 integration: meta/effect clause extraction that flows through the same
pipeline as structural amendment parsing, producing SurfaceMetaClause nodes.

This module provides:
    extract_meta_surface_clauses(text) -> list[SurfaceMetaClause]

The results are wired into parse_clause() (compat.py) so that the full clause
parse result carries both structural and meta surface information.

Design notes:
- This is ADDITIVE alongside the existing effect_lowering.py path, which
  continues to operate on the lower MetaClause / EffectIntent layer.
- SurfaceMetaClause is the surface representation; it does not lower to
  EffectIntent here.  That lowering continues via extract_meta_clauses() +
  lower_meta_clause() in effect_lowering.py.
- Patterns are sentence-level, same heuristic as effect_lowering._META_SENTENCE_PATTERNS,
  but the output is a SurfaceMetaClause with meta_kind classification.

meta_kind values:
    "commencement"  — "Tämä laki tulee voimaan..."
    "expiry"        — "Tämä laki on voimassa [until date]..."
    "transition"    — siirtymäsäännös / soveltamissäännös
    "delegation"    — valtuutus (antaa säännöksiä/määräyksiä)

TODO (future work):
    - "effect" — jolloin... consequence tails (currently handled by surface_resolve)
    - Span-level witness tracking (char offsets into source text)
"""

from __future__ import annotations

import re
from dataclasses import replace
from dataclasses import dataclass
from lawvm.core.regex_safety import PrefilteredPattern, compile_classifier_regex
from typing import List

from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
    SurfaceWitness,
)
from lawvm.finland.fi_dates import FiDateForm, match_fi_date

# ---------------------------------------------------------------------------
# Sentence splitter — same logic as effect_lowering._SENTENCE_SPLIT
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s*(?=[A-ZÄÖÅ])")

# ---------------------------------------------------------------------------
# Meta-clause sentence patterns
# (parallel to effect_lowering._META_SENTENCE_PATTERNS, but producing
# SurfaceMetaClause meta_kind values)
# ---------------------------------------------------------------------------

_META_PATTERNS: List[tuple[MetaClauseKind, re.Pattern[str] | PrefilteredPattern]] = [
    # Transition/applicability clauses — check before voimaantulo to avoid
    # "ennen lain voimaantuloa" matching as a commencement/expiry pattern.
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(r"soveltamiss[aä][äa]nn[öo]s"
            r"|siirtymäs[aä][äa]nn[öo]s"
            r"|tätä\s+lakia\s+sovelletaan"
            r"|ennen\s+(?:tämän\s+lain|lain)\s+voimaantuloa\s+(?:vireille|käsitelty|myönnetty)", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[0] transition)"),
    ),
    # Expiry — "on voimassa [until date]" (must precede commencement to avoid
    # false positive on "tulee voimaan" when "on voimassa" is also present).
    (
        MetaClauseKind.EXPIRY,
        compile_classifier_regex(r"\bon\s+voimassa\b"
            r"|voimassaoloaika", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[1] expiry)"),
    ),
    # Commencement — "tulee/tuli voimaan"
    (
        MetaClauseKind.COMMENCEMENT,
        compile_classifier_regex(r"(?:tulee|tuli)\s+voimaan", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[2] commencement)"),
    ),
    # Delegation — "antaa tarkempia säännöksiä / määräyksiä"
    (
        MetaClauseKind.DELEGATION,
        re.compile(
            r"(?:antaa|voidaan\s+antaa)\s+(?:tarkempia?\s+)?(?:säännöksiä|määräyksiä)",
            re.IGNORECASE,
        ),
    ),
]

_LAW_WIDE_INSTRUMENT_NOUNS = frozenset({"laki", "asetus", "päätös"})
_TARGET_INSTRUMENT_TITLE_SUFFIXES = frozenset(
    {"laki", "asetus", "päätös", "kaari"}
)
_SUBORDINATE_COMMENCEMENT_LEADS = frozenset(
    {
        "ellei",
        "ennen",
        "jollei",
        "jos",
        "kun",
        "kunnes",
        "mikäli",
        "sen",
        "siinä",
        "silloin",
        "vaikka",
    }
)


@dataclass(frozen=True, slots=True)
class CommencementCue:
    """One parser-owned commencement subject and its operative cue span."""

    char_start: int
    char_end: int
    scope: MetaClauseScope
    rule_id: str

    def __post_init__(self) -> None:
        if type(self.char_start) is not int or self.char_start < 0:
            raise ValueError("commencement cue requires a valid start")
        if type(self.char_end) is not int or self.char_end <= self.char_start:
            raise ValueError("commencement cue requires a valid end")
        expected_rule = {
            MetaClauseScope.LAW_WIDE: "meta_parse:commencement",
            MetaClauseScope.TARGET_PROVISION: (
                "meta_parse:commencement_target_provision"
            ),
            MetaClauseScope.TARGET_INSTRUMENT: (
                "meta_parse:commencement_target_instrument"
            ),
        }.get(self.scope)
        if expected_rule is None or self.rule_id != expected_rule:
            raise ValueError("commencement cue scope and rule id disagree")


@dataclass(frozen=True, slots=True)
class _MetaClauseTemporalAnalysis:
    shape: MetaClauseTemporalShape
    effective_date: str = ""

    def __post_init__(self) -> None:
        if self.effective_date and (
            self.shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        ):
            raise ValueError("only simple fixed analysis may carry a date")
        if (
            self.shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
            and not self.effective_date
        ):
            raise ValueError("simple fixed analysis requires its parsed date")

@dataclass(frozen=True, slots=True)
class TargetProvisionFrame:
    """A bounded preamble span proving the following unit is target payload."""

    char_start: int
    char_end: int
    action_family: str
    rule_id: str = "meta_parse:target_provision_frame_v1"

    def __post_init__(self) -> None:
        if type(self.char_start) is not int or self.char_start < 0:
            raise ValueError("target-provision frame requires a valid start")
        if type(self.char_end) is not int or self.char_end <= self.char_start:
            raise ValueError("target-provision frame requires a valid end")
        if self.action_family not in {
            "amendment_payload",
            "commencement_provision",
        }:
            raise ValueError("target-provision frame has an unknown action family")
        if self.rule_id != "meta_parse:target_provision_frame_v1":
            raise ValueError("target-provision frame has an unknown rule id")


@dataclass(frozen=True, slots=True)
class _SurfaceToken:
    text: str
    char_start: int
    char_end: int


def _surface_tokens(text: str) -> tuple[_SurfaceToken, ...]:
    """Single-pass tokenization for the small amendment-frame grammar."""

    tokens: list[_SurfaceToken] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isalnum() or char == "§":
            end = index + 1
            while end < len(text) and (text[end].isalnum() or text[end] == "§"):
                end += 1
            tokens.append(
                _SurfaceToken(
                    text=text[index:end].casefold(),
                    char_start=index,
                    char_end=end,
                )
            )
            index = end
            continue
        if char in {":", "(", ")", "/"}:
            tokens.append(_SurfaceToken(text=char, char_start=index, char_end=index + 1))
        index += 1
    return tuple(tokens)


def _bounded_space(text: str, left: _SurfaceToken, right: _SurfaceToken) -> bool:
    gap = text[left.char_end : right.char_start]
    return 1 <= len(gap) <= 20 and gap.isspace()


def _bounded_optional_space(
    text: str,
    left: _SurfaceToken,
    right: _SurfaceToken,
) -> bool:
    gap = text[left.char_end : right.char_start]
    return len(gap) <= 20 and (not gap or gap.isspace())


def _is_named_new_instrument_subject(
    sentence: str,
    tokens: tuple[_SurfaceToken, ...],
    cue_index: int,
) -> bool:
    if cue_index != 2 or tokens[0].text != "uusi" or tokens[0].char_start != 0:
        return False
    subject = sentence[tokens[1].char_start : tokens[cue_index].char_start].strip()
    subject_title = tokens[1].text
    return (
        1 <= len(subject) <= 100
        and all(char.isalpha() or char == "-" for char in subject)
        and any(
            subject_title.endswith(suffix)
            for suffix in _TARGET_INSTRUMENT_TITLE_SUFFIXES
        )
        and _bounded_space(sentence, tokens[0], tokens[1])
        and _bounded_space(sentence, tokens[1], tokens[cue_index])
    )


def _is_explicit_cited_instrument_subject(
    sentence: str,
    tokens: tuple[_SurfaceToken, ...],
    cue_index: int,
) -> bool:
    """Recognize a nominative instrument title ending in an exact citation."""

    if cue_index < 6:
        return False
    open_index = cue_index - 5
    open_paren, number, slash, year, close_paren = tokens[open_index:cue_index]
    if (
        open_paren.text != "("
        or slash.text != "/"
        or close_paren.text != ")"
        or not number.text.isdigit()
        or not year.text.isdigit()
        or not 1 <= len(number.text) <= 4
        or not 2 <= len(year.text) <= 4
        or not _bounded_space(sentence, close_paren, tokens[cue_index])
    ):
        return False
    citation_surface = sentence[open_paren.char_start : close_paren.char_end]
    if any(
        not (char.isdigit() or char in {"(", ")", "/"} or char.isspace())
        for char in citation_surface
    ):
        return False
    subject = sentence[: open_paren.char_start].rstrip()
    subject_words = subject.casefold().split()
    if not subject_words or tokens[0].char_start != 0:
        return False
    if subject_words[0].strip(".,:;()") in _SUBORDINATE_COMMENCEMENT_LEADS:
        return False
    first_word = subject_words[0].strip(".,:;()")
    last_word = subject_words[-1].strip(".,:;()")
    return (
        first_word in _LAW_WIDE_INSTRUMENT_NOUNS
        or any(
            last_word.endswith(suffix)
            for suffix in _TARGET_INSTRUMENT_TITLE_SUFFIXES
        )
    )


def recognize_commencement_cue(sentence: str) -> CommencementCue | None:
    """Parse one of the closed Finnish commencement-subject productions.

    The scanner owns subject scope and the end of ``tulee|tuli voimaan`` in
    one pass.  It replaces the former three regex recognizers so scope and
    temporal-shape lowering cannot select different surface matches.
    """

    tokens = _surface_tokens(sentence)
    for cue_index, token in enumerate(tokens[:-1]):
        voimaan = tokens[cue_index + 1]
        if (
            token.text not in {"tulee", "tuli"}
            or voimaan.text != "voimaan"
            or not _bounded_space(sentence, token, voimaan)
        ):
            continue

        if cue_index >= 2:
            subject_pronoun = tokens[cue_index - 2]
            instrument_noun = tokens[cue_index - 1]
            subject_gaps_are_bounded = (
                _bounded_space(sentence, subject_pronoun, instrument_noun)
                and _bounded_space(sentence, instrument_noun, token)
            )
            if (
                subject_pronoun.text == "tämä"
                and instrument_noun.text in _LAW_WIDE_INSTRUMENT_NOUNS
                and subject_gaps_are_bounded
            ):
                if cue_index == 2 and subject_pronoun.char_start == 0:
                    return CommencementCue(
                        char_start=subject_pronoun.char_start,
                        char_end=voimaan.char_end,
                        scope=MetaClauseScope.LAW_WIDE,
                        rule_id="meta_parse:commencement",
                    )
                if cue_index >= 3 and tokens[cue_index - 3].text == ":":
                    colon = tokens[cue_index - 3]
                    if _bounded_optional_space(sentence, colon, subject_pronoun):
                        target_prefix = sentence[: colon.char_end]
                        scope = (
                            MetaClauseScope.TARGET_PROVISION
                            if recognize_target_provision_frame(target_prefix)
                            is not None
                            else MetaClauseScope.LAW_WIDE
                        )
                        return CommencementCue(
                            char_start=subject_pronoun.char_start,
                            char_end=voimaan.char_end,
                            scope=scope,
                            rule_id=(
                                "meta_parse:commencement_target_provision"
                                if scope is MetaClauseScope.TARGET_PROVISION
                                else "meta_parse:commencement"
                            ),
                        )
                if cue_index >= 3 and tokens[cue_index - 3].text == "§":
                    return CommencementCue(
                        char_start=subject_pronoun.char_start,
                        char_end=voimaan.char_end,
                        scope=MetaClauseScope.LAW_WIDE,
                        rule_id="meta_parse:commencement",
                    )

        if _is_named_new_instrument_subject(sentence, tokens, cue_index):
            return CommencementCue(
                char_start=0,
                char_end=voimaan.char_end,
                scope=MetaClauseScope.TARGET_INSTRUMENT,
                rule_id="meta_parse:commencement_target_instrument",
            )
        if _is_explicit_cited_instrument_subject(sentence, tokens, cue_index):
            return CommencementCue(
                char_start=0,
                char_end=voimaan.char_end,
                scope=MetaClauseScope.TARGET_INSTRUMENT,
                rule_id="meta_parse:commencement_target_instrument",
            )
    return None


def recognize_target_provision_frame(text: str) -> TargetProvisionFrame | None:
    """Recognize one closed amendment-payload frame ending at its colon."""

    tokens = _surface_tokens(text)
    if not tokens or tokens[-1].text != ":":
        return None
    marker_index = next(
        (
            index
            for index in range(len(tokens) - 2, -1, -1)
            if tokens[index].text in {"seuraavasti", "kuuluvaksi"}
        ),
        -1,
    )
    if marker_index < 0:
        return None
    action_index = next(
        (
            index
            for index, token in enumerate(tokens[:marker_index])
            if token.text == "muutetaan"
            or (
                token.text == "muuttanut"
                and index > 0
                and tokens[index - 1].text == "on"
            )
        ),
        -1,
    )
    if action_index >= 0:
        return TargetProvisionFrame(
            char_start=tokens[action_index].char_start,
            char_end=tokens[-1].char_end,
            action_family="amendment_payload",
        )
    target_index = next(
        (
            index
            for index, token in enumerate(tokens[:marker_index])
            if token.text.startswith("voimaantulosäänn")
            or (
                token.text == "voimaantulo"
                and index + 1 < marker_index
                and tokens[index + 1].text.startswith("säänn")
            )
        ),
        -1,
    )
    if target_index < 0:
        return None
    return TargetProvisionFrame(
        char_start=tokens[target_index].char_start,
        char_end=tokens[-1].char_end,
        action_family="commencement_provision",
    )


def _meta_clause_scope(
    meta_kind: MetaClauseKind,
    cue: CommencementCue | None,
) -> MetaClauseScope:
    if meta_kind is not MetaClauseKind.COMMENCEMENT or cue is None:
        return MetaClauseScope.UNRESOLVED
    return cue.scope


def _meta_clause_temporal_analysis(
    meta_kind: MetaClauseKind,
    sentence: str,
    cue: CommencementCue | None,
) -> _MetaClauseTemporalAnalysis:
    if meta_kind is not MetaClauseKind.COMMENCEMENT:
        return _MetaClauseTemporalAnalysis(MetaClauseTemporalShape.UNRESOLVED)
    if cue is None:
        return _MetaClauseTemporalAnalysis(MetaClauseTemporalShape.UNRESOLVED)
    cue_tail = sentence[cue.char_end :]
    date_match = match_fi_date(cue_tail, forms={FiDateForm.ESSIVE})
    if date_match is None:
        return _MetaClauseTemporalAnalysis(
            MetaClauseTemporalShape.NON_FIXED_LAW_WIDE
        )
    between = cue_tail[: date_match.start].strip()
    suffix = cue_tail[date_match.end :].strip()
    if not between and suffix in ("", "."):
        return _MetaClauseTemporalAnalysis(
            MetaClauseTemporalShape.SIMPLE_FIXED_DATE,
            date_match.value.isoformat(),
        )
    return _MetaClauseTemporalAnalysis(
        MetaClauseTemporalShape.COMPLEX_OR_PHASED
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_meta_surface_clauses(text: str) -> list[SurfaceMetaClause]:
    """Extract meta/effect clauses from johtolause text as SurfaceMetaClause nodes.

    Handles:
    - Commencement: "Tämä laki tulee voimaan..."
    - Expiry: "Tämä laki on voimassa [until date]..."
    - Transition/applicability: siirtymäsäännös provisions
    - Delegation: valtuutus provisions

    Returns an empty list for purely structural johtolause text or empty input.

    The SurfaceWitness rule_id carries "meta_parse:<meta_kind>" for traceability.
    """
    if not text:
        return []

    sentences = _SENTENCE_SPLIT.split(text)
    result: list[SurfaceMetaClause] = []

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        for meta_kind, pattern in _META_PATTERNS:
            if pattern.search(sentence):
                # meta_kind is a MetaClauseKind enum from _META_PATTERNS
                cue = (
                    recognize_commencement_cue(sentence)
                    if meta_kind is MetaClauseKind.COMMENCEMENT
                    else None
                )
                scope = _meta_clause_scope(meta_kind, cue)
                witness_rule_id = (
                    cue.rule_id
                    if cue is not None
                    else f"meta_parse:{meta_kind.value}"
                )
                witness = SurfaceWitness(rule_id=witness_rule_id)
                temporal = _meta_clause_temporal_analysis(
                    meta_kind,
                    sentence,
                    cue,
                )
                result.append(
                    SurfaceMetaClause(
                        kind=meta_kind,
                        text=sentence,
                        witness=witness,
                        scope=scope,
                        temporal_shape=temporal.shape,
                        effective_date=temporal.effective_date,
                    )
                )
                break  # one classification per sentence

    return result


def extract_target_framed_meta_surface_clauses(
    *,
    preamble_text: str,
    payload_text: str,
) -> list[SurfaceMetaClause]:
    """Parse payload clauses under an explicit amendment-target frame.

    The frame is recognized only in the separately supplied preamble.  This
    keeps it from leaking across the later law-wide commencement text that the
    ordinary johtolause parser may also receive.  Clause recognition itself is
    still owned by :func:`extract_meta_surface_clauses`; this function only
    supplies the structurally proven target scope.
    """

    clauses = extract_meta_surface_clauses(payload_text)
    target_frame = recognize_target_provision_frame(preamble_text)
    if target_frame is None:
        return clauses
    return [
        (
            replace(
                clause,
                scope=MetaClauseScope.TARGET_PROVISION,
                witness=SurfaceWitness(
                    rule_id="meta_parse:commencement_target_provision"
                ),
            )
            if clause.kind is MetaClauseKind.COMMENCEMENT
            else clause
        )
        for clause in clauses
    ]
