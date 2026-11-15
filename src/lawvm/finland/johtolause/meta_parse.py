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

import re
from dataclasses import dataclass, replace
from enum import StrEnum

from lawvm.core.ir import LegalAddress
from lawvm.core.regex_safety import PrefilteredPattern, compile_classifier_regex
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.fi_dates import FiDateForm, match_fi_date
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
    SurfaceWitness,
)

# ---------------------------------------------------------------------------
# Sentence splitter — same logic as effect_lowering._SENTENCE_SPLIT
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT = compile_classifier_regex(
    r"(?<=[.!?])\s*(?=[A-ZÄÖÅ])",
    classifier_id="finland.johtolause.meta_parse.SENTENCE_SPLIT",
    enable_prefilter=False,
)

# This is an ancillary source-language production used when a fixed
# entry-into-force sentence is followed by a separate repeal notice.  It is
# deliberately not a repeal parser: the repeal target remains owned by the
# effect/repeal recognizer.  The production only accounts for the complete
# source sentence at the meta seam so the commencement authority cannot
# silently discard a typed, non-temporal tail.
ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID = (
    "meta_parse:entry_into_force_repeal_tail"
)
PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID = (
    "meta_parse:prior_act_assessment_savings"
)
PENDING_MATTER_PRIOR_RULES_RULE_ID = "meta_parse:pending_matter_prior_rules"
REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID = (
    "meta_parse:remand_decided_under_new_law"
)
SPECIAL_RIGHT_GRANT_RULE_ID = "meta_parse:special_right_grant"
SPECIAL_RIGHT_CONTINUATION_RULE_ID = "meta_parse:special_right_continuation"
PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID = (
    "meta_parse:pending_appeal_under_new_law"
)
PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID = (
    "meta_parse:precommencement_pending_prior_rules"
)

# ---------------------------------------------------------------------------
# Meta-clause sentence patterns
# (parallel to effect_lowering._META_SENTENCE_PATTERNS, but producing
# SurfaceMetaClause meta_kind values)
# ---------------------------------------------------------------------------

