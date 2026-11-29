"""Raw-tape no-silent-drop totality predicate (warn-only telemetry).

A totality check that, at end of parse, looks for every raw OPERATIVE label that
is NOT owned by an exact emitted target (or a typed broad-target witness) AND NOT
shielded by a benign annotation/sentinel span, and flags it as a candidate DROP.

Design (mirrors the established whitelist-audit requirements):
  1. Operates on the RAW token tape (NOT the filtered/annotated stream), so an
     annotation that hides a real operative span cannot mask a drop. Parser
     witness spans index the filtered stream; broad-target witnesses are projected
     back to raw-tape coordinates through the filtered->raw position map.
  2. UNIT-AGNOSTIC operative label: a NUM [LETTER] immediately followed by a
     structural-noun cat (PYKALA/LUKU/MOMENTTI/KOHTA/ALAKOHTA/OSA/LIITE/NIMIKE/
     OTSIKKO) -- NOT a section-only notion.
  3. For each SKIP_CATS annotation span and the ""-sentinel qualifier spans /
     title-suffix CITATION spans / END_SENTINEL trailing content, apply benign
     guards: an operative label that is structurally PART OF a benign span is NOT
     a drop. An operative-continuation ``sekä|ja NUM <struct>`` that leaks PAST a
     benign span boundary and produces no op IS a drop.
  4. Accounts labels through exact typed targets. A broad emitted appendix op
     may additionally own child selectors inside its own witness span; generic
     surface-parser consumption never authorizes coverage.

This is a pure measure-only function. It has no effect on a parse.
``parse_clause`` passes the exact typed operation list it has already produced, so
the raw-tape audit does not recursively invoke a second compiler. Standalone
``predicate`` callers still parse once with totality OFF to obtain that same typed
waist. ``parse_clause`` receives an explicit :class:`ParseTotalityPolicy`: the
low-level parser defaults to ``off``; the production frontend compiler explicitly
carries a deterministic ``sampled`` policy, while corpus characterization and CI
use ``full``. Environment variables are interpreted only by CLI adapters, never
by this parser module. On a flagged drop the caller emits typed coverage and
residual rows plus the compatibility ``silent_drop`` residual; the predicate
itself never raises a parse-affecting error.

``predicate(text) -> (list[FlaggedDrop], n_ops)``. ``n_ops`` lets a corpus harness
separate true silent-DROPs (``n_ops > 0``: an op was produced but a sibling target
was lost) from whole-clause DECLINES (``n_ops == 0``: a different, already-loud
failure mode).

ENFORCING-POSTCONDITION STATUS (hard-raise, NO-GO as of this measurement). The
predicate stays WARN-ONLY. The contested benign FALSE-POSITIVE class --
corrigendum-footnote section labels leaking out of ``<authorialNote>`` spans -- is
now CLEARED at the extraction layer (``get_johtolause`` strips authorialNote
footnotes; 78 flags / 17 sids cleared). With that gone, the predicate's residual is
FP-clean on its known classes (corrigendum cleared; container / appendix-table-part
/ sub-ref / nojalla / move-destination all guarded). BUT the candidate-drop corpus
still carries ~1.6k flags across ~440 sids that are GENUINE silent drops (the
both-parser drop tail), NOT false positives. Promoting to an enforced postcondition
(raise / fail on any fire) would therefore reject ~440 real-drop statutes -- the
blocker is the unfixed TP drop set, which must be RECOVERED in the parser (not
guarded away; suppressing a real drop is forbidden), not a residual FP class.
Hard-raise becomes GO only once that drop tail is driven to ~0.
"""

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Sequence

from lawvm.core.recognizer import Cursor, Scanner
from lawvm.finland.johtolause.grammar.tail import (
    NonNominativePostfixSection,
    recognize_whole_section_postfix_chapter,
)
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.types import ParsedOp
from lawvm.finland.johtolause.scan import (
    AnnotatedStream,
    annotate_end_sentinels,
    annotate_formal_title_suffix,
    annotate_jolloin,
    annotate_provenance,
    annotate_punct,
    annotate_qualifiers,
    annotate_reinstatement,
    annotate_statute_citations,
    annotate_statute_names,
    _remap_annotation,
)
from lawvm.finland.johtolause.sentinels import SKIP_CATS
from lawvm.core.regex_safety import compile_classifier_regex

# Unit-agnostic structural-noun cats that make a preceding NUM[LETTER] an
# operative label.
_STRUCT_NOUNS: frozenset[str] = frozenset(
    {"PYKALA", "LUKU", "MOMENTTI", "KOHTA", "ALAKOHTA", "OSA", "LIITE", "NIMIKE", "OTSIKKO"}
)
_CONT_CONJ: frozenset[str] = frozenset({"CONJ"})  # sekä / ja / tai lemma carried by CONJ
_SUBREF_STRUCTS: frozenset[str] = frozenset({"MOMENTTI", "KOHTA", "ALAKOHTA"})
_MOVE_VERB_PREFIXES: tuple[str, ...] = ("siirre", "siirty", "siirret")
_WS_RE = compile_classifier_regex(r"\s+", classifier_id="finland.johtolause.totality.WS_RE", enable_prefilter=False)

# These recognizers resolve a descendant from a prior verb group when the
# operative phrase names the host only anaphorically (``pykälään uusi ...`` or
# ``momenttiin uusi ...``).  The raw-tape predicate cannot recover that host by
# proximity: the typed operation and its witness are the only owner of the
# relation.  Keep this allow-list narrow; it is a coverage-accounting seam, not
# a second surface recognizer.
_ANAPHORIC_DESCENDANT_RULES: frozenset[str] = frozenset(
    {"fi.anaphoric_pykala_ill", "fi.anaphoric_momentti_ill"}
)

# ── Typed parse-totality policy and accounting rows ───────────────────────────
#
# The predicate is intentionally not an ambient parser mode. ``parse_clause``
# defaults to OFF, and the production frontend explicitly supplies SAMPLED. FULL
# reproduces the historical all-clauses predicate behavior for corpus/CI runs.
# The policy identity is carried in every relevant parse cache key.


class ParseTotalityMode(StrEnum):
    OFF = "off"
    SAMPLED = "sampled"
    FULL = "full"


class ParseTotalityCoverageStatus(StrEnum):
    OFF = "off"
    SAMPLED_OUT = "sampled_out"
    CHECKED_CLEAN = "checked_clean"
    CHECKED_RESIDUALS = "checked_residuals"
    CHECK_ERROR = "check_error"


class ParseTotalityResidualKind(StrEnum):
    SILENT_DROP = "silent_drop"
    CHECK_ERROR = "totality_check_error"


#: Production sampling cadence: 1-in-N parses runs the predicate. N=64 keeps the
#: amortised hot-path overhead at ~1/64 of the ~2x predicate cost (about +1.5%).
_DEFAULT_SAMPLE_RATE = 64