_META_PATTERNS: list[
    tuple[
        MetaClauseKind,
        re.Pattern[str] | PrefilteredPattern,
        str,
    ]
] = [
    (
        MetaClauseKind.OTHER,
        compile_classifier_regex(
            r"^Tällä\s{1,8}"
            r"(?:lailla|asetuksella|päätöksellä|työjärjestyksellä)"
            r"\s{1,8}kumotaan\b[\s\S]{1,4000}\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "entry_into_force_repeal_tail"
            ),
        ),
        ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^voimaantulosäännöksen\s{1,8}\d{1,3}\s{1,8}momenttia"
            r"\s{1,8}sovelletaan\s{1,8}kuitenkin\s{1,8}"
            r"\d{1,2}\s{1,8}päivästä\s{1,8}[a-zäöå]{3,20}"
            r"\s{1,8}\d{4}\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "commencement_provision_fixed_application"
            ),
        ),
        "meta_parse:commencement_provision_fixed_application_v1",
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"ennen\s{1,8}(?:tämän\s{1,8}(?:lain|asetuksen|päätöksen)"
            r"|lain|asetuksen|päätöksen)\s{1,8}voimaantuloa"
            r"[\s\S]{0,400}\bsovelletaan\b",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_applicability_transition"
            ),
        ),
        "meta_parse:precommencement_applicability_transition",
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^ennen\s{1,8}"
            r"(?:tämän\s{1,8}(?:lain|asetuksen|päätöksen)"
            r"|lain|asetuksen|päätöksen)"
            r"\s{1,8}voimaantuloa\s{1,8}voidaan\s{1,8}ryhtyä\s{1,8}"
            r"(?:sen\s{1,8}täytäntöönpanoa|täytäntöönpanoa)"
            r"\s{1,8}varten\s{1,8}"
            r"tarvittaviin\s{1,8}(?:toimenpiteisiin|toimiin)\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_implementation_transition_for_clause"
            ),
        ),
        "meta_parse:precommencement_implementation_transition_for_clause",
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^ennen\s{1,8}"
            r"(?:tämän\s{1,8}(?:lain|asetuksen|päätöksen)"
            r"|lain|asetuksen|päätöksen)"
            r"\s{1,8}voimaantuloa"
            r"\s{1,8}voidaan\s{1,8}ryhtyä\s{1,8}"
            r"(?:sen|lain|asetuksen|päätöksen)\s{1,8}"
            r"täytäntöönpanon\s{1,8}edellyttämiin"
            r"\s{1,8}"
            r"(?:toimenpiteisiin|toimiin)\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_implementation_transition"
            ),
        ),
        "meta_parse:precommencement_implementation_transition",
    ),
    # Closed transition sentences, tried before the broad transition
    # classifier. A later generic label is not their witness. Each one
    # owns one full sentence and stores no date and no instrument id.
    # The continuation is admitted only for the sentence that immediately
    # follows the special-right grant in the same extraction.
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Hankkeeseen,\s{1,8}jonka\s{1,8}ympäristövaikutukset"
            r"\s{1,8}on\s{1,8}arvioitu\s{1,8}ympäristövaikutusten"
            r"\s{1,8}arviointimenettelystä\s{1,8}annetun\s{1,8}lain"
            r"\s{1,8}\(\d{1,4}/\d{2,4}\)\s{1,8}mukaisesti,\s{1,8}"
            r"sovelletaan\s{1,8}tämän\s{1,8}lain\s{1,8}voimaan"
            r"\s{1,8}tullessa\s{1,8}voimassa\s{1,8}ollutta"
            r"\s{1,8}\d{1,3}\s{1,8}luvun\s{1,8}\d{1,3}\s{1,8}ja"
            r"\s{1,8}\d{1,3}\s{1,8}§:ää\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.prior_act_assessment_savings"
            ),
        ),
        PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Hallintoviranomaisessa\s{1,8}tai\s{1,8}tuomioistuimessa"
            r"\s{1,8}tämän\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}vireillä\s{1,8}olevaan\s{1,8}asiaan\s{1,8}"
            r"sovelletaan\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}voimassa\s{1,8}olleita\s{1,8}säännöksiä\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.pending_matter_prior_rules"
            ),
        ),
        PENDING_MATTER_PRIOR_RULES_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Jos\s{1,8}muutoksenhakutuomioistuin\s{1,8}kumoaa"
            r"\s{1,8}päätöksen,\s{1,8}johon\s{1,8}on\s{1,8}sovellettava"
            r"\s{1,8}tämän\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}voimassa\s{1,8}olleita\s{1,8}säännöksiä\s{1,8}ja"
            r"\s{1,8}palauttaa\s{1,8}asian\s{1,8}kokonaisuudessaan"
            r"\s{1,8}uudelleen\s{1,8}käsiteltäväksi,\s{1,8}asia"
            r"\s{1,8}käsitellään\s{1,8}ja\s{1,8}ratkaistaan\s{1,8}tämän"
            r"\s{1,8}lain\s{1,8}säännösten\s{1,8}mukaisesti\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.remand_decided_under_new_law"
            ),
        ),
        REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Hankkeesta\s{1,8}vastaavalle,\s{1,8}jolle\s{1,8}on"
            r"\s{1,8}myönnetty\s{1,8}ennen\s{1,8}tämän\s{1,8}lain"
            r"\s{1,8}voimaantuloa\s{1,8}voimassa\s{1,8}olleiden"
            r"\s{1,8}säännösten\s{1,8}nojalla\s{1,8}lupa\s{1,8}"
            r"voimalaitoksen\s{1,8}rakentamiseen\s{1,8}ja\s{1,8}oikeus"
            r"\s{1,8}käyttää\s{1,8}määräajan\s{1,8}toiselle\s{1,8}"
            r"kuuluvaa\s{1,8}vesivoimaa,\s{1,8}voidaan\s{1,8}myöntää"
            r"\s{1,8}\d{1,2}\s{1,8}luvun\s{1,8}\d{1,2}\s{1,8}§:ssä"
            r"\s{1,8}tarkoitettu\s{1,8}oikeus\s{1,8}siinäkin"
            r"\s{1,8}tapauksessa,\s{1,8}että\s{1,8}hanketta\s{1,8}ei"
            r"\s{1,8}ole\s{1,8}pidettävä\s{1,8}energiahuollon"
            r"\s{1,8}turvaamisen\s{1,8}kannalta\s{1,8}yleisen"
            r"\s{1,8}tarpeen\s{1,8}vaatimana\.$",
            re.IGNORECASE,
            classifier_id="fi.johtolause.meta_parse.special_right_grant",
        ),
        SPECIAL_RIGHT_GRANT_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Oikeus\s{1,8}voidaan\s{1,8}myöntää\s{1,8}myös,\s{1,8}jos"
            r"\s{1,8}oikeus\s{1,8}käyttää\s{1,8}määräajan\s{1,8}toiselle"
            r"\s{1,8}kuuluvaa\s{1,8}vesivoimaa\s{1,8}on\s{1,8}perustunut"
            r"\s{1,8}asianosaisten\s{1,8}väliseen\s{1,8}sopimukseen\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.special_right_continuation"
            ),
        ),
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Tämän\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}tuomioistuimessa\s{1,8}vireillä\s{1,8}olevat"
            r"\s{1,8}valitukset\s{1,8}ratkaistaan\s{1,8}noudattaen"
            r"\s{1,8}tätä\s{1,8}lakia\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.pending_appeal_under_new_law"
            ),
        ),
        PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
    ),
    # A matter that became pending before commencement is handled under
    # the rules in force at commencement. Four exact sentences, one
    # dateless transition witness, no instrument id. Tried before the
    # broad transition classifier.
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Ennen\s{1,8}tämän\s{1,8}lain\s{1,8}voimaantuloa"
            r"\s{1,8}vireille\s{1,8}tullut\s{1,8}lupa-asia"
            r"\s{1,8}käsitellään\s{1,8}noudattaen"
            r"\s{1,8}tämän\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}voimassa\s{1,8}olleita\s{1,8}säännöksiä\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_pending_prior_rules"
            ),
        ),
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Ennen\s{1,8}tämän\s{1,8}lain\s{1,8}voimaantuloa"
            r"\s{1,8}vireille\s{1,8}tulleet\s{1,8}asiat"
            r"\s{1,8}käsitellään"
            r"\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}voimassa\s{1,8}olleiden\s{1,8}säännösten"
            r"\s{1,8}mukaisesti\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_pending_prior_rules"
            ),
        ),
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Ennen\s{1,8}lain\s{1,8}voimaantuloa"
            r"\s{1,8}vireille\s{1,8}tulleet\s{1,8}lupahakemukset"
            r"\s{1,8}käsitellään"
            r"\s{1,8}lain\s{1,8}voimaan\s{1,8}tullessa"
            r"\s{1,8}voimassa\s{1,8}olleiden\s{1,8}säännösten"
            r"\s{1,8}mukaisesti\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_pending_prior_rules"
            ),
        ),
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    ),
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(
            r"^Ennen\s{1,8}lain\s{1,8}voimaantuloa"
            r"\s{1,8}vireille\s{1,8}pantu\s{1,8}hakemus"
            r"\s{1,8}poikkeuksen\s{1,8}saamiseksi"
            r"\s{1,8}käsitellään\s{1,8}kuitenkin"
            r"\s{1,8}tämän\s{1,8}lain\s{1,8}voimaantullessa"
            r"\s{1,8}voimassa\s{1,8}olleiden\s{1,8}säännösten"
            r"\s{1,8}mukaan\.$",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse."
                "precommencement_pending_prior_rules"
            ),
        ),
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    ),
    # Transition/applicability clauses — check before voimaantulo to avoid
    # "ennen lain voimaantuloa" matching as a commencement/expiry pattern.
    (
        MetaClauseKind.TRANSITION,
        compile_classifier_regex(r"soveltamiss[aä][äa]nn[öo]s"
            r"|siirtymäs[aä][äa]nn[öo]s"
            r"|tätä\s+lakia\s+sovelletaan"
            r"|ennen\s+(?:tämän\s+lain|lain)\s+voimaantuloa\s+(?:vireille|käsitelty|myönnetty)", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[0] transition)"),
        "meta_parse:transition",
    ),
    # Expiry — "on voimassa [until date]" (must precede commencement to avoid
    # false positive on "tulee voimaan" when "on voimassa" is also present).
    (
        MetaClauseKind.EXPIRY,
        compile_classifier_regex(r"\bon\s+voimassa\b"
            r"|voimassaoloaika", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[1] expiry)"),
        "meta_parse:expiry",
    ),
    # Closed anaphoric provision commencement. ``kuitenkin`` sits between
    # ``tulee`` and ``voimaan``. The generic classifier below does not match
    # that gap; widening it would emit a law-wide witness when the cue is
    # absent. Plural, chapter-only, subsection, and multi-section shapes stay
    # outside this pattern.
    (
        MetaClauseKind.COMMENCEMENT,
        compile_classifier_regex(
            r"^Sen\s{1,20}\d{1,4}\s{1,20}luvun\s{1,20}\d{1,4}\s{1,20}§"
            r"\s{1,20}tulee\s{1,20}kuitenkin\s{1,20}voimaan\b",
            re.IGNORECASE,
            classifier_id=(
                "fi.johtolause.meta_parse.anaphoric_provision_commencement"
            ),
        ),
        "meta_parse:commencement",
    ),
    # Commencement — "tulee/tulevat/tuli voimaan"
    (
        MetaClauseKind.COMMENCEMENT,
        compile_classifier_regex(r"(?:tulee|tulevat|tuli)\s+voimaan", re.IGNORECASE, classifier_id="fi.johtolause.meta_parse.(_meta_patterns[2] commencement)"),
        "meta_parse:commencement",
    ),
    # Delegation — "antaa tarkempia säännöksiä / määräyksiä"
    (
        MetaClauseKind.DELEGATION,
        re.compile(
            r"(?:antaa|voidaan\s+antaa)\s+(?:tarkempia?\s+)?(?:säännöksiä|määräyksiä)",
            re.IGNORECASE,
        ),
        "meta_parse:delegation",
    ),
]