@dataclass(frozen=True, slots=True)
class ParseTotalitySelection:
    source_hash: str
    selected: bool
    sample_bucket: int


@dataclass(frozen=True, slots=True)
class ParseTotalityPolicy:
    """Typed policy for the raw-tape no-silent-drop check.

    ``cache_key_fragment`` is part of parse-result and cited-scope cache identity:
    a result produced under OFF must never satisfy a SAMPLED or FULL request.
    """

    mode: ParseTotalityMode = ParseTotalityMode.OFF
    sample_rate: int = _DEFAULT_SAMPLE_RATE

    def __post_init__(self) -> None:
        mode = self.mode
        if isinstance(mode, str):
            try:
                mode = ParseTotalityMode(mode)
            except ValueError as exc:
                raise ValueError(
                    "parse totality mode must be one of: off, sampled, full"
                ) from exc
        if not isinstance(mode, ParseTotalityMode):
            raise TypeError("mode must be ParseTotalityMode")
        if not isinstance(self.sample_rate, int) or isinstance(self.sample_rate, bool):
            raise TypeError("sample_rate must be an integer")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        object.__setattr__(self, "mode", mode)
        if mode is not ParseTotalityMode.SAMPLED:
            object.__setattr__(self, "sample_rate", 1)

    def selection(self, text: str) -> ParseTotalitySelection:
        if not isinstance(text, str):
            raise TypeError("text must be str")
        source_hash = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        if self.mode is ParseTotalityMode.OFF:
            return ParseTotalitySelection(
                source_hash=source_hash,
                selected=False,
                sample_bucket=0,
            )
        if self.mode is ParseTotalityMode.FULL:
            return ParseTotalitySelection(
                source_hash=source_hash,
                selected=True,
                sample_bucket=0,
            )
        bucket = int.from_bytes(
            hashlib.sha256(text.encode("utf-8")).digest()[:8], "big"
        ) % self.sample_rate
        return ParseTotalitySelection(
            source_hash=source_hash,
            selected=bucket == 0,
            sample_bucket=bucket,
        )

    def should_check(self, text: str) -> bool:
        """Compatibility view over :meth:`selection`."""

        return self.selection(text).selected

    def cache_key_fragment(self) -> str:
        if self.mode is ParseTotalityMode.SAMPLED:
            return f"parse_totality=sampled:{self.sample_rate}"
        return f"parse_totality={self.mode.value}"


@dataclass(frozen=True, slots=True)
class ParseTotalityCoverageRow:
    policy_key: str
    mode: ParseTotalityMode
    source_hash: str
    selected: bool
    checked: bool
    coverage_status: ParseTotalityCoverageStatus
    sample_rate: int
    sample_bucket: int
    predicate_op_count: int = 0
    residual_count: int = 0

    def to_detail(self) -> dict[str, str | int | bool]:
        return {
            "policy_key": self.policy_key,
            "mode": self.mode.value,
            "source_hash": self.source_hash,
            "selected": self.selected,
            "checked": self.checked,
            "coverage_status": self.coverage_status.value,
            "sample_rate": self.sample_rate,
            "sample_bucket": self.sample_bucket,
            "predicate_op_count": self.predicate_op_count,
            "residual_count": self.residual_count,
        }