_LAW_WIDE_INSTRUMENT_NOUNS = frozenset(
    {"laki", "asetus", "päätös", "työjärjestys"}
)
_LAW_WIDE_CHANGE_NOUNS = frozenset({"muutos", "muutokset"})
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

def _law_wide_subject_is_closed(
    sentence: str,
    tokens: tuple[_SurfaceToken, ...],
    cue_index: int,
) -> bool:
    """Recognize a qualified law-wide subject before ``tulee voimaan``.

    Historical Finlex clauses use more than the modern ``Tämä laki`` shape:
    for example, ``Tämä eduskunnan päätös tulee voimaan ...``.  The subject
    is still law-wide when it starts the sentence, ends in one of the closed
    instrument nouns, and every intervening word is an explicitly accounted
    alphabetic modifier separated by bounded whitespace.  This is a parser
    production, not a substring fallback; target-instrument citations and
    subordinate references remain on their existing recognizers.
    """

    if cue_index < 3 or not tokens or tokens[0].text not in {"tämä", "nämä"}:
        return False
    if tokens[0].char_start != 0:
        return False
    subject_tokens = tokens[1:cue_index]
    if not subject_tokens or len(subject_tokens) > 8:
        return False
    subject_noun = subject_tokens[-1].text
    if subject_noun in _LAW_WIDE_INSTRUMENT_NOUNS:
        if tokens[0].text != "tämä":
            return False
    elif subject_noun in _LAW_WIDE_CHANGE_NOUNS:
        expected_noun = "muutos" if tokens[0].text == "tämä" else "muutokset"
        if subject_noun != expected_noun:
            return False
    else:
        return False
    if any(not token.text.isalpha() for token in subject_tokens):
        return False
    return all(
        _bounded_space(sentence, left, right)
        for left, right in zip(tokens[:cue_index], tokens[1 : cue_index + 1], strict=True)
    )


@dataclass(frozen=True, slots=True)
class CommencementCue:
    """One parser-owned commencement subject and its operative cue span."""

    char_start: int
    char_end: int
    scope: MetaClauseScope
    rule_id: str
    target_instrument_id: str = ""
    target_instrument_version_ids: tuple[str, ...] = ()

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
        if type(self.target_instrument_id) is not str:
            raise TypeError("commencement target instrument id must be exactly str")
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
                "commencement target version ids must be unique non-empty strings"
            )
        if (
            self.target_instrument_id
            or self.target_instrument_version_ids
        ) and (
            self.scope is not MetaClauseScope.TARGET_INSTRUMENT
            or not self.target_instrument_id
        ):
            raise ValueError(
                "commencement target identity requires target-instrument scope"
            )


@dataclass(frozen=True, slots=True)
class _ExplicitCitedInstrumentSubject:
    """One closed target-instrument subject before ``tulee voimaan``."""

    target_instrument_id: str = ""
    target_instrument_version_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.target_instrument_id) is not str:
            raise TypeError("explicit cited instrument id must be exactly str")
        if (
            type(self.target_instrument_version_ids) is not tuple
            or any(
                type(statute_id) is not str or not statute_id
                for statute_id in self.target_instrument_version_ids
            )
        ):
            raise TypeError(
                "explicit cited instrument versions must be exact strings"
            )


@dataclass(frozen=True, slots=True)
class _MetaClauseTemporalAnalysis:
    shape: MetaClauseTemporalShape
    effective_date: str = ""
    temporal_qualifier: str = ""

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
            "unresolved_commencement_candidate",
        }:
            raise ValueError("target-provision frame has an unknown action family")
        if self.rule_id != "meta_parse:target_provision_frame_v1":
            raise ValueError("target-provision frame has an unknown rule id")


@dataclass(frozen=True, slots=True)
class SplitTargetProvisionFrame:
    """A target frame whose source syntax spans two explicit AKN blocks."""

    head_char_start: int
    head_char_end: int
    continuation_char_start: int
    continuation_char_end: int
    action_family: str = "commencement_provision"
    rule_id: str = "meta_parse:split_target_provision_frame_v1"

    def __post_init__(self) -> None:
        if (
            type(self.head_char_start) is not int
            or self.head_char_start < 0
            or type(self.head_char_end) is not int
            or self.head_char_end <= self.head_char_start
        ):
            raise ValueError("split target frame requires a valid head span")
        if (
            type(self.continuation_char_start) is not int
            or self.continuation_char_start < 0
            or type(self.continuation_char_end) is not int
            or self.continuation_char_end <= self.continuation_char_start
        ):
            raise ValueError(
                "split target frame requires a valid continuation span"
            )
        if self.action_family != "commencement_provision":
            raise ValueError("split target frame has an unknown action family")
        if self.rule_id != "meta_parse:split_target_provision_frame_v1":
            raise ValueError("split target frame has an unknown rule id")


class EnactingFormulaOpeningKind(StrEnum):
    """Closed source roles for a standalone Finnish enacting opening."""

    PARLIAMENT_DECISION = "parliament_decision"
    GOVERNMENT_DECISION = "government_decision"
    GOVERNMENT_PRESENTATION = "government_presentation"
    MINISTRY_DECISION = "ministry_decision"
    MINISTRY_ASSERTION = "ministry_assertion"
    ASSIGNED_MINISTER_PRESENTATION = "assigned_minister_presentation"
    CHURCH_ASSEMBLY_DECISION = "church_assembly_decision"


@dataclass(frozen=True, slots=True)
class EnactingFormulaOpening:
    """A full-span parser witness for one non-operative formula opening."""

    surface_text: str
    kind: EnactingFormulaOpeningKind
    char_start: int
    char_end: int
    rule_id: str

    def __post_init__(self) -> None:
        if (
            type(self.surface_text) is not str
            or not self.surface_text
            or self.char_start != 0
            or self.char_end != len(self.surface_text)
        ):
            raise ValueError(
                "enacting formula opening requires an exact full-span surface"
            )
        expected_rule_id = {
            EnactingFormulaOpeningKind.PARLIAMENT_DECISION: (
                "meta_parse:enacting_opening_parliament_decision_v1"
            ),
            EnactingFormulaOpeningKind.GOVERNMENT_DECISION: (
                "meta_parse:enacting_opening_government_decision_v1"
            ),
            EnactingFormulaOpeningKind.GOVERNMENT_PRESENTATION: (
                "meta_parse:enacting_opening_government_presentation_v1"
            ),
            EnactingFormulaOpeningKind.MINISTRY_DECISION: (
                "meta_parse:enacting_opening_ministry_decision_v1"
            ),
            EnactingFormulaOpeningKind.MINISTRY_ASSERTION: (
                "meta_parse:enacting_opening_ministry_assertion_v1"
            ),
            EnactingFormulaOpeningKind.ASSIGNED_MINISTER_PRESENTATION: (
                "meta_parse:enacting_opening_assigned_minister_presentation_v1"
            ),
            EnactingFormulaOpeningKind.CHURCH_ASSEMBLY_DECISION: (
                "meta_parse:enacting_opening_church_assembly_decision_v1"
            ),
        }[self.kind]
        if self.rule_id != expected_rule_id:
            raise ValueError(
                "enacting formula opening kind and rule id disagree"
            )


def _is_closed_ministry_genitive(text: str) -> bool:
    """Recognize one bounded ministry name, not an arbitrary word sequence."""

    if not text or len(text) > 80:
        return False
    words = tuple(text.split())
    if len(words) == 1:
        word = words[0]
        return word.endswith("ministeriön") and word.isalpha()
    if len(words) != 3 or words[1] != "ja":
        return False
    first, _, last = words
    return (
        first.endswith("-")
        and first[:-1].isalpha()
        and last.endswith("ministeriön")
        and last.isalpha()
    )


def recognize_enacting_formula_opening(
    text: str,
) -> EnactingFormulaOpening | None:
    """Parse one closed, full-span non-operative enacting opening."""

    normalized = " ".join(text.split())
    if not normalized:
        return None
    if normalized == "Eduskunnan päätöksen mukaisesti":
        kind = EnactingFormulaOpeningKind.PARLIAMENT_DECISION
        rule_id = "meta_parse:enacting_opening_parliament_decision_v1"
    elif normalized in {
        "Valtioneuvoston päätöksen mukaisesti",
        "Valtioneuvoston päätöksen mukaisesti:",
    }:
        kind = EnactingFormulaOpeningKind.GOVERNMENT_DECISION
        rule_id = "meta_parse:enacting_opening_government_decision_v1"
    elif (
        normalized.startswith(
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty "
        )
        and (
            normalized.endswith(" esittelystä")
            or normalized.endswith(" esittelystä,")
        )
    ):
        normalized_presentation = normalized.removesuffix(",")
        presenter = normalized_presentation.removeprefix(
            "Valtioneuvoston päätöksen mukaisesti, joka on tehty "
        ).removesuffix(" esittelystä")
        if (
            not _is_closed_ministry_genitive(presenter)
        ):
            return None
        kind = EnactingFormulaOpeningKind.GOVERNMENT_PRESENTATION
        rule_id = "meta_parse:enacting_opening_government_presentation_v1"
    elif normalized.endswith("ministeriön päätöksen mukaisesti"):
        ministry = normalized.removesuffix(" päätöksen mukaisesti")
        if not _is_closed_ministry_genitive(ministry):
            return None
        kind = EnactingFormulaOpeningKind.MINISTRY_DECISION
        rule_id = "meta_parse:enacting_opening_ministry_decision_v1"
    elif normalized.endswith(
        " hallinnonalaan kuuluvia asioita käsittelemään määrätyn "
        "ministerin esittelystä"
    ):
        ministry = normalized.removesuffix(
            " hallinnonalaan kuuluvia asioita käsittelemään määrätyn "
            "ministerin esittelystä"
        )
        if not _is_closed_ministry_genitive(ministry):
            return None
        kind = EnactingFormulaOpeningKind.ASSIGNED_MINISTER_PRESENTATION
        rule_id = (
            "meta_parse:enacting_opening_assigned_minister_presentation_v1"
        )
    elif normalized == "Kirkolliskokouksen päätöksen mukaisesti":
        kind = EnactingFormulaOpeningKind.CHURCH_ASSEMBLY_DECISION
        rule_id = "meta_parse:enacting_opening_church_assembly_decision_v1"
    elif normalized.endswith(" on"):
        ministry = normalized.removesuffix(" on")
        ministry_words = tuple(ministry.split())
        if (
            not 1 <= len(ministry_words) <= 6
            or not ministry_words[-1].endswith("ministeriö")
            or any(
                not (char.isalpha() or char in {"-", " "})
                for char in ministry
            )
        ):
            return None
        kind = EnactingFormulaOpeningKind.MINISTRY_ASSERTION
        rule_id = "meta_parse:enacting_opening_ministry_assertion_v1"
    else:
        return None
    return EnactingFormulaOpening(
        surface_text=text,
        kind=kind,
        char_start=0,
        char_end=len(text),
        rule_id=rule_id,
    )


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


def _bounded_separator(
    text: str,
    left: _SurfaceToken,
    right: _SurfaceToken,
    *,
    punctuation: frozenset[str],
    allow_plain_space: bool,
) -> bool:
    """Account for one closed punctuation-or-space production gap."""

    gap = text[left.char_end : right.char_start]
    if not gap or len(gap) > 20:
        return False
    if gap.isspace():
        return allow_plain_space
    return gap.strip() in punctuation