@dataclass(frozen=True, slots=True)
class ParseTotalityResidualRow:
    residual_kind: ParseTotalityResidualKind
    reason_code: str
    source_hash: str
    source_text: str = ""
    position_start: int = -1
    position_end: int = -1
    unmatched_labels: tuple[str, ...] = ()
    error: str = ""

    def to_detail(self) -> dict[str, str | int | tuple[str, ...]]:
        return {
            "residual_kind": self.residual_kind.value,
            "reason_code": self.reason_code,
            "source_hash": self.source_hash,
            "source_text": self.source_text,
            "position_start": self.position_start,
            "position_end": self.position_end,
            "unmatched_labels": self.unmatched_labels,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class ParseTotalityEvaluation:
    coverage: ParseTotalityCoverageRow
    residuals: tuple[ParseTotalityResidualRow, ...] = ()


PARSE_TOTALITY_OFF = ParseTotalityPolicy(mode=ParseTotalityMode.OFF)
PARSE_TOTALITY_SAMPLED = ParseTotalityPolicy(mode=ParseTotalityMode.SAMPLED)
PARSE_TOTALITY_FULL = ParseTotalityPolicy(mode=ParseTotalityMode.FULL)

# Compatibility aliases for existing typed callers. The canonical vocabulary is
# OFF / SAMPLED / FULL; ``TOTALITY_ALWAYS`` is an alias, not a fourth mode.
TotalityPolicy = ParseTotalityPolicy
TOTALITY_OFF = PARSE_TOTALITY_OFF
TOTALITY_SAMPLED = PARSE_TOTALITY_SAMPLED
TOTALITY_ALWAYS = PARSE_TOTALITY_FULL


@dataclass(frozen=True)
class RawAnnSpan:
    """A scan annotation span lifted to raw-tape coordinates."""

    start: int  # raw-tape inclusive
    end: int    # raw-tape exclusive
    kind: str
    sentinel_cat: str  # "" for pure-removal qualifiers; SKIP_CATS member otherwise


@dataclass(frozen=True)
class OperativeLabel:
    """A NUM[LETTER]<struct> operative label run in raw-tape coordinates."""

    num_idx: int        # index of the leading NUM token
    struct_idx: int     # index of the structural-noun token
    end: int            # one-past struct (exclusive)
    label: str          # e.g. "69j", "3" (luku), normalized lowercase no-space
    struct_cat: str


@dataclass(frozen=True)
class FlaggedDrop:
    """A candidate silent drop: an uncovered, non-benign operative label."""

    label: OperativeLabel
    reason: str          # why flagged (e.g. "uncovered_operative")
    source_text: str


@dataclass(frozen=True, slots=True)
class SectionHostKey:
    """Exact structural host available on both raw and emitted target lanes."""

    part: str
    chapter: str
    section: str


@dataclass(frozen=True, slots=True)
class DescendantTargetKey:
    """One emitted descendant coordinate that may account for one raw label."""

    host: SectionHostKey
    struct_cat: str
    label: str


@dataclass(frozen=True, slots=True)
class AnaphoricDescendantWitness:
    """Typed raw-token ownership for an anaphoric descendant operation.

    ``raw_indices`` is projected from the emitted operation's filtered-stream
    witness.  It is deliberately paired with the operation's exact descendant
    coordinate and rule id: a bare source span never certifies coverage.
    """

    raw_indices: frozenset[int]
    host: SectionHostKey
    struct_cat: str
    label: str
    rule_id: str


@dataclass(frozen=True, slots=True)
class PrimaryTargetKey:
    """One exact normalized structural path for an emitted primary unit."""

    path: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class FilteredRawCoverage:
    """Raw-token coverage plus the exact granularity owned by produced ops."""

    appendix_owned_raw: frozenset[int]
    n_ops: int
    primary_targets: frozenset[PrimaryTargetKey]
    section_labels: frozenset[str]
    descendant_targets: frozenset[DescendantTargetKey]
    anaphoric_descendant_witnesses: tuple[AnaphoricDescendantWitness, ...]
    has_appendix_op: bool


def _normalize(text: str) -> str:
    return _WS_RE.sub("", text).lower()


def _raw_annotations(tokens: list[Token]) -> list[RawAnnSpan]:
    """Reproduce scan.apply_annotations' annotation set in RAW-TAPE coordinates.

    Returns every scan Annotation (phase1 in raw coords + phase2 remapped to raw)
    so the predicate can ask, for any raw token index, which benign span covers it.
    """
    cite_anns = annotate_statute_citations(tokens)
    name_anns = annotate_statute_names(tokens, cite_anns)
    phase1 = cite_anns + name_anns
    view, view_to_raw = AnnotatedStream(
        tokens=tokens, annotations=phase1
    ).structural_view_with_map()

    phase2_v = (
        annotate_formal_title_suffix(view)
        + annotate_provenance(view)
        + annotate_reinstatement(view)
        + annotate_jolloin(view)
        + annotate_qualifiers(view)
        + annotate_end_sentinels(view)
        + annotate_punct(view)
    )
    phase2_raw = [_remap_annotation(a, view_to_raw) for a in phase2_v]

    return [
        RawAnnSpan(
            start=a.span.start, end=a.span.end, kind=a.kind, sentinel_cat=a.sentinel_cat
        )
        for a in (phase1 + phase2_raw)
    ]


def _filtered_to_raw_coverage(
    text: str,
    raw_tokens: list[Token],
    *,
    parsed_ops: Sequence[ParsedOp],
) -> FilteredRawCoverage:
    """Compute raw coverage and the target granularity owned by produced ops.

    The parser's witness source_spans index into the FILTERED stream
    (apply_annotations output). We rebuild that stream's view->raw map so typed
    broad appendix-op witness spans can own their raw child selectors.
    """
    # Rebuild the filtered stream + a filtered->raw position map by re-running the
    # same phase pipeline (structural_view_with_map gives the final-view map).
    cite_anns = annotate_statute_citations(raw_tokens)
    name_anns = annotate_statute_names(raw_tokens, cite_anns)
    phase1 = cite_anns + name_anns
    view, view_to_raw = AnnotatedStream(
        tokens=raw_tokens, annotations=phase1
    ).structural_view_with_map()
    phase2_v = (
        annotate_formal_title_suffix(view)
        + annotate_provenance(view)
        + annotate_reinstatement(view)
        + annotate_jolloin(view)
        + annotate_qualifiers(view)
        + annotate_end_sentinels(view)
        + annotate_punct(view)
    )
    phase2_raw = [_remap_annotation(a, view_to_raw) for a in phase2_v]
    all_anns = phase1 + phase2_raw
    _, filtered_to_raw = AnnotatedStream(
        tokens=raw_tokens, annotations=all_anns
    ).structural_view_with_map()

    # n_ops + produced op-label set from the full pipeline. The label set is the
    # witness-fidelity guard: a label that IS already a produced op-target but
    # whose RAW tokens are uncovered is a re-mention (provenance `niistä N §
    # sellaisina kuin ne ovat`, range-expansion witness gap), NOT a drop.
    # ``parse_clause`` already owns a typed operation list before it evaluates
    # totality. Consume that exact waist instead of re-running the whole parser
    # merely to reconstruct the same targets.
    _ops = parsed_ops
    n_ops = len(_ops)
    appendix_owned_raw: set[int] = set()
    for op in _ops:
        if (
            op.kind != "A"
            or op.witness is None
            or op.witness.source_span is None
        ):
            continue
        start, end = op.witness.source_span
        for filtered_idx in range(start, end):
            if 0 <= filtered_idx < len(filtered_to_raw):
                raw_start, raw_end = filtered_to_raw[filtered_idx]
                appendix_owned_raw.update(range(raw_start, raw_end))
    primary_leaf_kind = {
        "P": "section",
        "L": "chapter",
        "O": "part",
        "N": "title",
        "A": "appendix",
    }
    primary_targets: set[PrimaryTargetKey] = set()
    for op in _ops:
        leaf_kind = primary_leaf_kind.get(op.kind)
        if not op.number or leaf_kind is None:
            continue
        path: list[tuple[str, str]] = []
        if op.part and leaf_kind != "part":
            path.append(("part", _normalize(op.part)))
        if op.chapter and leaf_kind not in {"part", "chapter"}:
            path.append(("chapter", _normalize(op.chapter)))
        path.append((leaf_kind, _normalize(op.number)))
        primary_targets.add(
            PrimaryTargetKey(
                path=tuple(path),
            )
        )
    section_labels = frozenset(
        _normalize(op.number) for op in _ops if op.number and op.kind == "P"
    )
    descendant_targets: set[DescendantTargetKey] = set()
    for op in _ops:
        if not op.number:
            continue
        host = SectionHostKey(
            part=_normalize(op.part),
            chapter=_normalize(op.chapter),
            section=_normalize(op.number),
        )
        if op.momentti:
            descendant_targets.add(
                DescendantTargetKey(
                    host=host,
                    struct_cat="MOMENTTI",
                    label=_normalize(f"{op.momentti}{op.momentti_suffix}"),
                )
            )
        if op.item:
            descendant_targets.add(
                DescendantTargetKey(
                    host=host,
                    struct_cat="KOHTA",
                    label=_normalize(op.item),
                )
            )
        if op.subitem:
            descendant_targets.add(
                DescendantTargetKey(
                    host=host,
                    struct_cat="ALAKOHTA",
                    label=_normalize(op.subitem),
                )
            )
    anaphoric_descendant_witnesses: list[AnaphoricDescendantWitness] = []
    for op in _ops:
        witness = op.witness
        if (
            witness is None
            or witness.rule_id not in _ANAPHORIC_DESCENDANT_RULES
            or witness.source_span is None
            or op.kind != "P"
            or not op.number
        ):
            continue
        start, end = witness.source_span
        raw_indices: set[int] = set()
        for filtered_idx in range(start, end):
            if 0 <= filtered_idx < len(filtered_to_raw):
                raw_start, raw_end = filtered_to_raw[filtered_idx]
                raw_indices.update(range(raw_start, raw_end))
        if not raw_indices:
            continue
        host = SectionHostKey(
            part=_normalize(op.part),
            chapter=_normalize(op.chapter),
            section=_normalize(op.number),
        )
        # An item/subitem op carries an implicit host momentti in the canonical
        # operation.  The anaphoric source span names only its most specific
        # descendant, so do not let that implicit momentti certify a raw label.
        if op.subitem:
            struct_cat = "ALAKOHTA"
            label = _normalize(str(op.subitem))
        elif op.item:
            struct_cat = "KOHTA"
            label = _normalize(str(op.item))
        elif op.momentti:
            struct_cat = "MOMENTTI"
            label = _normalize(f"{op.momentti}{op.momentti_suffix}")
        else:
            continue
        anaphoric_descendant_witnesses.append(
            AnaphoricDescendantWitness(
                raw_indices=frozenset(raw_indices),
                host=host,
                struct_cat=struct_cat,
                label=label,
                rule_id=witness.rule_id,
            )
        )
    # An appendix/annex (``kind == "A"``) op is a fee-table / luettelo edit. Its
    # part-selector (``maksutaulukon I osan ...``) carries no section number, so it
    # never lands in ``op_labels``; the appendix-table-part guard uses this flag.
    has_appendix_op = any(getattr(op, "kind", "") == "A" for op in _ops)
    return FilteredRawCoverage(
        appendix_owned_raw=frozenset(appendix_owned_raw),
        n_ops=n_ops,
        primary_targets=frozenset(primary_targets),
        section_labels=section_labels,
        descendant_targets=frozenset(descendant_targets),
        anaphoric_descendant_witnesses=tuple(anaphoric_descendant_witnesses),
        has_appendix_op=has_appendix_op,
    )


def _scan_operative_labels(tokens: list[Token]) -> list[OperativeLabel]:
    """Scan RAW tokens for NUM [LETTER] <struct-noun> operative labels (unit-agnostic)."""
    n = len(tokens)
    out: list[OperativeLabel] = []
    i = 0
    while i < n:
        if tokens[i].cat != "NUM":
            i += 1
            continue
        num_idx = i
        label_parts = [tokens[i].text]
        j = i + 1
        if j < n and tokens[j].cat == "LETTER":
            label_parts.append(tokens[j].text)
            j += 1
        if j < n and tokens[j].cat in _STRUCT_NOUNS:
            out.append(
                OperativeLabel(
                    num_idx=num_idx,
                    struct_idx=j,
                    end=j + 1,
                    label=_normalize("".join(label_parts)),
                    struct_cat=tokens[j].cat,
                )
            )
            i = j + 1
            continue
        i += 1
    return out


def _covering_ann(idx: int, anns: list[RawAnnSpan]) -> RawAnnSpan | None:
    for a in anns:
        if a.start <= idx < a.end:
            return a
    return None


def _governing_section_host(
    label: OperativeLabel, tokens: list[Token]
) -> SectionHostKey | None:
    """Resolve the explicit raw host of a MOMENTTI/KOHTA/ALAKOHTA sub-ref.

    Scans backward from the sub-ref's NUM to the nearest preceding PYKALA, then
    reads the NUM[LETTER] immediately before that PYKALA and any directly bound
    ``N luvun`` / ``N osan`` prefixes. An anaphoric or otherwise implicit host is
    unresolved here and cannot certify raw-token coverage.
    """
    # Walk back to the nearest PYKALA before this sub-ref's number, bounded by a
    # VERB / END (clause boundary) so we don't bind across the whole clause.
    k = label.num_idx - 1
    while k >= 0 and tokens[k].cat not in ("PYKALA", "VERB", "END"):
        k -= 1
    if k < 0 or tokens[k].cat != "PYKALA":
        return None
    # NUM[LETTER] immediately before the PYKALA.
    j = k - 1
    if j >= 0 and tokens[j].cat == "LETTER":
        if j - 1 >= 0 and tokens[j - 1].cat == "NUM":
            section = _normalize(tokens[j - 1].text + tokens[j].text)
            j -= 1
        else:
            return None
    elif j >= 0 and tokens[j].cat == "NUM":
        section = _normalize(tokens[j].text)
    else:
        return None
    return _section_host_from_num_index(
        section_num_idx=j,
        section=section,
        tokens=tokens,
    )


@dataclass(frozen=True, slots=True)
class _CoordinatedHeadingScope:
    part: str
    start: int


def _coordinated_heading_scope(
    tokens: list[Token], chapter_idx: int
) -> _CoordinatedHeadingScope | None:
    """Locate a raw ``N osan ja M luvun otsikko`` pair and its part label."""

    if (
        chapter_idx < 4
        or chapter_idx + 1 >= len(tokens)
        or tokens[chapter_idx].cat != "LUKU"
        or tokens[chapter_idx].case != "GEN"
        or tokens[chapter_idx + 1].cat != "OTSIKKO"
    ):
        return None
    label_idx = chapter_idx - 1
    if tokens[label_idx].cat == "LETTER":
        label_idx -= 1
    if tokens[label_idx].cat != "NUM":
        return None

    sep_idx = label_idx - 1
    while sep_idx >= 0 and tokens[sep_idx].cat == "CONJ":
        sep_idx -= 1
    if sep_idx >= 0 and tokens[sep_idx].cat == "COMMA":
        sep_idx -= 1
    if (
        sep_idx == label_idx - 1
        or sep_idx < 1
        or tokens[sep_idx].cat != "OSA"
        or tokens[sep_idx].case != "GEN"
        or tokens[sep_idx - 1].cat != "NUM"
    ):
        return None
    return _CoordinatedHeadingScope(
        part=_normalize(tokens[sep_idx - 1].text),
        start=sep_idx - 1,
    )


def _earlier_section_part(tokens: list[Token], cursor: int) -> str:
    """Look past local heading targets for an earlier part context."""
    while cursor >= 1 and tokens[cursor].cat not in ("VERB", "END"):
        heading = _coordinated_heading_scope(tokens, cursor)
        if heading is not None:
            cursor = heading.start - 1
            continue
        if _raw_container_kind(tokens[cursor]) == "part" and tokens[cursor - 1].cat == "NUM":
            return _normalize(tokens[cursor - 1].text)
        cursor -= 1
    return ""


def _section_host_from_num_index(
    *,
    section_num_idx: int,
    section: str,
    tokens: list[Token],
) -> SectionHostKey:
    """Resolve direct or coordinated inherited containers for one raw § label."""

    prefix_idx = section_num_idx - 1
    chapter = ""
    part = ""
    explicit_part = False
    if prefix_idx >= 1 and _raw_container_kind(tokens[prefix_idx]) == "part":
        part = _normalize(tokens[prefix_idx - 1].text)
        prefix_idx -= 2
        explicit_part = True
    elif prefix_idx >= 1 and _raw_container_kind(tokens[prefix_idx]) == "chapter":
        chapter = _normalize(tokens[prefix_idx - 1].text)
        prefix_idx -= 2
    elif prefix_idx >= 0:
        # Forward locative container: ``3 lukuun uusi 7 §`` or
        # ``III osassa mainitun 2 §``. The container and its section are in one
        # tight phrase with no coordination barrier.
        cursor = prefix_idx
        while cursor >= 1 and tokens[cursor].cat not in (
            "VERB",
            "END",
            "COMMA",
            "CONJ",
        ):
            if tokens[cursor - 1].cat == "NUM":
                container_kind = _raw_container_kind(tokens[cursor])
                if container_kind == "chapter":
                    chapter = _normalize(tokens[cursor - 1].text)
                    prefix_idx = cursor - 2
                    break
                if container_kind == "part":
                    part = _normalize(tokens[cursor - 1].text)
                    prefix_idx = cursor - 2
                    explicit_part = True
                    break
            cursor -= 1
    if not chapter and not explicit_part and prefix_idx >= 0:
        # A coordinated later section inherits an earlier explicit container:
        # ``II osan 10 luvun 1 § ... ja 2 §``. Require an intervening prior §
        # before accepting the nearest earlier LUKU so a chapter-like phrase in
        # a statute title cannot become target scope by proximity alone. Skip
        # coordinated part/chapter headings: neither heading governs a §.
        saw_prior_section = False
        cursor = prefix_idx
        while cursor >= 0 and tokens[cursor].cat not in ("VERB", "END"):
            if tokens[cursor].cat == "PYKALA":
                saw_prior_section = True
            elif _raw_container_kind(tokens[cursor]) == "chapter":
                heading_scope = _coordinated_heading_scope(tokens, cursor)
                if heading_scope is not None:
                    cursor = heading_scope.start - 1
                    continue
                if saw_prior_section and cursor >= 1 and tokens[cursor - 1].cat == "NUM":
                    chapter = _normalize(tokens[cursor - 1].text)
                    prefix_idx = cursor - 2
                    break
            cursor -= 1
    if prefix_idx >= 1 and _raw_container_kind(tokens[prefix_idx]) == "part":
        part = _normalize(tokens[prefix_idx - 1].text)
    elif chapter:
        part = _earlier_section_part(tokens, prefix_idx)
    return SectionHostKey(part=part, chapter=chapter, section=section)


_RAW_PRIMARY_LEAF_KIND = {
    "PYKALA": "section",
    "LUKU": "chapter",
    "OSA": "part",
    "NIMIKE": "title",
    "LIITE": "appendix",
    "OTSIKKO": "heading",
}

_RAW_LOCATIVE_CONTAINER_WORD_KIND = {
    # These forms are absent from the canonical lexer vocabulary. Totality sees
    # them only as structural coordinates for loss accounting; this does not
    # emit an operation or grant replay authority.
    "luvussa": "chapter",
    "osassa": "part",
}


def _raw_container_kind(token: Token) -> str | None:
    if token.cat == "LUKU":
        return "chapter"
    if token.cat == "OSA":
        return "part"
    if token.cat == "WORD":
        return _RAW_LOCATIVE_CONTAINER_WORD_KIND.get(token.text.casefold())
    return None


def _tight_explicit_section_container(
    section_num_idx: int,
    tokens: list[Token],
) -> bool:
    cursor = section_num_idx - 1
    while cursor >= 1 and tokens[cursor].cat not in (
        "VERB",
        "END",
        "COMMA",
        "CONJ",
    ):
        if (
            _raw_container_kind(tokens[cursor]) is not None
            and tokens[cursor - 1].cat == "NUM"
        ):
            return True
        cursor -= 1
    return False


def _primary_target_keys(
    label: OperativeLabel,
    tokens: list[Token],
) -> frozenset[PrimaryTargetKey]:
    leaf_kind = _RAW_PRIMARY_LEAF_KIND.get(label.struct_cat)
    if leaf_kind is None:
        return frozenset()
    if label.struct_cat == "PYKALA":
        host = _section_host_from_num_index(
            section_num_idx=label.num_idx,
            section=label.label,
            tokens=tokens,
        )
        try:
            postfix = recognize_whole_section_postfix_chapter(
                Scanner(Cursor(tokens, label.struct_idx))
            )
        except NonNominativePostfixSection:
            return frozenset()
        if postfix is not None:
            # A postfix chapter is a destination only within an insertion.
            governor = next(
                (tokens[i] for i in range(label.num_idx - 1, -1, -1)
                 if tokens[i].cat in {"VERB", "END"}),
                None,
            )
            if governor is not None and governor.lemma == "lisätä":
                if (host.chapter and host.chapter != postfix
                        and _tight_explicit_section_container(label.num_idx, tokens)):
                    return frozenset()
                part = (("part", host.part),) if host.part else ()
                return frozenset({PrimaryTargetKey(
                    path=part + (("chapter", _normalize(postfix)), ("section", label.label))
                )})
        scoped_path = tuple(
            (kind, value)
            for kind, value in (
                ("part", host.part),
                ("chapter", host.chapter),
                ("section", host.section),
            )
            if value
        )
        candidates = {PrimaryTargetKey(path=scoped_path)}
        if (
            (host.part or host.chapter)
            and not _tight_explicit_section_container(label.num_idx, tokens)
        ):
            candidates.add(
                PrimaryTargetKey(path=(("section", label.label),))
            )
        return frozenset(candidates)
    if label.struct_cat == "LUKU":
        heading_scope = _coordinated_heading_scope(tokens, label.struct_idx)
        part = heading_scope.part if heading_scope is not None else ""
        cursor = label.num_idx - 1
        while not part and cursor >= 1 and tokens[cursor].cat not in (
            "VERB",
            "END",
            "COMMA",
            "CONJ",
        ):
            if (
                _raw_container_kind(tokens[cursor]) == "part"
                and tokens[cursor - 1].cat == "NUM"
            ):
                part = _normalize(tokens[cursor - 1].text)
                break
            cursor -= 1
        path = (
            ((("part", part),) if part else ())
            + (("chapter", label.label),)
        )
        return frozenset({PrimaryTargetKey(path=path)})
    return frozenset(
        {PrimaryTargetKey(path=((leaf_kind, label.label),))}
    )


def _raw_descendant_label(
    label: OperativeLabel,
    tokens: list[Token],
) -> str:
    """Project the registered uppercase-I subsection transport crosswalk."""

    if (
        label.struct_cat == "MOMENTTI"
        and tokens[label.num_idx].text == "I"
    ):
        return "1"
    return label.label


def _luku_governs_covered_section(
    label: OperativeLabel, tokens: list[Token], op_labels: set[str]
) -> bool:
    """True when a LUKU is the chapter context of a following covered ``N §``.

    Pattern: ``<LUKU> [WORD?] NUM[LETTER] PYKALA`` where the NUM[LETTER] section
    label IS a produced op. Then the LUKU is container context, not a dropped
    operative target. Only fires when the immediately-following section is covered
    (so a genuinely dropped whole-chapter op stays flagged).
    """
    n = len(tokens)
    k = label.struct_idx + 1
    # Allow one filler word (`luvun`) already consumed; look for NUM[LETTER]PYKALA.
    while k < n and tokens[k].cat == "WORD":
        k += 1
    if k < n and tokens[k].cat == "NUM":
        num = tokens[k].text
        m = k + 1
        if m < n and tokens[m].cat == "LETTER":
            num = num + tokens[m].text
            m += 1
        if m < n and tokens[m].cat == "PYKALA":
            return _normalize(num) in op_labels
    return False


# Container-context guard tuning.
_CONTAINER_LOCATIVE_PREFIXES: tuple[str, ...] = (
    "luvu",   # luvun / luvulle / luvussa
    "lukuu",  # lukuun
    "luvuks",  # luvuksi
    "osan",
    "osaan",
    "osaks",  # osaksi
)
# Tokens that END the locative noun phrase: past these the following ``N §`` is a
# coordinated SIBLING target or a different container, not a section CONTAINED by
# this LUKU/OSA. A comma / coordinating conjunction (sekä/ja) / range dash breaks
# the genitive-locative chain.
_CONTAINER_BARRIER_CATS: frozenset[str] = frozenset(
    {"VERB", "END", "COMMA", "CONJ", "DASH"}
)
# Struct nouns that, when seen before the target PYKALA, mean this label is NOT a
# direct §-container (a nested NIMIKE/OTSIKKO/MOMENTTI/KOHTA target, or a second
# container of a different kind). A single nested ``N luvun`` hop IS allowed for an
# OSA (``II osan 5 luvun 6 §:ään``), handled explicitly below.
_CONTAINER_BLOCKING_STRUCTS: frozenset[str] = frozenset(
    {"OSA", "MOMENTTI", "KOHTA", "ALAKOHTA", "LIITE", "NIMIKE", "OTSIKKO"}
)
_CONTAINER_WINDOW = 10


def _container_governs_covered_section(
    label: OperativeLabel, tokens: list[Token], op_labels: set[str]
) -> bool:
    """True when a LUKU/OSA is the structural CONTAINER of a covered ``N §`` target.

    Generalizes :func:`_luku_governs_covered_section` to the locative-chain shapes
    the immediate-adjacency form misses: ``N luvun [sellaisena kuin se on laissa X]
    M §:ään``, ``N lukuun väliaikaisesti uusi M [a] § ... ja K §`` and the appendix
    part-container ``II osan [P luvun] M §:ään``. The LUKU/OSA is benign container
    context (not a dropped operative target) iff a covered section op is reached
    through a TIGHT locative chain: no ``COMMA``/``CONJ``/``DASH`` barrier (which
    would make the ``N §`` a coordinated sibling, e.g. ``7 luvun otsikko sekä
    50―55 §`` where ``7 luku`` is itself a heading target), no intervening nested
    target struct (``NIMIKE``/``OTSIKKO``/``KOHTA``/...), within a bounded window.
    One nested ``P luvun`` hop is allowed for an OSA part-container.

    Conservative by construction: a genuinely dropped whole-chapter/part op (no
    contained covered ``§``, or one separated by a coordinator) stays flagged.
    """
    n = len(tokens)
    if not tokens[label.struct_idx].text.lower().startswith(
        _CONTAINER_LOCATIVE_PREFIXES
    ):
        # Only a genitive/illative locative container (``luvun``/``osan``/...) binds
        # a following section; a bare nominative ``N luku`` is a standalone target.
        return False
    k = label.struct_idx + 1
    seen = 0
    luku_hops = 0
    while k < n and seen < _CONTAINER_WINDOW:
        cat = tokens[k].cat
        if cat in _CONTAINER_BARRIER_CATS:
            return False
        if cat == "NUM":
            num = tokens[k].text
            m = k + 1
            if m < n and tokens[m].cat == "LETTER":
                num = num + tokens[m].text
                m += 1
            if m < n and tokens[m].cat == "PYKALA":
                return _normalize(num) in op_labels
            # ``OSA ... P luvun ... §`` -> allow a single nested genitive luku hop.
            if (
                m < n
                and tokens[m].cat == "LUKU"
                and luku_hops == 0
                and tokens[m].text.lower().startswith(("luvu", "lukuu"))
            ):
                luku_hops += 1
                k = m + 1
                seen += 1
                continue
            # A bare number that is neither a section nor an allowed luku-hop (an
            # appendix ``kohta`` list under the part) -> not a §-container.
            return False
        if cat in _CONTAINER_BLOCKING_STRUCTS:
            return False
        # A LETTER here is the roman-numeral part label tail (``II``); skip it.
        k += 1
        seen += 1
    return False


# Appendix-table-part guard tuning. The fee-table / numbered-list appendix edit
# ``asetuksen liitteenä olevan maksutaulukon|luettelon <ROMAN> osan ... kohta``
# produces a single ``kind == "A"`` op whose number is EMPTY; the roman-numeral
# OSA part-selector is a coordinate INTO that appendix, not a standalone dropped
# ``osa`` operative. The guard suppresses the ONE primary part-selector directly
# attached to the appendix-content word.
_APPENDIX_PART_WORDS: tuple[str, ...] = ("maksutauluko", "luettelo")
# Crossing any of these between the OSA number and the appendix-content word means
# this OSA is NOT the primary selector the single A-op represents: a COMMA/CONJ
# introduces a COORDINATED sibling part (a second appendix part the one A-op does
# not cover -> stays flagged as genuine under-segmentation); a section/momentti/
# kohta/heading struct or a fresh LIITE/DOC means a different scope entirely.
_APPENDIX_PART_BARRIER_CATS: frozenset[str] = frozenset(
    {
        "VERB", "END", "COMMA", "CONJ", "PYKALA", "MOMENTTI", "KOHTA", "ALAKOHTA",
        "LIITE", "DOC", "OTSIKKO", "OSA", "NIMIKE",
    }
)
_APPENDIX_PART_WINDOW = 6


def _is_appendix_table_part_selector(
    label: OperativeLabel, tokens: list[Token], has_appendix_op: bool
) -> bool:
    """True when an OSA label is the PRIMARY part-selector of a produced appendix op.

    Fires only for ``... maksutaulukon|luettelon <ROMAN> osa[n/an] ...`` where the
    appendix-content word is reachable from the OSA number through a TIGHT chain
    (no COMMA/CONJ -> a coordinated sibling part stays flagged; no section/heading
    struct -> a different scope stays flagged), AND a ``kind == "A"`` op was in fact
    produced (the appendix edit IS owned). At most one OSA per clause matches: the
    selector glued to the appendix-content word. A coordinated ``ja III osan ...
    kohta`` sibling does NOT reach the word (it is gated by the CONJ/KOHTA barrier),
    so a genuine multi-part under-segmentation drop survives.

    Conservative by construction: with no produced appendix op, or any barrier
    between the OSA and the appendix word, the label stays flagged.
    """
    if not has_appendix_op:
        return False
    k = label.num_idx - 1
    seen = 0
    while k >= 0 and seen < _APPENDIX_PART_WINDOW:
        tok = tokens[k]
        if tok.cat == "WORD" and tok.text.lower().startswith(_APPENDIX_PART_WORDS):
            return True
        if tok.cat in _APPENDIX_PART_BARRIER_CATS:
            return False
        k -= 1
        seen += 1
    return False


def _is_move_destination(label: OperativeLabel, tokens: list[Token]) -> bool:
    """True when the label is the destination of a move/renumber.

    (`siirretään N lukuun` / `siirtyy N luvuksi`)
    """
    for k in range(max(0, label.num_idx - 3), label.num_idx):
        if tokens[k].text.lower().startswith(_MOVE_VERB_PREFIXES):
            return True
    return False


def _followed_by_nojalla(label: OperativeLabel, tokens: list[Token]) -> bool:
    """True when the operative label is the object of ``... §:n nojalla`` (legal basis)."""
    n = len(tokens)
    for k in range(label.struct_idx + 1, min(label.struct_idx + 3, n)):
        if tokens[k].text.lower().startswith("nojalla"):
            return True
    return False


def _trailing_continuation_after_span(
    label: OperativeLabel, tokens: list[Token], ann: RawAnnSpan
) -> bool:
    """Operative-continuation guard, span-EXIT form.

    Fires only when the operative label sits AT OR AFTER the END of a benign span
    and is introduced by a ``sekä|ja NUM <struct>`` continuation that LEAKS PAST
    the span boundary -- a coordinated operative target wrongly swallowed by an
    over-extended annotation. A coordinated number that lives ENTIRELY INSIDE the
    span (e.g. the ``5 ja 6 §`` of ``5 ja 6 §:n muuttamisesta annetun lain``) is
    name-internal and must stay benign: the leading CONJ is inside the span, so
    this returns False.
    """
    # Find the CONJ/COMMA chain immediately before the label.
    k = label.num_idx - 1
    conj_idx: int | None = None
    while k >= 0 and tokens[k].cat in ("COMMA", "CONJ", "DASH"):
        if tokens[k].cat in _CONT_CONJ:
            conj_idx = k
        k -= 1
    if conj_idx is None:
        return False
    # The continuation leaks past the span iff the CONJ that introduces this label
    # is at or after the span's end (the label was coordinated OUT of the benign
    # region, not part of its internal name).
    return conj_idx >= ann.end


def _label_text(text: str, tokens: list[Token], lab: OperativeLabel) -> str:
    cs = tokens[lab.num_idx].char_start
    ce = tokens[lab.struct_idx].char_end
    if cs >= 0 and ce >= 0:
        # Widen a little for context.
        lo = max(0, cs - 30)
        hi = min(len(text), ce + 30)
        return text[lo:hi]
    return lab.label


def _predicate_with_parsed_ops(
    text: str,
    parsed_ops: Sequence[ParsedOp],
) -> tuple[list[FlaggedDrop], int]:
    """The raw-tape no-silent-drop totality predicate. Returns (flagged labels, n_ops).

    A label is FLAGGED (a candidate DROP) iff:
      * it is NOT covered by any produced op's witness (raw coords), AND
      * it is NOT shielded by a benign span:
          - inside a SKIP_CATS span (citation / statute_name / provenance /
            reinstatement) -> benign (title-internal / name-internal numerals),
            UNLESS a `sekä|ja` continuation leaks the label PAST the span end,
          - inside an END_SENTINEL_SPAN (post-`seuraavasti` tail) -> benign,
          - inside a ""-sentinel qualifier span (LANGQUAL/TEMPORAL/ALAKOHTA/
            participial/VALIOTSIKKO/JOLLOIN_MOVE) -> benign (modifies an
            already-covered target).

    n_ops is returned so a corpus harness can separate true silent-DROPs
    (n_ops > 0, an op was produced but a sibling target was lost) from whole-clause
    DECLINES (n_ops == 0 -> a different, already-loud failure mode).
    """
    raw_tokens = tokenize(text)
    anns = _raw_annotations(raw_tokens)
    coverage = _filtered_to_raw_coverage(
        text,
        raw_tokens,
        parsed_ops=parsed_ops,
    )
    labels = _scan_operative_labels(raw_tokens)

    flagged: list[FlaggedDrop] = []
    for lab in labels:
        descendant_host_conflict = False
        # Exact emitted-primary ownership is the witness-fidelity guard for both
        # directly covered labels and re-mentions/range-expansion witness gaps.
        # Surface-token coverage alone is not authority: a resolver/lowerer may
        # consume a span yet emit only one of its targets.
        primary_keys = _primary_target_keys(lab, raw_tokens)
        if primary_keys & coverage.primary_targets:
            continue
        if any(
            owner.struct_cat == lab.struct_cat
            and owner.label == lab.label
            and all(
                idx in owner.raw_indices for idx in range(lab.num_idx, lab.end)
            )
            for owner in coverage.anaphoric_descendant_witnesses
        ):
            # The anaphoric resolver already emitted an exact descendant target;
            # its typed witness is the only safe way to connect the raw label to
            # the prior host.  Do not infer that connection from nearby prose.
            continue
        if lab.struct_cat in {"OSA", "LIITE", "KOHTA", "ALAKOHTA"} and any(
            idx in coverage.appendix_owned_raw
            for idx in range(lab.num_idx, lab.end)
        ):
            # A produced broad appendix operation owns child selectors in its
            # own typed witness span. Generic surface-token consumption is not
            # enough: only the emitted appendix op creates this coverage lane.
            continue
        if lab.struct_cat in {"LUKU", "OSA"} and any(
            raw.path
            and len(emitted.path) > len(raw.path)
            and emitted.path[: len(raw.path)] == raw.path
            for raw in primary_keys
            for emitted in coverage.primary_targets
        ):
            # Exact emitted descendant paths account for their structural
            # containers; unrelated same-labelled paths cannot satisfy this.
            continue
        raw_leaf = next(
            (
                key.path[-1]
                for key in primary_keys
                if key.path
            ),
            None,
        )
        primary_host_conflict = any(
            emitted.path
            and raw_leaf is not None
            and any(len(key.path) > 1 for key in primary_keys)
            and emitted.path[-1] == raw_leaf
            and emitted not in primary_keys
            for emitted in coverage.primary_targets
        )
        # nojalla-authority guard: `N §:n nojalla` names the ENABLING statute
        # section (legal basis), never an operative target.
        if _followed_by_nojalla(lab, raw_tokens):
            continue
        # Sub-reference guard: a MOMENTTI/KOHTA/ALAKOHTA whose governing `N §` IS a
        # produced op-target is a covered sub-ref (modifies an already-covered
        # target). When the governing § is NOT covered, the sub-ref rides a
        # genuinely dropped target and stays flagged.
        if lab.struct_cat in _SUBREF_STRUCTS:
            host = _governing_section_host(lab, raw_tokens)
            raw_target = (
                DescendantTargetKey(
                    host=host,
                    struct_cat=lab.struct_cat,
                    label=_raw_descendant_label(lab, raw_tokens),
                )
                if host is not None
                else None
            )
            if (
                raw_target is not None
                and raw_target in coverage.descendant_targets
            ):
                continue
            if raw_target is not None and host is not None:
                host_path = tuple(
                    (kind, value)
                    for kind, value in (
                        ("part", host.part),
                        ("chapter", host.chapter),
                        ("section", host.section),
                    )
                    if value
                )
                descendant_host_conflict = (
                    PrimaryTargetKey(path=host_path)
                    in coverage.primary_targets
                )
        # Container-context guard: a LUKU/OSA that is the structural container of a
        # produced `N §` (chapter context `N luvun M §`, appendix part `II osan M §`,
        # `N lukuun uusi M §`) is container context, not a dropped operative target.
        # Reached through a tight locative chain only (a coordinated sibling `N §`
        # past a comma/conjunction does NOT shield, so a dropped whole-chapter/part
        # target stays flagged).
        if lab.struct_cat in ("LUKU", "OSA") and (
            _luku_governs_covered_section(
                lab, raw_tokens, set(coverage.section_labels)
            )
            or _container_governs_covered_section(
                lab, raw_tokens, set(coverage.section_labels)
            )
        ):
            continue
        # Move-destination guard: a LUKU preceded by a move verb is the DESTINATION
        # of a renumber/move, not a dropped operative target.
        if lab.struct_cat == "LUKU" and _is_move_destination(lab, raw_tokens):
            continue
        # Appendix-table-part guard: the primary roman-numeral OSA part-selector of
        # a produced fee-table/luettelo appendix op (`maksutaulukon I osan ... kohta`
        # -> a single number-less `kind == "A"` op) is a coordinate into the appendix,
        # not a standalone dropped `osa`. A coordinated sibling part stays flagged.
        if lab.struct_cat == "OSA" and _is_appendix_table_part_selector(
            lab, raw_tokens, coverage.has_appendix_op
        ):
            continue
        ann = _covering_ann(lab.struct_idx, anns) or _covering_ann(lab.num_idx, anns)
        if (
            ann is not None
            and not primary_host_conflict
            and not (
                descendant_host_conflict
                and ann.sentinel_cat == "PROVENANCE_SPAN"
            )
        ):
            # END_SENTINEL trailing content: always benign.
            if ann.sentinel_cat == "END_SENTINEL_SPAN":
                continue
            # ""-sentinel qualifier, VALIOTSIKKO heading-placement, or JOLLOIN_MOVE
            # renumber span: benign (the renumber pair is captured natively and
            # attaches to the already-covered §-target the jolloin modifies).
            if ann.sentinel_cat in ("", "VALIOTSIKKO", "JOLLOIN_MOVE"):
                continue
            # SKIP_CATS span (citation/statute_name/provenance/reinstatement):
            # benign unless a continuation leaks the label past the span end.
            if ann.sentinel_cat in SKIP_CATS:
                if not _trailing_continuation_after_span(lab, raw_tokens, ann):
                    continue
                flagged.append(
                    FlaggedDrop(
                        label=lab,
                        reason="continuation_leaked_past_benign_span",
                        source_text=_label_text(text, raw_tokens, lab),
                    )
                )
                continue
        # Uncovered, not benign-shielded.
        flagged.append(
            FlaggedDrop(
                label=lab,
                reason="uncovered_operative",
                source_text=_label_text(text, raw_tokens, lab),
            )
        )
    return flagged, coverage.n_ops


def predicate(text: str) -> tuple[list[FlaggedDrop], int]:
    """Evaluate totality as a standalone owner, parsing the source exactly once."""

    from lawvm.finland.johtolause.api import parse_clause as _parse_clause

    parsed_ops = _parse_clause(
        text,
        totality_policy=PARSE_TOTALITY_OFF,
    ).parsed_ops
    return _predicate_with_parsed_ops(text, parsed_ops)

def evaluate_parse_totality(
    text: str,
    policy: ParseTotalityPolicy,
    *,
    parsed_ops: Sequence[ParsedOp] | None = None,
) -> ParseTotalityEvaluation:
    """Evaluate one typed policy and conserve coverage plus residual rows.

    OFF and sampled-out clauses never invoke :func:`predicate`. FULL invokes the
    exact historical predicate on every clause. RuntimeError is converted to a
    typed check-error residual; programming errors still propagate.
    """

    if not isinstance(policy, ParseTotalityPolicy):
        raise TypeError("policy must be ParseTotalityPolicy")
    selection = policy.selection(text)
    if not selection.selected:
        coverage_status = (
            ParseTotalityCoverageStatus.OFF
            if policy.mode is ParseTotalityMode.OFF
            else ParseTotalityCoverageStatus.SAMPLED_OUT
        )
        return ParseTotalityEvaluation(
            coverage=ParseTotalityCoverageRow(
                policy_key=policy.cache_key_fragment(),
                mode=policy.mode,
                source_hash=selection.source_hash,
                selected=False,
                checked=False,
                coverage_status=coverage_status,
                sample_rate=policy.sample_rate,
                sample_bucket=selection.sample_bucket,
            )
        )

    try:
        if parsed_ops is None:
            flagged, n_ops = predicate(text)
        else:
            flagged, n_ops = _predicate_with_parsed_ops(text, parsed_ops)
    except RuntimeError as exc:
        residual = ParseTotalityResidualRow(
            residual_kind=ParseTotalityResidualKind.CHECK_ERROR,
            reason_code="totality_predicate",
            source_hash=selection.source_hash,
            error=f"{type(exc).__name__}: {exc}",
        )
        return ParseTotalityEvaluation(
            coverage=ParseTotalityCoverageRow(
                policy_key=policy.cache_key_fragment(),
                mode=policy.mode,
                source_hash=selection.source_hash,
                selected=True,
                checked=True,
                coverage_status=ParseTotalityCoverageStatus.CHECK_ERROR,
                sample_rate=policy.sample_rate,
                sample_bucket=selection.sample_bucket,
                residual_count=1,
            ),
            residuals=(residual,),
        )

    residuals = tuple(
        ParseTotalityResidualRow(
            residual_kind=ParseTotalityResidualKind.SILENT_DROP,
            reason_code=drop.reason,
            source_hash=selection.source_hash,
            source_text=drop.source_text,
            position_start=drop.label.num_idx,
            position_end=drop.label.end,
            unmatched_labels=(f"{drop.label.label}|{drop.label.struct_cat}",),
        )
        for drop in flagged
    )
    coverage_status = (
        ParseTotalityCoverageStatus.CHECKED_RESIDUALS
        if residuals
        else ParseTotalityCoverageStatus.CHECKED_CLEAN
    )
    return ParseTotalityEvaluation(
        coverage=ParseTotalityCoverageRow(
            policy_key=policy.cache_key_fragment(),
            mode=policy.mode,
            source_hash=selection.source_hash,
            selected=True,
            checked=True,
            coverage_status=coverage_status,
            sample_rate=policy.sample_rate,
            sample_bucket=selection.sample_bucket,
            predicate_op_count=n_ops,
            residual_count=len(residuals),
        ),
        residuals=residuals,
    )