def _version_qualifier_gaps_are_closed(
    text: str,
    tokens: tuple[_SurfaceToken, ...],
) -> bool:
    """Require every gap in a parsed version qualifier to be accounted for."""

    for left, right in zip(tokens, tokens[1:], strict=False):
        if left.text in {"(", "/"} or right.text in {")", "/"}:
            if not _bounded_optional_space(text, left, right):
                return False
        elif not _bounded_space(text, left, right):
            return False
    return True


def _commencement_target_suffix_is_closed(
    text: str,
    tokens: tuple[_SurfaceToken, ...],
    *,
    target_index: int,
    target_width: int,
    marker_index: int,
) -> bool:
    """Validate every character from a commencement target through ``:``."""

    target_end_index = target_index + target_width - 1
    if target_width == 2:
        compound_gap = text[
            tokens[target_index].char_end : tokens[target_index + 1].char_start
        ]
        if compound_gap != "-" and not (
            1 <= len(compound_gap) <= 20 and compound_gap.isspace()
        ):
            return False

    target_end = tokens[target_end_index]
    marker = tokens[marker_index]
    tail = tokens[target_end_index + 1 : marker_index]
    words = tuple(token.text for token in tail)
    if not words:
        return (
            marker.text == "seuraavasti"
            and _bounded_separator(
                text,
                target_end,
                marker,
                punctuation=frozenset({",", ":"}),
                allow_plain_space=True,
            )
        )
    if words == (":",):
        return (
            marker.text == "seuraavasti"
            and _bounded_optional_space(text, target_end, tail[0])
            and _bounded_space(text, tail[0], marker)
        )
    if words == ("näin",):
        return (
            marker.text == "kuuluvaksi"
            and _bounded_space(text, target_end, tail[0])
            and _bounded_space(text, tail[0], marker)
        )

    has_trailing_nain = words[-1] == "näin"
    qualifier_tokens = tail[:-1] if has_trailing_nain else tail
    qualifier_words = tuple(token.text for token in qualifier_tokens)
    if (
        len(qualifier_tokens) < 5
        or qualifier_words[:4]
        not in {
            ("sellaisena", "kuin", "se", "on"),
            ("sellaisina", "kuin", "ne", "ovat"),
        }
        or not _version_qualifier_is_complete(qualifier_words[4:])
    ):
        return False
    if not _bounded_separator(
        text,
        target_end,
        qualifier_tokens[0],
        punctuation=frozenset({","}),
        allow_plain_space=False,
    ):
        return False
    if not _version_qualifier_gaps_are_closed(text, qualifier_tokens):
        return False
    if has_trailing_nain:
        nain = tail[-1]
        return (
            marker.text == "kuuluvaksi"
            and _bounded_separator(
                text,
                qualifier_tokens[-1],
                nain,
                punctuation=frozenset({","}),
                allow_plain_space=False,
            )
            and _bounded_space(text, nain, marker)
        )
    return (
        marker.text == "seuraavasti"
        and _bounded_separator(
            text,
            qualifier_tokens[-1],
            marker,
            punctuation=frozenset({","}),
            # One Finlex publication omits the conventional comma before
            # ``seuraavasti`` (2021/582); the omission is an explicit closed
            # production, not silently discarded punctuation.
            allow_plain_space=True,
        )
    )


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


def _normalized_surface_statute_id(
    number: str,
    year: str,
    *,
    source_year: int | None,
) -> str:
    """Normalize one scanner-owned ``number/year`` citation when exact."""

    if (
        not number.isdigit()
        or not year.isdigit()
        or not 1 <= len(number) <= 4
        or not 2 <= len(year) <= 4
    ):
        return ""
    if len(year) == 4:
        return f"{year}/{int(number)}"
    if source_year is None:
        return ""
    short_year = int(year)
    century = (source_year // 100) * 100
    full_year = century + short_year
    if full_year > source_year:
        full_year -= 100
    return f"{full_year}/{int(number)}"


def _explicit_cited_instrument_subject(
    sentence: str,
    tokens: tuple[_SurfaceToken, ...],
    cue_index: int,
    *,
    source_year: int | None,
) -> _ExplicitCitedInstrumentSubject | None:
    """Recognize a cited instrument, optionally at one exact source version."""

    if cue_index < 6:
        return None

    version_ids: tuple[str, ...] = ()
    qualifier_start: int | None = None
    open_index = cue_index - 5
    if cue_index >= 15:
        qualifier_start = cue_index - 9
        qualifier = tokens[qualifier_start:cue_index]
        qualifier_words = tuple(token.text for token in qualifier)
        if qualifier_words[:6] == (
            "sellaisena",
            "kuin",
            "se",
            "on",
            "muutettuna",
            "lailla",
        ) and (
            qualifier_words[6].isdigit()
            and qualifier_words[7] == "/"
            and qualifier_words[8].isdigit()
        ):
            open_index = qualifier_start - 5
            if open_index < 0:
                return None
            close_paren = tokens[qualifier_start - 1]
            if (
                not _bounded_separator(
                    sentence,
                    close_paren,
                    qualifier[0],
                    punctuation=frozenset({","}),
                    allow_plain_space=False,
                )
                or not all(
                    _bounded_space(sentence, left, right)
                    for left, right in zip(
                        qualifier[:5],
                        qualifier[1:6],
                        strict=True,
                    )
                )
                or not _bounded_space(
                    sentence,
                    qualifier[5],
                    qualifier[6],
                )
                or not _bounded_optional_space(
                    sentence,
                    qualifier[6],
                    qualifier[7],
                )
                or not _bounded_optional_space(
                    sentence,
                    qualifier[7],
                    qualifier[8],
                )
                or not _bounded_separator(
                    sentence,
                    qualifier[8],
                    tokens[cue_index],
                    punctuation=frozenset({","}),
                    allow_plain_space=False,
                )
            ):
                return None
            version_id = _normalized_surface_statute_id(
                qualifier[6].text,
                qualifier[8].text,
                source_year=source_year,
            )
            version_ids = (version_id,) if version_id else ()

    if (
        open_index < 0
        or open_index + 5
        != (cue_index if qualifier_start is None else qualifier_start)
    ):
        return None
    open_paren, number, slash, year, close_paren = tokens[
        open_index : open_index + 5
    ]
    if (
        open_paren.text != "("
        or slash.text != "/"
        or close_paren.text != ")"
        or not number.text.isdigit()
        or not year.text.isdigit()
        or not 1 <= len(number.text) <= 4
        or not 2 <= len(year.text) <= 4
        or (
            qualifier_start is None
            and not _bounded_space(sentence, close_paren, tokens[cue_index])
        )
    ):
        return None
    citation_surface = sentence[open_paren.char_start : close_paren.char_end]
    if any(
        not (char.isdigit() or char in {"(", ")", "/"} or char.isspace())
        for char in citation_surface
    ):
        return None
    subject = sentence[: open_paren.char_start].rstrip()
    subject_words = subject.casefold().split()
    if not subject_words or tokens[0].char_start != 0:
        return None
    if subject_words[0].strip(".,:;()") in _SUBORDINATE_COMMENCEMENT_LEADS:
        return None
    first_word = subject_words[0].strip(".,:;()")
    last_word = subject_words[-1].strip(".,:;()")
    if not (
        first_word in _LAW_WIDE_INSTRUMENT_NOUNS
        or any(
            last_word.endswith(suffix)
            for suffix in _TARGET_INSTRUMENT_TITLE_SUFFIXES
        )
    ):
        return None
    return _ExplicitCitedInstrumentSubject(
        target_instrument_id=_normalized_surface_statute_id(
            number.text,
            year.text,
            source_year=source_year,
        ),
        target_instrument_version_ids=version_ids,
    )


@dataclass(frozen=True, slots=True)
class _AnaphoricProvisionCommencement:
    """Cue plus the chapter/section digits that cue already matched."""

    cue: CommencementCue
    provision: LegalAddress


def _recognize_anaphoric_provision_commencement(
    sentence: str,
) -> _AnaphoricProvisionCommencement | None:
    """Recognize ``Sen <chapter> luvun <section> § tulee kuitenkin voimaan``.

    The cue ends at ``voimaan``. ``kuitenkin`` is inside that span. The
    chapter and section are digit tokens of one to four characters.
    Those digits become the provision address. They are not stored on
    the cue. ``vasta`` is a later temporal infix, not part of the cue.
    """

    tokens = _surface_tokens(sentence)
    if len(tokens) < 8 or tokens[0].char_start != 0 or tokens[0].text != "sen":
        return None
    chapter, luvun, section, section_mark, tulee, kuitenkin, voimaan = tokens[1:8]
    if (
        not chapter.text.isdigit()
        or not 1 <= len(chapter.text) <= 4
        or luvun.text != "luvun"
        or not section.text.isdigit()
        or not 1 <= len(section.text) <= 4
        or section_mark.text != "§"
        or tulee.text != "tulee"
        or kuitenkin.text != "kuitenkin"
        or voimaan.text != "voimaan"
    ):
        return None
    if not all(
        _bounded_space(sentence, left, right)
        for left, right in zip(tokens[:7], tokens[1:8], strict=True)
    ):
        return None
    return _AnaphoricProvisionCommencement(
        cue=CommencementCue(
            char_start=tokens[0].char_start,
            char_end=voimaan.char_end,
            scope=MetaClauseScope.TARGET_PROVISION,
            rule_id="meta_parse:commencement_target_provision",
        ),
        provision=LegalAddress(
            path=(
                ("chapter", chapter.text),
                ("section", section.text),
            )
        ),
    )


def _anaphoric_provision_commencement_cue(
    sentence: str,
) -> CommencementCue | None:
    recognized = _recognize_anaphoric_provision_commencement(sentence)
    if recognized is None:
        return None
    return recognized.cue


def _cue_is_anaphoric_provision_commencement(
    sentence: str,
    cue: CommencementCue,
) -> bool:
    closed = _anaphoric_provision_commencement_cue(sentence)
    if closed is None:
        return False
    return (
        cue.char_start == closed.char_start
        and cue.char_end == closed.char_end
        and cue.scope is closed.scope
        and cue.rule_id == closed.rule_id
        and not cue.target_instrument_id
        and not cue.target_instrument_version_ids
    )


def recognize_commencement_cue(
    sentence: str,
    *,
    source_year: int | None = None,
) -> CommencementCue | None:
    """Parse one of the closed Finnish commencement-subject productions.

    The scanner owns subject scope and the end of ``tulee|tulevat|tuli voimaan`` in
    one pass.  It replaces the former three regex recognizers so scope and
    temporal-shape lowering cannot select different surface matches.
    """

    closed_provision = _anaphoric_provision_commencement_cue(sentence)
    if closed_provision is not None:
        return closed_provision
    tokens = _surface_tokens(sentence)
    for cue_index, token in enumerate(tokens[:-1]):
        voimaan = tokens[cue_index + 1]
        if (
            token.text not in {"tulee", "tulevat", "tuli"}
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
                        target_frame = recognize_target_provision_frame(
                            target_prefix
                        )
                        scope = (
                            MetaClauseScope.TARGET_PROVISION
                            if (
                                target_frame is not None
                                and target_frame.action_family
                                != "unresolved_commencement_candidate"
                            )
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

        if _law_wide_subject_is_closed(sentence, tokens, cue_index):
            return CommencementCue(
                char_start=tokens[0].char_start,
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
        cited_subject = _explicit_cited_instrument_subject(
            sentence,
            tokens,
            cue_index,
            source_year=source_year,
        )
        if cited_subject is not None:
            return CommencementCue(
                char_start=0,
                char_end=voimaan.char_end,
                scope=MetaClauseScope.TARGET_INSTRUMENT,
                rule_id="meta_parse:commencement_target_instrument",
                target_instrument_id=(
                    cited_subject.target_instrument_id
                ),
                target_instrument_version_ids=(
                    cited_subject.target_instrument_version_ids
                ),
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
    if (
        marker_index != len(tokens) - 2
        or not _bounded_optional_space(
            text,
            tokens[marker_index],
            tokens[-1],
        )
        or (
            text[tokens[-1].char_end :]
            and not text[tokens[-1].char_end :].isspace()
        )
    ):
        return None
    target_candidate = next(
        (
            (index, width)
            for index in range(marker_index - 1, -1, -1)
            if (
                width := (
                    1
                    if tokens[index].text
                    in {
                        "voimaantulosäännös",
                        "voimaantulosäännöksen",
                    }
                    else (
                        2
                        if (
                            tokens[index].text == "voimaantulo"
                            and index + 1 < marker_index
                            and tokens[index + 1].text
                            in {"säännös", "säännöksen"}
                        )
                        else 0
                    )
                )
            )
            and _commencement_target_tail_is_bound(
                tokens[index + width : marker_index]
            )
        ),
        None,
    )
    if target_candidate is not None:
        target_index, target_width = target_candidate
        has_negation = any(
            token.text == "ei"
            for token in tokens[:marker_index]
        )
        has_coordinated_predecessor = (
            target_index > 0
            and tokens[target_index - 1].text in {"ja", "sekä", "tai"}
        )
        if not has_negation and not has_coordinated_predecessor:
            action_family = (
                "commencement_provision"
                if _commencement_target_suffix_is_closed(
                    text,
                    tokens,
                    target_index=target_index,
                    target_width=target_width,
                    marker_index=marker_index,
                )
                else "unresolved_commencement_candidate"
            )
            return TargetProvisionFrame(
                char_start=tokens[target_index].char_start,
                char_end=tokens[-1].char_end,
                action_family=action_family,
            )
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
    return None


def recognize_split_target_provision_frame(
    head_text: str,
    continuation_text: str,
) -> SplitTargetProvisionFrame | None:
    """Recognize the closed two-block version-qualifier production.

    Both returned spans address the actual block surfaces.  The recognizer
    does not fabricate a marker for the head or a target noun for the
    continuation; the comma at the XML block boundary is part of the grammar.
    """

    head_tokens = _surface_tokens(head_text)
    continuation_tokens = _surface_tokens(continuation_text)
    if not head_tokens or len(continuation_tokens) < 7:
        return None

    target_index = len(head_tokens) - 1
    target_width = 1
    if head_tokens[target_index].text not in {
        "voimaantulosäännös",
        "voimaantulosäännöksen",
    }:
        if (
            len(head_tokens) < 2
            or head_tokens[-2].text != "voimaantulo"
            or head_tokens[-1].text
            not in {
                "säännös",
                "säännöksen",
            }
        ):
            return None
        target_index = len(head_tokens) - 2
        target_width = 2
        compound_gap = head_text[
            head_tokens[target_index].char_end :
            head_tokens[target_index + 1].char_start
        ]
        if compound_gap != "-" and not (
            1 <= len(compound_gap) <= 20 and compound_gap.isspace()
        ):
            return None

    target_end = head_tokens[target_index + target_width - 1]
    if (
        head_text[target_end.char_end :] != ","
        or any(
            token.text == "ei"
            for token in head_tokens[:target_index]
        )
        or (
            target_index > 0
            and head_tokens[target_index - 1].text
            in {"ja", "sekä", "tai"}
        )
    ):
        return None

    marker = continuation_tokens[-2]
    colon = continuation_tokens[-1]
    qualifier_tokens = continuation_tokens[:-2]
    qualifier_words = tuple(token.text for token in qualifier_tokens)
    if (
        marker.text != "seuraavasti"
        or colon.text != ":"
        or len(qualifier_tokens) < 5
        or qualifier_words[:4]
        not in {
            ("sellaisena", "kuin", "se", "on"),
            ("sellaisina", "kuin", "ne", "ovat"),
        }
        or not _version_qualifier_is_complete(qualifier_words[4:])
        or continuation_text[: qualifier_tokens[0].char_start].strip()
        or (
            continuation_text[colon.char_end :]
            and not continuation_text[colon.char_end :].isspace()
        )
        or not _version_qualifier_gaps_are_closed(
            continuation_text,
            qualifier_tokens,
        )
        or not _bounded_separator(
            continuation_text,
            qualifier_tokens[-1],
            marker,
            punctuation=frozenset({","}),
            allow_plain_space=False,
        )
        or not _bounded_optional_space(
            continuation_text,
            marker,
            colon,
        )
    ):
        return None

    return SplitTargetProvisionFrame(
        head_char_start=head_tokens[target_index].char_start,
        head_char_end=len(head_text),
        continuation_char_start=qualifier_tokens[0].char_start,
        continuation_char_end=colon.char_end,
    )


def _commencement_target_tail_is_bound(
    tail: tuple[_SurfaceToken, ...],
) -> bool:
    """Prove that a commencement noun is the target head, not a mention.

    The whole-provision family closes immediately, through the drafting adverb
    ``näin``, or through the conventional ``sellaisena|sellaisina kuin ...``
    version qualifier.  A following provision facet or subordinate noun phrase
    therefore cannot masquerade as a whole commencement-provision target.
    """

    words = tuple(token.text for token in tail)
    if not words or words in {("näin",), (":",)}:
        return True
    if words[-1] == "näin":
        words = words[:-1]
    if len(words) < 5 or words[:4] not in {
        ("sellaisena", "kuin", "se", "on"),
        ("sellaisina", "kuin", "ne", "ovat"),
    }:
        return False
    return _version_qualifier_is_complete(words[4:])


def _version_qualifier_is_complete(words: tuple[str, ...]) -> bool:
    """Parse one closed ``sellaisena kuin`` source-version qualifier."""

    locative_instruments = frozenset(
        {
            "asetuksessa",
            "laissa",
            "päätöksessä",
        }
    )
    qualifier = words
    if (
        len(qualifier) >= 5
        and qualifier[-1] == ")"
        and qualifier[-2].isdigit()
        and qualifier[-3] == "/"
        and qualifier[-4].isdigit()
        and qualifier[-5] == "("
    ):
        qualifier = qualifier[:-5]
    elif (
        len(qualifier) >= 3
        and qualifier[-1].isdigit()
        and qualifier[-2] == "/"
        and qualifier[-3].isdigit()
    ):
        qualifier = qualifier[:-3]
    if qualifier in {
        ("asetuksessa",),
        ("laissa",),
        ("päätöksessä",),
        ("valtioneuvoston", "asetuksessa"),
    }:
        return True
    if (
        len(qualifier) == 6
        and qualifier[0].isdigit()
        and qualifier[1] == "päivänä"
        and qualifier[3].isdigit()
        and qualifier[4] == "annetussa"
        and qualifier[5] in locative_instruments
    ):
        date_text = " ".join(qualifier[:4])
        date_match = match_fi_date(
            date_text,
            forms={FiDateForm.ESSIVE},
            tolerate_finlex_typos=True,
        )
        return (
            date_match is not None
            and date_match.start == 0
            and date_match.end == len(date_text)
        )
    return False


def recognize_affected_document_target_provision_frame(
    text_after_affected_document: str,
) -> TargetProvisionFrame | None:
    """Recognize a target bound immediately after an AKN affectedDocument.

    The caller supplies only the structurally delimited text following the
    affected-document element.  The target noun may follow directly or after
    the closing parenthesis of the citation; any intervening legal noun means
    that the affected document is not proved to be the amended instrument.
    """

    frame = recognize_target_provision_frame(text_after_affected_document)
    if (
        frame is None
        or frame.action_family != "commencement_provision"
    ):
        return None
    lead = tuple(
        token.text
        for token in _surface_tokens(text_after_affected_document)
        if token.char_end <= frame.char_start
    )
    if lead not in {(), (")",)}:
        return None
    raw_lead = text_after_affected_document[: frame.char_start]
    if raw_lead.strip() not in {"", ")"}:
        return None
    return frame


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
    date_match = match_fi_date(
        cue_tail,
        forms={FiDateForm.ESSIVE},
        tolerate_finlex_typos=True,
    )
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
    # The closed anaphoric provision cue stores a date when its infix is
    # exactly the token ``jo`` and the suffix is empty or ``.``.
    if (
        between == "jo"
        and suffix in ("", ".")
        and _cue_is_anaphoric_provision_commencement(sentence, cue)
    ):
        return _MetaClauseTemporalAnalysis(
            MetaClauseTemporalShape.SIMPLE_FIXED_DATE,
            date_match.value.isoformat(),
            temporal_qualifier="jo",
        )
    return _MetaClauseTemporalAnalysis(
        MetaClauseTemporalShape.COMPLEX_OR_PHASED
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


COMBINED_COMMENCEMENT_EXPIRY_SPLIT_RULE_ID = (
    "fi.johtolause.meta_parse.combined_commencement_expiry.v1"
)
_COMBINED_COMMENCEMENT_EXPIRY_SPLIT_RE = compile_classifier_regex(
    r"\s+ja\s+on\s+voimassa\s+",
    classifier_id="fi.johtolause.meta_parse.combined_commencement_expiry_split",
    required_literals=("on voimassa",),
)
_COMMENCEMENT_PREFIX_RE = compile_classifier_regex(
    r"\btulee\s+voimaan\b",
    classifier_id="fi.johtolause.meta_parse.combined_commencement_prefix",
    required_literals=("tulee", "voimaan"),
)


def _combined_commencement_expiry_fragments(
    sentence: str,
) -> tuple[str, ...] | None:
    """Split one sentence that states commencement and validity together."""

    for match in _COMBINED_COMMENCEMENT_EXPIRY_SPLIT_RE.finditer(sentence):
        prefix = sentence[: match.start()].strip()
        suffix = sentence[match.end() :].strip()
        if (
            prefix
            and suffix
            and _COMMENCEMENT_PREFIX_RE.search(prefix) is not None
        ):
            # Keep the full sentence for the expiry fragment.  The fixed-term
            # extractor needs the same-sentence commencement, duration, and
            # decree-set context that the unsplit sentence provided; the
            # fragment is only a classification split, not a text rewrite.
            return (prefix, sentence)
    return None


def extract_meta_surface_clauses(
    text: str,
    *,
    source_year: int | None = None,
    split_combined_commencement_expiry: bool = False,
) -> list[SurfaceMetaClause]:
    """Extract meta/effect clauses from johtolause text as SurfaceMetaClause nodes.

    Handles:
    - Commencement: "Tämä laki tulee voimaan..."
    - Expiry: "Tämä laki on voimassa [until date]..."
    - Transition/applicability: siirtymäsäännös provisions
    - Delegation: valtuutus provisions

    Returns an empty list for purely structural johtolause text or empty input.

    The SurfaceWitness rule_id carries "meta_parse:<meta_kind>" for traceability.

    ``split_combined_commencement_expiry`` opts into observing both clauses
    when one sentence states commencement and validity together.  The default
    preserves the single-classification behaviour used by the effective-date
    authority and other consumers.
    """
    if not text:
        return []

    sentences = _SENTENCE_SPLIT.split(text)
    result: list[SurfaceMetaClause] = []
    previous_rule_id = ""

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        fragments = (
            _combined_commencement_expiry_fragments(sentence)
            if split_combined_commencement_expiry
            else None
        )
        for fragment in fragments or (sentence,):
            matched = False
            for meta_kind, pattern, pattern_rule_id in _META_PATTERNS:
                if not pattern.search(fragment):
                    continue
                if (
                    pattern_rule_id == SPECIAL_RIGHT_CONTINUATION_RULE_ID
                    and previous_rule_id != SPECIAL_RIGHT_GRANT_RULE_ID
                ):
                    continue
                # meta_kind is a MetaClauseKind enum from _META_PATTERNS
                anaphoric = (
                    _recognize_anaphoric_provision_commencement(fragment)
                    if meta_kind is MetaClauseKind.COMMENCEMENT
                    else None
                )
                cue = (
                    anaphoric.cue
                    if anaphoric is not None
                    else (
                        recognize_commencement_cue(
                            fragment,
                            source_year=source_year,
                        )
                        if meta_kind is MetaClauseKind.COMMENCEMENT
                        else None
                    )
                )
                if (
                    meta_kind is MetaClauseKind.COMMENCEMENT
                    and cue is None
                    and any(
                        token.text == "tulevat"
                        for token in _surface_tokens(fragment)
                    )
                ):
                    # Plural ``tulevat voimaan`` sentences are only admitted
                    # through a closed subject production.  Generic plural
                    # schedules (for example enumerated later laws) remain
                    # outside this parser's authority and retain their legacy
                    # owner instead of becoming a blocking unresolved clause.
                    continue
                scope = _meta_clause_scope(meta_kind, cue)
                witness_rule_id = (
                    cue.rule_id
                    if cue is not None
                    else pattern_rule_id
                )
                witness = SurfaceWitness(rule_id=witness_rule_id)
                temporal = _meta_clause_temporal_analysis(
                    meta_kind,
                    fragment,
                    cue,
                )
                result.append(
                    SurfaceMetaClause(
                        kind=meta_kind,
                        text=fragment,
                        witness=witness,
                        scope=scope,
                        temporal_shape=temporal.shape,
                        effective_date=temporal.effective_date,
                        target_instrument_id=(
                            cue.target_instrument_id
                            if cue is not None
                            else ""
                        ),
                        target_instrument_version_ids=(
                            cue.target_instrument_version_ids
                            if cue is not None
                            else ()
                        ),
                        provision=(
                            anaphoric.provision
                            if anaphoric is not None
                            else None
                        ),
                        temporal_qualifier=temporal.temporal_qualifier,
                    )
                )
                previous_rule_id = witness_rule_id
                matched = True
                break  # one classification per fragment
            if not matched:
                previous_rule_id = ""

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
    if (
        target_frame is None
        or target_frame.action_family
        == "unresolved_commencement_candidate"
    ):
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
