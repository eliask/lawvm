"""insertions — the insertion recognizer family (rewrite slice 2).

The second real recognizer family of the combinator-based replacement for
the retired surface parser. It recognizes the ``lisätään … uusi …`` shapes a Finnish
amendment verb group lists after its verb — clauses that ADD new structure:

    [N osan] [N luvun] DOC:ILL              uusi numlist (§ | luku | osa)
    [N osan] [N luvun] N LUKU:ILL           uusi numlist (§ | luku)
    [N osan] [N luvun] LUKU:ILL N           uusi numlist (§)
    [N osan]           N OSA:ILL            uusi numlist (§ | luku)
                       DOC:ILL N LUKU:ILL   uusi numlist §        (prefix-chapter)
                       DOC:ILL (NUM/YY)     uusi N [letter]       (bare-section)
                       numlist §:ILL        [uusi] sub_target     (otsikko / momentti / kohta)
                       numlist §:GEN        uusi sub_target
                       numlist §:GEN  M MOMENTTI:ILL/GEN  uusi sub_target
                                           uusi numlist (§ | luku | osa)   (cite-stripped)

and emits the frozen ``SurfaceInsertion`` nodes byte-identically to the old
``_insertion`` / ``_insertion_sub_target``.

Two enforced layers (per the rewrite contract):

  * LOUD recognizers — pure functions over a ``_Scan`` that return a structured
    intermediate (``ParsedInsertion``) carrying only what was seen (kind, labels,
    sub-targets, scope). No frozen-node construction, no witnesses.
  * a thin emitter (``emit_insertion_nodes``) that turns the intermediate into
    the frozen ``SurfaceInsertion`` nodes (label number+suffix normalization,
    range expansion). The driver stamps the shared batch witness (the old
    parser's ``_stamp_default_witness`` semantics: one span per batch).

Witness ``rule_id``s emitted here (the closed set for this slice, inferred from
node shape exactly as ``_stamp_default_witness`` does):
``fi.insertion_section``, ``fi.insertion_sub_target``, ``fi.insertion_chapter``,
``fi.insertion_heading`` (only when an ``uusi otsikko`` heading is co-emitted).

The archaic ``näin kuuluva`` / ``näin kuluva`` lead-in between the insertion
anchor and the structural target is skipped (faithful to the old parser's
``_skip_archaic_nain_kuuluva`` at every arm), so a ``lisätään lakiin uusi näin
kuuluva N §`` is the same clean insertion as ``lisätään lakiin uusi N §``.

A reinstatement preamble between a ``N lukuun`` chapter anchor and ``uusi``
(``N lukuun siitä lailla X kumotun K §:n tilalle uusi M §``) is consumed by the
chapter-scoped arm itself (faithful to old Pattern F); a CITATION_SPAN there is a
chapter provenance attribution the old parser scopes differently, so it declines.
The plain genitive whole-section variant (``uuden N §:n`` with no momentti/kohta)
is reproduced — the old parser consumes the §:GEN and emits a whole-section
insert.

Out of scope for slice 2 (the recognizer returns None / the driver raises
``OutOfScope`` for these): heading-placement inserts (``§:n edelle uusi
väliotsikko``), the §:ILL / §:GEN / DOC:ILL reinstatement preamble forms
(``kumotun N §:n tilalle uusi`` between a §/DOC anchor and ``uusi``), the
enumeration-truncation continuation arms, postfix-chapter ``§ lukuun N`` lists,
appendix inserts, backref/anaphora,
move/renumber tails, jolloin, and meta/text-amend. Whenever a clause needs any of
those, the recognizer declines so the driver treats the clause as out of scope
rather than miscompiling it.
"""

from dataclasses import dataclass
from collections.abc import Sequence

from lawvm.core.semantic_types import FacetKind
from lawvm.core.recognizer import Cursor, Span
from lawvm.finland.johtolause.grammar import GrammarDecline
from lawvm.finland.johtolause.grammar.containers import (
    lettered_appendix_label,
    recognize_appendix_ref,
)
from lawvm.finland.johtolause.grammar.sections import (
    NumSuffix,
    _Scan,
    _chapter_ctx,
    _expand_range_single,
    _letter,
    _letter_list,
    _number_with_suffix,
    _number_list,
    _part_ctx,
    _sep,
)
from lawvm.finland.johtolause.grammar.tail import recognize_postfix_chapter
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.surface_model import (
    SurfaceInsertion,
    SurfaceNode,
    SurfaceSubRef,
    SurfaceWitness,
    TargetKind,
)

class OutOfScopeInsertion(Exception):
    """Raised by the recogniser for a phrase that IS an insertion but is out of
    scope for this slice (so the driver must decline the whole clause rather than
    fall through to the section-reference reading and mis-compile the insertion's
    authority / reinstated-slot list as operative section targets).
    """

# ---------------------------------------------------------------------------
# The recognized insertion (the intermediate the emitter consumes).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InsSubTarget:
    """A parsed insertion sub-target: a momentti, kohta, or alakohta being inserted."""

    momentti: int = 0
    item: str = ""
    subitem: str = ""  # alakohta — a distinct level under the kohta
    facet: FacetKind | None = None
    momentti_suffix: str = ""


@dataclass(frozen=True, slots=True)
class ParsedInsertion:
    """A recognized insertion batch: spans + per-node payload.

    Architecture-neutral: each emitted node is described by ``(kind, label,
    chapter, part, sub_target)`` exactly as the old parser populated the
    ``SurfaceInsertion`` fields, but the frozen node + witness is built by the
    emitter / driver. ``nums`` is kept implicit — the recognizer pre-expands
    ranges into the per-node payloads so the emitter is a pure 1:1 map.
    """

    span: Span
    nodes: tuple[InsNode, ...]


@dataclass(frozen=True, slots=True)
class InsNode:
    """One inserted entity (pre-emit form)."""

    kind: TargetKind
    label: str
    chapter: str = ""
    part: str = ""
    sub_target: InsSubTarget | None = None
    witness_rule_id: str = ""


# ---------------------------------------------------------------------------
# Out-of-scope sentinels.
#
# The clean slice-2 subset excludes any clause that requires reinstatement /
# citation / provenance handling, archaic markers, headings, appendices, or the
# continuation/postfix tails. We detect these and decline (the recognizer
# returns None, the driver raises OutOfScope) rather than risk a silent
# miscompile against the old parser's elaborate residue handling.
# ---------------------------------------------------------------------------

# Categories whose presence inside an insertion phrase signals an out-of-scope
# shape (reinstatement / tilalle / citation / provenance / heading / archaic).
_OOS_CATS = frozenset(
    {
        "REINST_SPAN",
        "CITATION_SPAN",
        "PROVENANCE_SPAN",
        "STATUTE_NAME_SPAN",
        "PROV",
        "TILALLE",
        "EDELLA",
        "OTSIKKO",
        "LIITE",
        "BACKREF",
        "VALIOTSIKKO",
    }
)

# OOS markers that are PROVENANCE attributions (reinstatement / citation spans).
# These only ever attach to the arm they close — a downstream batch's provenance
# never belongs to the current arm — so the guard scans for them only inside the
# CURRENT insertion arm. (A genuine reinstatement preamble between this arm's
# anchor and its ``uusi`` still sits inside the arm boundary and is caught.)
_OOS_PROVENANCE_CATS = frozenset(
    {"REINST_SPAN", "CITATION_SPAN", "PROVENANCE_SPAN", "STATUTE_NAME_SPAN", "PROV", "TILALLE"}
)
# OOS markers that signal an in-batch HEADING / APPENDIX / BACKREF fold the old
# parser performs across the WHOLE remaining phrase (it folds a trailing
# ``§:n edelle … väliotsikko`` / ``liite`` / anaphoric backref arm into the same
# ``_target`` batch span). These must stay scanned to the next VERB / END so a
# clause whose later arm is such a fold still declines rather than mis-grouping.
_OOS_STRUCTURAL_CATS = frozenset({"EDELLA", "OTSIKKO", "LIITE", "BACKREF", "VALIOTSIKKO"})


# ---------------------------------------------------------------------------
# Leaf reads.
# ---------------------------------------------------------------------------


def _at(scan: _Scan, *cats: str) -> bool:
    t = scan.peek()
    return t is not None and t.cat in cats


def _at_cat_case(scan: _Scan, cat: str, case: str) -> bool:
    t = scan.peek()
    return t is not None and t.cat == cat and t.case == case


def _at_cat_cases(scan: _Scan, cat: str, *cases: str) -> bool:
    t = scan.peek()
    return t is not None and t.cat == cat and t.case in cases


def _consume_uusi(scan: _Scan) -> bool:
    if _at(scan, "UUSI"):
        scan.advance()
        return True
    return False


def _optional_comma(scan: _Scan) -> None:
    if _at(scan, "COMMA"):
        scan.advance()


# Archaic ``näin kuuluva`` / ``näin kuluva`` insert lead-ins (including the glued
# ``näinkuuluva`` / ``näinkuluva`` spelling) sit between the insertion anchor and
# the structural target in historical statutes. The old parser skips them at
# every insertion arm (``_skip_archaic_nain_kuuluva``); we reproduce that skip so
# a ``lisätään lakiin uusi näin kuuluva N §`` is the same clean insertion as
# ``lisätään lakiin uusi N §``.
_NAIN_KUULUVA_TAIL = frozenset({"kuuluva", "kuulua", "kuluva"})
_NAIN_KUULUVA_GLUED = frozenset({"näinkuuluva", "näinkuluva"})


def _skip_nain_kuuluva(scan: _Scan) -> None:
    """Skip an archaic ``näin kuuluva`` lead-in (faithful to the old parser)."""
    t0 = scan.peek()
    if t0 is None:
        return
    t0_lemma = (t0.lemma or "").lower()
    t0_text = (t0.text or "").lower()
    if t0_lemma == "näin":
        t1 = scan.peek(1)
        if t1 is not None and (t1.lemma or "").lower() in _NAIN_KUULUVA_TAIL:
            scan.advance(2)
            return
    if t0_lemma in _NAIN_KUULUVA_GLUED or t0_text in _NAIN_KUULUVA_GLUED:
        scan.advance()


def _skip_optional_comma_nain_kuuluva(scan: _Scan) -> None:
    """Skip ``[, ] näin kuuluva`` after ``uusi`` without accepting bare commas."""
    saved = scan.pos
    _optional_comma(scan)
    before_nain = scan.pos
    _skip_nain_kuuluva(scan)
    if scan.pos == before_nain:
        scan.goto(saved)


# Reinstatement / citation / provenance sentinel spans skipped between a §:ILL
# target and ``uusi`` (the old parser's ``_TILALLE_OR_REINST | {PROVENANCE_SPAN}``;
# the ``§:ILL`` arm DOES skip a bare ``tilalle`` token here).
_ILL_REINST_SPANS = frozenset({"TILALLE", "REINST_SPAN", "CITATION_SPAN", "PROVENANCE_SPAN"})
# Reinstatement / citation closers that terminate the §:GEN ``_skip_to_uusi``
# scan (the old parser's ``_TILALLE_OR_REINST``).
_TILALLE_OR_REINST = frozenset({"TILALLE", "REINST_SPAN", "CITATION_SPAN"})
# Span-only reinstatement run skipped after the §:GEN momentti (the old parser's
# ``_REINST_OR_CITE | {PROVENANCE_SPAN}`` — notably this does NOT include a bare
# ``tilalle`` token, so ``N §:n M momentin tilalle uusi M momentti`` is left to
# the section-ref reading, exactly as the old parser does).
_GEN_REINST_SPANS = frozenset({"REINST_SPAN", "CITATION_SPAN", "PROVENANCE_SPAN"})


def _skip_ill_reinst_preamble(scan: _Scan) -> None:
    """Skip the §:ILL reinstatement preamble (old Pattern A, lines 2390-2421).

    After the ``N §:ILL`` target: an optional comma; a run of
    tilalle / reinstatement / citation / provenance spans; an optional comma; a
    ``N momentin/kohdan tilalle`` numeric-keyed clause; and a ``b kohdan
    tilalle`` letter-keyed clause. Each explicit clause is taken ONLY when closed
    by a tilalle / reinstatement token, otherwise rewound (it is a genuine
    sub-target left for ``uusi``'s sub-target path).
    """
    _optional_comma(scan)
    while _at(scan, *_ILL_REINST_SPANS):
        scan.advance()
    _optional_comma(scan)

    # ``N momentin/kohdan tilalle`` — numeric-keyed reinstatement preamble.
    saved = scan.pos
    nums = _number_list(scan)
    if nums and _at(scan, "MOMENTTI", "KOHTA"):
        scan.advance()
        if _at(scan, *_TILALLE_OR_REINST):
            scan.advance()
        else:
            scan.goto(saved)
    elif nums:
        scan.goto(saved)

    # ``b kohdan tilalle`` — letter-keyed reinstatement preamble.
    saved = scan.pos
    if _at(scan, "LETTER"):
        scan.advance()
        if _at(scan, "KOHTA"):
            scan.advance()
            if _at(scan, *_TILALLE_OR_REINST):
                scan.advance()
            else:
                scan.goto(saved)
        else:
            scan.goto(saved)

    # Coordinating ``ja`` / ``sekä`` directly before ``uusi`` — the
    # ``§:ään, [provenance/citation], ja uusi N momentti`` continuation form
    # (``18 a §:ään, sellaisena kuin se on laeissa 744/2004 ja 636/2006, ja uusi 4
    # momentti``). The old parser's ``_skip_sentinel`` absorbed the
    # ``[sentinel] [,] [CONJ]`` cluster as one separator, leaving the §:ään arm to
    # read ``uusi`` cleanly; that absorption happens here because the new parser
    # consumes the citation span as a reinstatement span above rather than as a
    # separator-level sentinel. Position-gated on a DIRECTLY following ``uusi`` so
    # a genuine coordinated target (``ja 50 §:ään``) is never swallowed.
    _skip_conj_before_uusi(scan)


def _skip_conj_before_uusi(scan: _Scan) -> None:
    """Skip a ``ja`` / ``sekä`` that directly precedes ``uusi`` (continuation form).

    Only fires when the conjunction is IMMEDIATELY followed by ``uusi`` (allowing
    duplicated conjunction residue such as ``ja sekä``); otherwise the cursor is
    left untouched so a coordinated separate target keeps its separator.
    """
    saved = scan.pos
    if not _at(scan, "CONJ", "SEKA"):
        return
    while _at(scan, "CONJ", "SEKA"):
        scan.advance()
    if not _at(scan, "UUSI"):
        scan.goto(saved)


def _skip_gen_reinst_preamble(scan: _Scan) -> None:
    """Skip the §:GEN momentti reinstatement preamble (old Pattern B2, 2502-2519).

    After the ``M MOMENTTI:ILL/GEN`` host: an optional comma; a run of
    reinstatement / citation / provenance SPANS (a bare ``tilalle`` token is NOT
    skipped here); then, only if the next token is a NUM/LETTER, a forward scan
    to the first ``uusi`` that skips through to just after a closing
    tilalle / reinstatement token — and rewinds if no such closer precedes the
    next ``uusi`` (or a VERB intervenes).
    """
    _optional_comma(scan)
    while _at(scan, *_GEN_REINST_SPANS):
        scan.advance()

    # ``§:n M momenttiin, [provenance], ja uusi K kohta`` continuation form (the
    # GEN sibling of the §:ILL ``ja uusi`` skip). Position-gated on a directly
    # following ``uusi`` so a coordinated separate target keeps its separator.
    _skip_conj_before_uusi(scan)

    saved = scan.pos
    if not _at(scan, "NUM", "LETTER"):
        return
    toks = scan.cur.tokens
    i = scan.pos
    while i < len(toks) and toks[i].cat != "UUSI":
        if toks[i].cat in _TILALLE_OR_REINST:
            scan.goto(i + 1)
            return
        if toks[i].cat == "VERB":
            break
        i += 1
    scan.goto(saved)


# Reinstatement / citation / provenance spans skipped between a DOC:ILL anchor
# (``lakiin`` / ``asetukseen``) and ``uusi`` (the old Pattern C's
# ``_REINST_OR_CITE | {PROVENANCE_SPAN}`` — notably this does NOT include a bare
# ``tilalle`` token, so a residual ``tilalle`` after the run leaves ``uusi``
# unreachable and the arm declines, exactly as the old parser does).
_DOC_REINST_SPANS = frozenset({"REINST_SPAN", "CITATION_SPAN", "PROVENANCE_SPAN"})


def _skip_doc_reinst_preamble(scan: _Scan) -> None:
    """Skip the DOC:ILL reinstatement preamble (old Pattern C, line 2651).

    A run of reinstatement / citation / provenance SPANS between the
    ``lakiin`` / ``asetukseen`` anchor and ``uusi``. A bare ``TILALLE`` token is
    deliberately NOT skipped (the old skip-set excludes it).
    """
    while _at(scan, *_DOC_REINST_SPANS):
        scan.advance()
    # ``lakiin, [provenance], ja uusi N §`` continuation form (the DOC sibling of
    # the §:ILL ``ja uusi`` skip). Position-gated on a directly following ``uusi``.
    _skip_conj_before_uusi(scan)


# ---------------------------------------------------------------------------
# Sub-target recognition (faithful narrowing of _insertion_sub_target).
#
# Only the clean heading / momentti / kohta arms are recognized. The letter-only
# and archaic arms remain intentionally narrow.
# ---------------------------------------------------------------------------


def _recognize_sub_target(scan: _Scan, sec: str, chapter: str, part: str, mom_ctx: int) -> list[InsNode] | None:
    """After ``uusi``, recognize a momentti/kohta sub-target. None if not clean.

    Faithful to ``_insertion_sub_target`` restricted to the in-scope arms:

      * ``uusi otsikko``             (section heading facet insert)
      * ``uusi N momentin M kohta``  (genitive momentti container + kohta)
      * ``uusi N momentti``          (nominative momentti insert)
      * ``uusi N kohta``             (kohta insert, defaulting momentti to ctx or 1)

    Any reading that needs reinstatement is declined (returns None). An archaic
    ``näin kuuluva`` lead-in between ``uusi`` and the sub-target is skipped
    (faithful to the old parser, line 1891).
    """
    _skip_optional_comma_nain_kuuluva(scan)

    if _at(scan, "OTSIKKO"):
        scan.advance()
        return [
            InsNode(
                kind=TargetKind.SECTION,
                label=sec,
                chapter=chapter,
                part=part,
                sub_target=InsSubTarget(facet=FacetKind.HEADING),
            )
        ]

    nums = _number_list(scan)
    if not nums:
        # Letter-only item: ``uusi b kohta`` (old _insertion_sub_target 1931-1944).
        saved_let = scan.pos
        let = _letter(scan)
        if let is not None and _at(scan, "KOHTA"):
            scan.advance()
            eff_mom = mom_ctx or 1
            return [
                InsNode(
                    kind=TargetKind.SECTION,
                    label=sec,
                    chapter=chapter,
                    part=part,
                    sub_target=InsSubTarget(momentti=eff_mom, item=let),
                )
            ]
        scan.goto(saved_let)
        return None

    # ``uusi N momentin M kohta`` — genitive momentti is a container qualifier
    # for a kohta insertion into the existing momentti N.
    if _at_cat_case(scan, "MOMENTTI", "GEN") and nums[0][0].isdigit():
        saved = scan.pos
        scan.advance()
        kohta_nums = _number_list(scan)
        if kohta_nums and _at(scan, "KOHTA"):
            scan.advance()
            mom = int(nums[0][0])
            out: list[InsNode] = []
            for kn, ksf in kohta_nums:
                for rk in _expand_range_single(kn):
                    out.append(
                        InsNode(
                            kind=TargetKind.SECTION,
                            label=sec,
                            chapter=chapter,
                            part=part,
                            sub_target=InsSubTarget(momentti=mom, item=rk + ksf),
                        )
                    )
            return out
        scan.goto(saved)

    if _at(scan, "MOMENTTI"):
        scan.advance()
        out = []
        for n, sf in nums:
            for rn in _expand_range_single(n):
                out.append(
                    InsNode(
                        kind=TargetKind.SECTION,
                        label=sec,
                        chapter=chapter,
                        part=part,
                        sub_target=InsSubTarget(
                            momentti=int(rn) if rn.isdigit() else 0,
                            momentti_suffix=sf,
                        ),
                    )
                )
        return out

    if _at(scan, "KOHTA"):
        scan.advance()
        eff_mom = mom_ctx or 1
        out = []
        for n, sf in nums:
            for rn in _expand_range_single(n):
                out.append(
                    InsNode(
                        kind=TargetKind.SECTION,
                        label=sec,
                        chapter=chapter,
                        part=part,
                        sub_target=InsSubTarget(momentti=eff_mom, item=rn + sf),
                    )
                )
        return out

    # ``uusi N §`` / ``uusi N luku`` — a whole-section / whole-chapter insert that
    # the old ``_insertion_sub_target`` (lines 2008-2029) also recognizes at a
    # sub-target position. This is the continuation arm a chained insertion folds
    # into the same §:ILL/§:GEN batch (``130 §:ään uusi 2 ja 3 momentti sekä uusi
    # 145 a §``): the ``145 a §`` is a fresh whole-section insert (the host
    # ``sec`` is not its scope), kept in the batch by the shared witness span.
    if _at(scan, "PYKALA"):
        scan.advance()
        return [
            InsNode(kind=TargetKind.SECTION, label=n + sf, chapter=chapter, part=part)
            for n, sf in nums
        ]
    if _at(scan, "LUKU"):
        scan.advance()
        return [
            InsNode(kind=TargetKind.CHAPTER, label=n + sf, part=part)
            for n, sf in nums
        ]

    return None


def _recognize_alakohta_insert_into_item(
    scan: _Scan,
    sec: str,
    chapter: str,
    part: str,
    mom: int,
    item: str,
) -> list[InsNode] | None:
    """Recognize ``K kohtaan uusi c alakohta`` with the alakohta as its own level.

    The kohta (``K``) and alakohta (``c``) are distinct hierarchy levels
    (§ -> momentti -> kohta -> alakohta); the alakohta is carried in the
    sub-target's ``subitem`` slot rather than collapsed into the kohta label.
    """
    saved = scan.pos
    item_nums = _number_list(scan)
    if item_nums is None or len(item_nums) != 1 or not _at_cat_cases(scan, "KOHTA", "ILL", "GEN"):
        scan.goto(saved)
        return None
    base_item = item_nums[0][0] + item_nums[0][1]
    if base_item != item:
        scan.goto(saved)
        return None
    scan.advance()
    _optional_comma(scan)
    while _at(scan, *_GEN_REINST_SPANS):
        scan.advance()
        _optional_comma(scan)
    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    letters = _letter_list(scan)
    if not letters:
        letter = _letter(scan)
        letters = [letter] if letter is not None else []
    if letters and _at(scan, "DASH"):
        scan.advance()
    if not letters or not _at(scan, "ALAKOHTA"):
        scan.goto(saved)
        return None
    scan.advance()
    return [
        InsNode(
            kind=TargetKind.SECTION,
            label=sec,
            chapter=chapter,
            part=part,
            sub_target=InsSubTarget(momentti=mom, item=base_item, subitem=letter),
            witness_rule_id="fi.insertion_alakohta_into_item",
        )
        for letter in letters
    ]


def _consume_same_section_alakohta_insert_continuations(
    scan: _Scan,
    sec: str,
    chapter: str,
    part: str,
    mom: int,
    out: list[InsNode],
) -> None:
    while True:
        saved = scan.pos
        if _sep(scan) is None:
            scan.goto(saved)
            return
        after_sep = scan.pos
        if _at_cat_case(scan, "MOMENTTI", "GEN"):
            scan.advance()
            item_nums = _number_list(scan) or []
            if len(item_nums) != 1:
                scan.goto(saved)
                return
            item_label = item_nums[0][0] + item_nums[0][1]
            scan.goto(after_sep)
            scan.advance()  # consume MOMENTTI:GEN
            more = _recognize_alakohta_insert_into_item(
                scan,
                sec,
                chapter,
                part,
                mom,
                item_label,
            )
            if not more:
                scan.goto(saved)
                return
            out.extend(more)
            continue
        item_nums = _number_list(scan) or []
        if len(item_nums) != 1:
            scan.goto(saved)
            return
        item_label = item_nums[0][0] + item_nums[0][1]
        scan.goto(after_sep)
        more = _recognize_alakohta_insert_into_item(
            scan,
            sec,
            chapter,
            part,
            mom,
            item_label,
        )
        if not more:
            scan.goto(saved)
            return
        out.extend(more)


# A placeholder label/chapter the bare-anaphoric recognizer stamps on its
# InsNodes; the driver overwrites it with the resolved anaphoric section /
# chapter (the recognizer is pure and never sees the prior-batch context).
_ANAPHORIC_PLACEHOLDER = ""


@dataclass(frozen=True, slots=True)
class ParsedAnaphoricSubTarget:
    """A bare anaphoric ``[§:ILL|§:GEN M momenttiin|momenttiin] uusi <sub>`` arm.

    The recognizer (``recognize_bare_anaphoric_sub_target``) is PURE: it consumes
    the structural-noun anaphor + reinstatement skip + ``uusi`` + the inserted
    momentti/kohta sub-target, and emits ``InsNode``s carrying the parsed
    momentti/item but PLACEHOLDER section/chapter. The driver fills the resolved
    anaphoric ``(section, chapter)`` (and, for the ``momenttiin`` reading, the
    context momentti) from its :class:`VerbGroupContext`.

    ``momentti_from_context`` is True for the bare ``[mainittuun] momenttiin uusi
    K kohta`` reading: the kohta's host momentti is the LAST-mentioned momentti,
    which only the driver knows — it stamps it onto every emitted node. For the
    ``§:ään`` and ``§:n M momenttiin`` readings the momentti is explicit in the
    text (or defaulted to 1 by ``_recognize_sub_target``), so the flag is False.
    """

    span: Span
    nodes: tuple[InsNode, ...]
    momentti_from_context: bool


def recognize_bare_anaphoric_sub_target(
    scan: _Scan,
) -> ParsedAnaphoricSubTarget | None:
    """Recognize ``[§:ILL | §:GEN M momenttiin | momenttiin] uusi <sub>`` at cursor.

    The anaphoric determiner (``sanottuun`` / ``mainittuun`` / …) has ALREADY been
    consumed by the driver; the cursor sits on the structural-noun anaphor. A pure
    narrowing of the PYKALA / MOMENTTI branches of the old
    ``_parse_anaphoric_determiner_insert``:

      * ``§:ILL [reinst] uusi <sub>``      — section anaphora (``sanottuun
        pykälään uusi 5 momentti``); host = prior section, momentti from the text.
      * ``§:GEN M MOMENTTI:ILL uusi <sub>`` — section-genitive then momentti
        (``saman pykälän 2 momenttiin uusi 4 kohta``); the explicit ``M`` is the
        kohta's host momentti.
      * ``MOMENTTI:ILL uusi <sub>``         — momentti anaphora (``mainittuun
        momenttiin uusi 5 kohta``); the kohta's host momentti is the prior
        momentti (``momentti_from_context``).

    Emits ``InsNode``s with placeholder section/chapter for the driver to fill.
    Returns None (cursor restored) for any other shape. The recognizer stays PURE:
    it never reads the prior-batch context, so it cannot itself decide the bare
    ``momenttiin`` reading is valid (the driver declines if no prior momentti).
    """
    saved = scan.pos
    t = scan.peek()
    if t is None:
        return None

    # ``§:ään [reinst/prov] uusi <sub>`` — section anaphora.
    if t.cat == "PYKALA" and t.case == "ILL":
        scan.advance()  # consume §:ILL
        _optional_comma(scan)
        while _at(scan, *_ILL_REINST_SPANS):
            scan.advance()
        _optional_comma(scan)
        if not _consume_uusi(scan):
            scan.goto(saved)
            return None
        nodes = _recognize_sub_target(
            scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", 0
        )
        if nodes:
            return ParsedAnaphoricSubTarget(
                span=Span(saved, scan.pos),
                nodes=tuple(nodes),
                momentti_from_context=False,
            )
        scan.goto(saved)
        return None

    # ``§:n M momenttiin uusi <sub>`` — section-genitive then explicit momentti.
    if t.cat == "PYKALA" and t.case == "GEN":
        scan.advance()  # consume §:GEN
        mom_nums = _number_list(scan)
        if mom_nums and _at_cat_case(scan, "MOMENTTI", "ILL"):
            mom_num = int(mom_nums[0][0]) if mom_nums[0][0].isdigit() else 0
            scan.advance()  # consume MOMENTTI:ILL
            _optional_comma(scan)
            if _consume_uusi(scan):
                nodes = _recognize_sub_target(
                    scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", mom_num
                )
                if nodes:
                    return ParsedAnaphoricSubTarget(
                        span=Span(saved, scan.pos),
                        nodes=tuple(nodes),
                        momentti_from_context=False,
                    )
        scan.goto(saved)
        return None

    # ``momenttiin uusi <sub>`` — momentti anaphora (host momentti from context).
    if t.cat == "MOMENTTI" and t.case == "ILL":
        scan.advance()  # consume MOMENTTI:ILL
        _optional_comma(scan)
        if _consume_uusi(scan):
            # The host momentti is supplied by the driver; recognize the kohta
            # sub-target with a zero placeholder, which the driver overwrites.
            nodes = _recognize_sub_target(
                scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", 0
            )
            if nodes:
                return ParsedAnaphoricSubTarget(
                    span=Span(saved, scan.pos),
                    nodes=tuple(nodes),
                    momentti_from_context=True,
                )
        scan.goto(saved)
        return None

    return None


def recognize_numbered_bare_anaphoric_momentti_insert(
    scan: _Scan,
) -> ParsedAnaphoricSubTarget | None:
    """Recognize ``N momenttiin uusi <sub>`` with the section supplied by context."""
    saved = scan.pos
    mom_nums = _number_list(scan)
    if not mom_nums or len(mom_nums) != 1 or not _at_cat_case(scan, "MOMENTTI", "ILL"):
        scan.goto(saved)
        return None
    mom_num = int(mom_nums[0][0]) if mom_nums[0][0].isdigit() else 0
    scan.advance()  # consume MOMENTTI:ILL
    _optional_comma(scan)
    while _at(scan, *_GEN_REINST_SPANS):
        scan.advance()
        _optional_comma(scan)
    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    nodes = _recognize_sub_target(
        scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", mom_num
    )
    if not nodes:
        scan.goto(saved)
        return None
    return ParsedAnaphoricSubTarget(
        span=Span(saved, scan.pos),
        nodes=tuple(nodes),
        momentti_from_context=False,
    )


def recognize_bare_anaphoric_chapter_insert(
    scan: _Scan, verb: SourceVerb | None
) -> list[InsNode] | None:
    """Recognize a bare ``lukuun [reinst] uusi numlist (§ | luku)`` chapter insert.

    The anaphoric determiner (``mainittuun`` / ``samaan`` / …) has ALREADY been
    consumed by the driver; the cursor sits on a NUMBER-less ``LUKU:ILL`` — the
    ``said chapter``, whose number is the inherited running chapter. A pure
    narrowing of the old Pattern E: an optional
    reinstatement span and a ``<nums> §:GEN tilalle`` partial-reinstatement clause
    (taken only when tilalle-closed), then ``uusi numlist (§ | luku)`` — or, under
    ``LISATA``, the same number-list with the ``uusi`` left implicit.

    The emitted ``InsNode``s carry a PLACEHOLDER chapter the driver fills with the
    inherited chapter. Returns None (cursor restored) for any other shape.
    """
    saved = scan.pos
    if not _at_cat_case(scan, "LUKU", "ILL"):
        return None
    scan.advance()  # consume bare LUKU:ILL
    if _at(scan, *_TILALLE_OR_REINST):
        scan.advance()

    # Residual ``<nums> §:GEN tilalle`` partial-reinstatement clause.
    saved_rf = scan.pos
    rf_nums = _number_list(scan)
    if rf_nums and _at_cat_case(scan, "PYKALA", "GEN"):
        scan.advance()
        if _at(scan, *_TILALLE_OR_REINST):
            scan.advance()
        else:
            scan.goto(saved_rf)
    elif rf_nums:
        scan.goto(saved_rf)

    if _consume_uusi(scan):
        nums2 = _number_list(scan)
        if nums2 and _at(scan, "PYKALA"):
            scan.advance()
            return [
                InsNode(kind=TargetKind.SECTION, label=n + sf, chapter=_ANAPHORIC_PLACEHOLDER)
                for n, sf in nums2
            ]
        scan.goto(saved)
        return None

    # No-``uusi`` LISATA fallback: ``lukuun numlist (§ | luku)`` (uusi implicit).
    if verb == SourceVerb.LISATA:
        scan.goto(saved)
        scan.advance()  # re-consume bare LUKU:ILL
        nums2 = _number_list(scan)
        t = scan.peek()
        if nums2 and t is not None and t.cat in ("PYKALA", "LUKU") and t.case != "GEN":
            kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
            scan.advance()
            return [
                InsNode(kind=kind, label=n + sf, chapter=_ANAPHORIC_PLACEHOLDER)
                for n, sf in nums2
            ]
    scan.goto(saved)
    return None


def recognize_inverted_lukuun_chapter_insert_batch(
    scan: _Scan,
    effective_part: str,
    verb: SourceVerb | None,
) -> list[InsNode] | None:
    """Recognize ``lukuun N uuden/uudet section-list [§]`` insert batches.

    Real witness: 1998/958 over 1992/1715 spells the destination chapter after
    ``lukuun`` (``lukuun 5 uudet 21 a, 21 b ja 23 a``), unlike the common
    ``5 lukuun uusi ...`` order.  The closing ``§:n`` may appear only after the
    final arm and scopes the whole batch.
    """
    if verb != SourceVerb.LISATA:
        return None
    saved = scan.pos
    out: list[InsNode] = []

    while True:
        arm_saved = scan.pos
        if not _at_cat_case(scan, "LUKU", "ILL"):
            scan.goto(arm_saved)
            break
        scan.advance()
        chap = _number_list(scan)
        if not chap or len(chap) != 1:
            scan.goto(saved)
            return None
        chapter = chap[0][0] + chap[0][1]
        if not _consume_uusi(scan):
            scan.goto(saved)
            return None
        nums = _number_list(scan)
        if not nums:
            scan.goto(saved)
            return None
        out.extend(
            InsNode(kind=TargetKind.SECTION, label=n + sf, chapter=chapter, part=effective_part)
            for n, sf in nums
        )

        py_saved = scan.pos
        if _at(scan, "PYKALA"):
            scan.advance()

        cont_saved = scan.pos
        if _sep(scan) is None:
            scan.goto(cont_saved)
            return out
        if _at_cat_case(scan, "LUKU", "ILL"):
            continue
        scan.goto(cont_saved)
        if _at(scan, "END_SENTINEL_SPAN") or scan.peek() is None:
            return out
        scan.goto(py_saved)
        return out

    scan.goto(saved)
    return None


@dataclass(frozen=True, slots=True)
class ParsedCrossVerbAnaphoricInsert:
    """A cross-verb-group anaphoric insert resolved against a *prior* group.

    A pure narrowing of the retired surface parser's ``_verb_group`` anaphoric fallback
    (sp:4942-5028): a LISATA verb group whose target is named only by reference to
    a section established in an EARLIER verb group::

        muutetaan … 5 §:n 1 momentti sekä lisätään sanottuun pykälään uusi 3 momentti

    The ``sanottuun pykälään`` determiner is lexed away into a sentinel span (or a
    bare WORD run), leaving the group opening on a bare ``uusi N momentti`` (or
    ``mainittuun momenttiin uusi N kohta``). The host section is NOT in this
    group's nodes — it is the last section the *discourse* mentioned, which only
    the cross-group :class:`VerbGroupContext` knows. The recognizer is therefore
    PURE: it consumes the arm and emits placeholder-section ``InsNode``s; the
    driver fills the resolved ``(prev_sec, prev_ch)`` and the host momentti.

    Two shapes, faithful to the old fallback's two patterns:

      * ``[words] MOMENTTI:ILL [reinst] uusi <sub>`` — the old ``fi.cross_verb_momentti``
        arm (sp:4945-4987); ``host_from_momentti`` is True.
      * ``[words] uusi <sub>``                       — the old ``fi.cross_verb_bare_uusi``
        arm (sp:4989-5028); ``host_from_momentti`` is False.

    The kohta sub-target's host momentti is always the prior-momentti context
    (``mom_ctx or 1`` inside ``_recognize_sub_target``), so both patterns supply
    the context momentti identically; ``host_from_momentti`` only selects the
    witness rule_id the driver stamps.
    """

    span: Span
    nodes: tuple[InsNode, ...]
    host_from_momentti: bool


def recognize_cross_verb_anaphoric_insert(
    scan: _Scan, prev_mom: int
) -> ParsedCrossVerbAnaphoricInsert | None:
    """Recognize a cross-verb-group anaphoric insert at a verb-group's first target.

    The cursor sits at the group's post-sentinel first-target position. ``prev_mom``
    is the last-mentioned momentti from the cross-group context (used as the kohta
    host, ``prev_mom or 1``). Faithful port of the old ``_verb_group`` anaphoric
    fallback: it skips a leading bare-WORD run (a
    determiner the lexer did not absorb into a sentinel span), then tries the two
    patterns in old order — ``MOMENTTI:ILL uusi <sub>`` first, then bare
    ``uusi <sub>``. Emits placeholder-section/chapter nodes for the driver to fill.

    Returns None (cursor fully restored) for any other shape.

    Only a SUB-TARGET insert (a momentti / kohta INTO the prior section) is owned
    here: a bare whole-section / whole-chapter insert (``lisätään … uusi N §`` /
    ``uusi N luku``) is NOT cross-group anaphora — the old parser keeps it via the
    normal ``_target_list`` insertion path (``fi.insertion_section``), never the
    anaphoric fallback (which only fires after ``_target_list`` returns ``[]``). So
    a parse whose nodes carry no ``sub_target`` is declined here, leaving such a
    clause to the (separately-wired) insertion family / decline path.
    """
    saved = scan.pos

    def _all_sub_targeted(nodes: list[InsNode]) -> bool:
        return bool(nodes) and all(n.sub_target is not None for n in nodes)

    # Pattern 1: ``[words] MOMENTTI:ILL [reinst] uusi <sub>`` (fi.cross_verb_momentti).
    while _at(scan, "WORD"):
        scan.advance()
    if _at_cat_case(scan, "MOMENTTI", "ILL"):
        scan.advance()  # consume MOMENTTI:ILL
        if _at(scan, *_ILL_REINST_SPANS):
            scan.advance()
        if _consume_uusi(scan):
            nodes = _recognize_sub_target(
                scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", prev_mom or 1
            )
            if nodes and _all_sub_targeted(nodes):
                return ParsedCrossVerbAnaphoricInsert(
                    span=Span(saved, scan.pos),
                    nodes=tuple(nodes),
                    host_from_momentti=True,
                )

    # Pattern 2: ``[words] uusi <sub>`` (fi.cross_verb_bare_uusi).
    scan.goto(saved)
    while _at(scan, "WORD"):
        scan.advance()
    if _consume_uusi(scan):
        nodes = _recognize_sub_target(
            scan, _ANAPHORIC_PLACEHOLDER, _ANAPHORIC_PLACEHOLDER, "", prev_mom or 1
        )
        if nodes and _all_sub_targeted(nodes):
            return ParsedCrossVerbAnaphoricInsert(
                span=Span(saved, scan.pos),
                nodes=tuple(nodes),
                host_from_momentti=False,
            )

    scan.goto(saved)
    return None


# ---------------------------------------------------------------------------
# Whole-target insertion list: ``uusi numlist (§ | luku | osa)``.
# ---------------------------------------------------------------------------


def _recognize_whole_target_list(
    scan: _Scan, chapter: str, part: str
) -> list[InsNode] | None:
    """Recognize ``numlist (§ | luku | osa)`` after ``uusi`` (whole-target inserts).

    Faithful to the old Pattern D structural-noun dispatch (lines 2910-2960):

      * ``numlist OSA``                    → whole-part inserts.
      * ``numlist §:GEN M momentti/kohta`` → a sub-target insert into ``§``.
      * ``numlist §:GEN`` (no momentti/kohta) → the genitive whole-section
        *stylistic* variant (``uuden N §:n``); the old parser consumes the §:GEN
        and emits a plain whole-section insert, so it is reproduced here.
      * ``numlist §`` / ``numlist luku`` (nominative/illative) → plain
        whole-section / whole-chapter inserts.

    The malformed ``§ luku`` chapter-repair form is owned separately below:
    it is a source-pathology recovery, not an ordinary whole-section close.
    """
    nums = _number_list(scan)
    if not nums:
        return None
    t = scan.peek()
    if t is None:
        return None
    if t.cat == "OSA":
        scan.advance()
        return [InsNode(kind=TargetKind.PART, label=n + sf, chapter=chapter, part=part) for n, sf in nums]
    if t.cat not in ("PYKALA", "LUKU"):
        return None

    # ``numlist §:GEN M momentti/kohta`` — a sub-target insert into the single
    # section (old Pattern D, lines 2916-2947). Only the §:GEN form carries this.
    if t.cat == "PYKALA" and t.case == "GEN":
        saved_gen = scan.pos
        scan.advance()  # consume §:GEN
        sub_nums = _number_list(scan)
        st = scan.peek()
        if sub_nums and st is not None and st.cat in ("MOMENTTI", "KOHTA"):
            is_kohta = st.cat == "KOHTA"
            scan.advance()
            sec_num = nums[0][0] + nums[0][1]
            out: list[InsNode] = []
            for n, sf in sub_nums:
                for rn in _expand_range_single(n):
                    if is_kohta:
                        st_sub = InsSubTarget(momentti=1, item=rn + sf)
                    else:
                        st_sub = InsSubTarget(
                            momentti=int(rn) if rn.isdigit() else 0,
                            momentti_suffix=sf,
                        )
                    out.append(
                        InsNode(
                            kind=TargetKind.SECTION,
                            label=sec_num,
                            chapter=chapter,
                            part=part,
                            sub_target=st_sub,
                        )
                    )
            return out
        # Plain genitive whole-section stylistic variant (``uuden N §:n`` with no
        # momentti/kohta). The old parser restores to the §:GEN (saved_gen here),
        # falls through to the whole-section emit below (kind=SECTION, consume the
        # §, one node per number) — the §:GEN is NOT a malformed ``§ luku`` form
        # (a NOM LUKU never directly follows a GEN §:n), so the chapter-repair
        # guard cannot fire. Rewind and let the shared whole-section tail own it.
        scan.goto(saved_gen)

    # Malformed ``§ luku`` (PYKALA immediately followed by a NOM LUKU) is a
    # source-pathology serialization used by the incumbent parser to encode a
    # chapter insertion (``lakiin uusi 7 a § luku``).  Own only this exact,
    # adjacent token shape.  The witness names the recovery so the malformed
    # source is not silently normalized into an ordinary section insert.
    if t.cat == "PYKALA":
        t1 = scan.peek(1)
        if t1 is not None and t1.cat == "LUKU" and t1.case == "NOM":
            scan.advance()
            scan.advance()
            return [
                InsNode(
                    kind=TargetKind.CHAPTER,
                    label=n + sf,
                    chapter=chapter,
                    part=part,
                    witness_rule_id="fi.insertion_malformed_section_luku_chapter",
                )
                for n, sf in nums
            ]
    kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
    scan.advance()
    return [InsNode(kind=kind, label=n + sf, chapter=chapter, part=part) for n, sf in nums]


def _at_phrase_end(scan: _Scan) -> bool:
    """True when the cursor sits at the end of the operative phrase.

    The end is either past the last token, or on an ``END`` / ``END_SENTINEL_SPAN``
    marker (faithful to the old Pattern D ``pt.cat in {END, END_SENTINEL_SPAN}``
    test at the retired surface parser — including the case where the END_SENTINEL
    was the immediately-preceding token and ``s.peek()`` is now ``None``).
    """
    t = scan.peek()
    if t is None:
        return True
    return t.cat in ("END", "END_SENTINEL_SPAN")


_APPENDIX_RESIDUE_FILLER = frozenset(
    {
        "COMMA",
        "CONJ",
        "DASH",
        "SEKA",
        "UUSI",
        "LIITE",
        "NUM",
        "LETTER",
        "END",
        "END_SENTINEL_SPAN",
    }
)


def _terminal_uusi_liite_residue_start(scan: _Scan, hard: int) -> int | None:
    """Locate a terminal ``[sep] uusi liite [numbers]`` residue.

    The incumbent parser accepts the operative section/chapter arms before this
    construction and then drops the appendix arm.  The grammar must therefore
    bound its current arm's structural scan at the separator that opens this
    *known benign* residue, while still declining any tail containing another
    legal structural noun.  This helper is intentionally narrower than the
    general appendix recognizer: it only recognizes an explicit ``uusi liite``
    arm and requires the rest of the stream to contain appendix label fragments
    and separators through the clause terminator.
    """
    toks = scan.cur.tokens
    start = scan.pos
    for i in range(start, min(hard, len(toks))):
        if toks[i].cat != "UUSI":
            continue
        if i > start and toks[i - 1].cat not in {"COMMA", "CONJ", "SEKA", "DASH"}:
            continue
        if i + 1 >= hard or toks[i + 1].cat != "LIITE":
            continue
        for token in toks[i:hard]:
            if token.cat not in _APPENDIX_RESIDUE_FILLER:
                break
        else:
            return i if i == start else i - 1
    return None


def _terminal_appendix_reinstatement_residue(scan: _Scan, start: int) -> bool:
    """Recognize a terminal dropped appendix-reinstatement arm.

    Some DOC-level insertion lists end with a source-pathology tail such as
    ``asetuksesta ... kumotun C liitteen tilalle uusi C liite``.  The incumbent
    parser keeps the preceding operative section inserts and emits no appendix
    node for this arm.  The continuation fold may therefore hand the tail back
    to the outer driver, but only for this closed, typed residue shape.

    The check requires a source appendix before ``TILALLE``, a new appendix
    after ``UUSI``, and no other structural legal noun or verb.  Unknown tokens
    fail closed so this helper cannot turn arbitrary prose into a benign drop.
    """
    toks = scan.cur.tokens
    saw_source_liite = False
    saw_tilalle = False
    saw_new_liite = False
    saw_uusi = False
    for token in toks[start:]:
        cat = token.cat
        if cat in {
            "VERB",
            "PYKALA",
            "MOMENTTI",
            "KOHTA",
            "LUKU",
            "OTSIKKO",
            "VALIOTSIKKO",
        }:
            return False
        if cat == "LIITE":
            if saw_tilalle:
                saw_new_liite = True
            else:
                saw_source_liite = True
            continue
        if cat == "TILALLE":
            if not saw_source_liite:
                return False
            saw_tilalle = True
            continue
        if cat == "UUSI":
            if not saw_tilalle:
                return False
            saw_uusi = True
            continue
        if cat not in {
            "COMMA",
            "CONJ",
            "DASH",
            "SEKA",
            "DOC",
            "WORD",
            "NUM",
            "LETTER",
            "END",
            "END_SENTINEL_SPAN",
            "TEMPORAL",
            "PROVENANCE_SPAN",
            "CITATION_SPAN",
            "REINST_SPAN",
        }:
            return False
    return saw_source_liite and saw_tilalle and saw_uusi and saw_new_liite


# Anaphor pronouns (``sen`` / ``niiden`` …) that introduce the placement of a new
# heading relative to the JUST-INSERTED section(s).  Keep this vocabulary local to
# the typed residue recognizers: a generic WORD + ``edellä`` predicate would make
# arbitrary prose a legal continuation boundary.
_ANAPHOR_HEADING_LEMMAS = frozenset({"se", "sen", "ne", "niiden", "niitä"})


def _explicit_heading_continuation_start(scan: _Scan, hard: int) -> int | None:
    """Locate a separator-led explicit ``§:n edelle uusi otsikko`` arm.

    A bare insertion whose document/name sentinel was consumed before the
    cursor can be followed by a typed heading-placement target.  The outer
    driver owns that heading node (and any later insertion); this helper only
    bounds the insertion recognizer's structural guard at the heading arm.  It
    does not swallow the heading or authorize a mutation by itself.
    """
    toks = scan.cur.tokens
    start = scan.pos
    for i in range(start, min(hard, len(toks))):
        if toks[i].cat != "PYKALA" or toks[i].case != "GEN":
            continue
        target_start = i - 1
        while target_start > start and toks[target_start - 1].cat in {
            "NUM",
            "LETTER",
            "DASH",
        }:
            target_start -= 1
        if target_start == start or toks[target_start - 1].cat not in {
            "COMMA",
            "CONJ",
            "SEKA",
            "DASH",
        }:
            continue
        j = i + 1
        if j >= hard or toks[j].cat != "EDELLA":
            continue
        j += 1
        if j < hard and toks[j].cat == "UUSI":
            j += 1
        if j >= hard or toks[j].cat not in {"OTSIKKO", "VALIOTSIKKO"}:
            continue
        return target_start - 1
    return None


def _anaphoric_heading_continuation_start(scan: _Scan, hard: int) -> int | None:
    """Locate the first separator-led anaphoric heading residue.

    A bare whole-target insertion may be followed by a *chain* of dropped
    presentation residues, for example ``uusi 5 § ja sen edelle uusi
    väliotsikko, uusi 6 § ja sen edelle uusi väliotsikko``.  The existing
    terminal-residue helper intentionally handles only one residue; using it as
    the whole-target guard therefore over-declines a real continuation chain.

    This helper only returns a boundary for the exact typed residue shape the
    parser driver already consumes without minting a node:

    ``[separator] <known anaphor> EDELLA [UUSI] [N LUKU:GEN] (OTSIKKO|VALIOTSIKKO)``.

    The returned index is the leading separator, so the current insertion arm
    closes before the residue and the outer loop owns both the residue and any
    following insertion arm.  Unknown words, explicit ``§:GEN edelle`` targets,
    and malformed heading payloads fail closed and leave the clause out of scope.
    """
    toks = scan.cur.tokens
    start = scan.pos
    separators = {"COMMA", "CONJ", "SEKA", "DASH"}
    for edella_idx in range(start, min(hard, len(toks))):
        if toks[edella_idx].cat != "EDELLA" or edella_idx == 0:
            continue
        anaphor = toks[edella_idx - 1]
        if (
            anaphor.cat != "WORD"
            or (anaphor.lemma or anaphor.text).lower() not in _ANAPHOR_HEADING_LEMMAS
        ):
            continue
        leading = edella_idx - 2
        if leading < start or toks[leading].cat not in separators:
            continue

        j = edella_idx + 1
        if j < hard and toks[j].cat == "UUSI":
            j += 1
        if j < hard and toks[j].cat == "NUM":
            j += 1
            if j < hard and toks[j].cat == "LETTER":
                j += 1
            if j < hard and toks[j].cat == "LUKU" and toks[j].case == "GEN":
                j += 1
        elif j < hard and toks[j].cat == "LUKU" and toks[j].case == "GEN":
            j += 1
        if j < hard and toks[j].cat in {"OTSIKKO", "VALIOTSIKKO"}:
            return leading
    return None


def recognize_bare_uusi_whole_target(
    scan: _Scan, chapter: str, part: str
) -> list[InsNode] | None:
    """Recognize the citation-stripped bare-``uusi`` whole-target insert (old Pattern D).

    The cursor sits ON the ``uusi`` opening a LISATA/SIIRTAA whole-target insertion
    whose document anchor (``lakiin`` / ``asetukseen``) or authority / title lead-in
    has already been stripped to a sentinel span the driver consumed — so the
    operative phrase opens directly on ``uusi <numlist> …``. A pure narrowing of
    the old Pattern D, restricted to the clean whole-target
    outcomes that ``_recognize_whole_target_list`` does NOT already own at a bare
    cursor:

      * ``uusi <numlist> [ja/sekä uusi <numlist>]… (§ | luku)`` — chained
        whole-section / whole-chapter inserts (``uusi 76 a ja uusi 84 b §``).
      * ``uusi <numlist> osa``                                 — whole-part inserts.
      * ``uusi <numlist>`` END-terminated (NO structural noun) — the historical
        bare-section insert (``uusi 19 b`` / ``uusi 8 a, 14 a ja 24 a``), where the
        ``§`` token is absent before the END marker.
      * ``uusi <numlist> §:n M momentti/kohta``                — single-section
        sub-target insert (delegated to the shared whole-target recognizer).

    Emits with the INHERITED ``chapter`` / ``part`` (matching the old Pattern D's
    ``_insertion`` args). A trailing reinstatement / citation / provenance span
    AFTER the closing structural noun is NOT consumed — the old parser leaves it
    for the outer separator loop, so this recognizer stops at the target and the
    span stays for the driver. Returns None (cursor restored) for any other shape
    (headings, appendices, prefix/postfix-chapter folds, GEN-only authority forms),
    leaving them to decline through the broad guard.

    Dispatched BEFORE the broad provenance guard (like the DOC:ILL / LUKU:ILL arms)
    precisely so a trailing provenance span past the target does not wrongly trip
    the guard — the same faithfulness reason those arms are dispatched early.
    """
    saved = scan.pos

    # A downstream structural fold (``… ja sen edelle uusi väliotsikko`` heading
    # placement, an appendix / backref arm) the old parser folds into the SAME
    # batch span is out of scope: emitting just the leading section insert here
    # would silently DROP the fold. This recognizer is dispatched before the broad
    # structural-OOS guard (so a trailing PROVENANCE span past the target does not
    # wrongly decline), so it must reproduce that guard's structural scan itself,
    # to the next VERB / END. (Provenance spans are deliberately NOT scanned — they
    # legitimately trail the target and are left for the outer separator loop.)
    hard = _next_verb_or_end(scan)
    appendix_residue_start = _terminal_uusi_liite_residue_start(scan, hard)
    heading_continuation_start = _explicit_heading_continuation_start(scan, hard)
    anaphoric_heading_start = _anaphoric_heading_continuation_start(scan, hard)
    boundaries = tuple(
        boundary
        for boundary in (
            appendix_residue_start,
            heading_continuation_start,
            anaphoric_heading_start,
        )
        if boundary is not None
    )
    structural_scan_end = min(boundaries, default=hard)
    if _phrase_has_oos_token(scan, structural_scan_end, _OOS_STRUCTURAL_CATS):
        return None

    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    _skip_nain_kuuluva(scan)

    # A heading / appendix / prefix-chapter fold right after ``uusi`` is out of
    # scope here — bail so the broad guard / dedicated arms handle it.
    if _at(scan, "OTSIKKO", "VALIOTSIKKO", "LIITE"):
        scan.goto(saved)
        return None

    nums = _number_list(scan)
    if not nums:
        scan.goto(saved)
        return None

    # Chained ``sep uusi <numlist>`` groups before the final structural noun
    # (``uusi 76 a ja uusi 84 b §``), faithful to old Pattern D lines 3050-3059.
    all_nums = list(nums)
    while True:
        saved_chain = scan.pos
        if _sep(scan) is not None and _consume_uusi(scan):
            more = _number_list(scan)
            if more:
                all_nums.extend(more)
                continue
        scan.goto(saved_chain)
        break

    t = scan.peek()

    # ``uusi <numlist> osa`` — whole-part inserts.
    if t is not None and t.cat == "OSA":
        scan.advance()
        return [
            InsNode(kind=TargetKind.PART, label=n + sf, chapter=chapter, part=part)
            for n, sf in all_nums
        ]

    if t is not None and t.cat in ("PYKALA", "LUKU"):
        # ``uusi N §:n M momentti/kohta`` — single-section sub-target insert. Only
        # the GEN §:n form carries this; delegate to the shared recognizer (which
        # also handles the plain genitive whole-section stylistic variant).
        if t.cat == "PYKALA" and t.case == "GEN":
            saved_gen = scan.pos
            scan.advance()  # consume §:GEN
            sub_nums = _number_list(scan)
            st = scan.peek()
            if sub_nums and st is not None and st.cat in ("MOMENTTI", "KOHTA"):
                is_kohta = st.cat == "KOHTA"
                scan.advance()
                sec_num = nums[0][0] + nums[0][1]
                out: list[InsNode] = []
                for n, sf in sub_nums:
                    for rn in _expand_range_single(n):
                        if is_kohta:
                            st_sub = InsSubTarget(momentti=1, item=rn + sf)
                        else:
                            st_sub = InsSubTarget(
                                momentti=int(rn) if rn.isdigit() else 0,
                                momentti_suffix=sf,
                            )
                        out.append(
                            InsNode(
                                kind=TargetKind.SECTION,
                                label=sec_num,
                                chapter=chapter,
                                part=part,
                                sub_target=st_sub,
                            )
                        )
                return out
            # No momentti/kohta — GEN §:n is the whole-section stylistic variant.
            scan.goto(saved_gen)

        # Malformed section/luku is a source-pathology chapter repair.  Keep the
        # same typed recovery for a citation-stripped bare "uusi" arm; the
        # DOC-level arm below uses the identical rule id.
        if t.cat == "PYKALA":
            t1 = scan.peek(1)
            if t1 is not None and t1.cat == "LUKU" and t1.case == "NOM":
                scan.advance()
                scan.advance()
                return [
                    InsNode(
                        kind=TargetKind.CHAPTER,
                        label=n + sf,
                        chapter="",
                        witness_rule_id="fi.insertion_malformed_section_luku_chapter",
                    )
                    for n, sf in all_nums
                ]
        kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
        scan.advance()
        return [
            InsNode(kind=kind, label=n + sf, chapter=chapter, part=part)
            for n, sf in all_nums
        ]

    # ``uusi <numlist>`` END-terminated (NO structural noun) — historical bare
    # section insert (old Pattern D lines 3111-3114). Only fires at the phrase end
    # so a mid-list bare run (a number list that continues into another arm) is
    # left for the normal dispatch / decline path rather than mis-claimed here.
    if _at_phrase_end(scan):
        return [
            InsNode(kind=TargetKind.SECTION, label=n + sf, chapter=chapter, part=part)
            for n, sf in all_nums
        ]

    scan.goto(saved)
    return None


# ---------------------------------------------------------------------------
# Top-level insertion recognizer.
# ---------------------------------------------------------------------------


def recognize_insertion(
    scan: _Scan,
    chapter: str = "",
    part: str = "",
    verb: SourceVerb | None = None,
    *,
    started_with_citation_span: bool = False,
) -> ParsedInsertion | None:
    """Recognize a clean insertion batch at the cursor.

    Mirrors the in-scope arms of the retired surface parser's ``_insertion`` (Patterns A, A-1,
    A0/G, B2, B3, F, C, D), declining every out-of-scope feature. Returns a
    ``ParsedInsertion`` (the intermediate) or None (recoverable: the caller
    restores and treats the clause as out of scope).

    ``chapter`` / ``part`` are the intra-group inherited scope (empty at the
    first batch). The old parser threads ``effective_chapter = ch_pre or
    chapter`` so a later bare ``N §:ään uusi …`` arm inherits the preceding
    ``N luvun`` scope; this is reproduced here.

    ``verb`` is the verb-group verb (``None`` when unknown). Only ``LISATA``
    enables the no-``uusi`` DOC:ILL / LUKU:ILL fallback arms the old parser
    accepts (``lisätään … lakiin N §`` with the ``uusi`` left implicit).

    ``started_with_citation_span`` reproduces the old ``_target`` hint that this
    batch OPENED on a CITATION_SPAN (already consumed by the driver's sentinel
    skip) — it enables the ``nojalla`` authority lead-in skip on a citation-stamped
    authority list (``[CITE] N §:n nojalla uusi …``).
    """
    start = scan.pos

    # Citation-stamped authority lead-in (``N §:n nojalla uusi …``): the leading
    # GEN authority section is NOT an operative target; skip it so the insertion
    # anchors at ``uusi``. Probed before container context so the authority's own
    # chapter/part is not mistaken for the inserted entity's scope.
    saved_auth = scan.pos
    if _skip_authority_nojalla_lead_in(scan, started_with_citation_span) and _at(scan, "UUSI"):
        scan.advance()
        _skip_optional_comma_nain_kuuluva(scan)
        post_uusi = scan.pos
        auth_nodes = _recognize_whole_target_list(scan, chapter, part)
        if auth_nodes:
            return ParsedInsertion(span=Span(start, scan.pos), nodes=tuple(auth_nodes))
        # The ``nojalla`` authority lead-in fired but ``uusi`` is followed by a
        # bare number list with NO structural noun (``… nojalla uusi 8 b`` — the
        # old parser's historical bare-section insert). This is an out-of-scope
        # authority insertion the recogniser cannot reproduce; raise so the
        # driver declines rather than mis-reading the authority §:GEN list as a
        # plain section reference. A number list CLOSED by a structural noun
        # (``… uusi 2 momentti`` / ``… uusi 9 kohta``) is a genuine sub-target
        # insert instead — rewind and let the normal dispatch own it.
        scan.goto(post_uusi)
        bare_nums = _number_list(scan)
        bare_next = scan.peek()
        scan.goto(saved_auth)
        if bare_nums and (
            bare_next is None
            or bare_next.cat not in ("MOMENTTI", "KOHTA", "PYKALA", "LUKU", "OSA")
        ):
            raise OutOfScopeInsertion(
                "out-of-scope authority insertion (bare-number insert after nojalla lead-in)"
            )
    else:
        scan.goto(saved_auth)

    # Pre-parse optional container context (``N osan`` / ``N luvun``), exactly as
    # ``_insertion`` does before the pattern dispatch.
    part_pre = _part_ctx(scan) or ""
    ch_pre = _chapter_ctx(scan) or ""
    effective_part = part_pre or part
    effective_chapter = ch_pre or chapter

    # Leading reinstatement / citation preamble between the chapter / part scope
    # anchor and ``uusi`` (old ``_insertion`` lines 2320-2323: ``s.skip_cats(
    # _REINST_OR_CITE)``). A ``N luvun [siitä lailla X kumotun K §:n tilalle ―
    # REINST_SPAN] uusi M §`` collapses the whole reinstatement clause to one
    # leading span the old parser skips before dispatch. Only fired when a
    # chapter / part scope was actually pre-parsed, so a bare leading
    # CITATION_SPAN (an authority ``nojalla`` lead-in or chapter-provenance the
    # downstream arms scope themselves) is left untouched — the narrow shape that
    # reproduces the old skip without over-consuming a span another arm owns.
    if (ch_pre or part_pre) and _at(scan, "REINST_SPAN", "CITATION_SPAN"):
        while _at(scan, "REINST_SPAN", "CITATION_SPAN"):
            scan.advance()

    # Any reinstatement/citation/provenance/heading token inside the phrase means
    # the clause needs the old parser's residue handling — out of scope.
    #
    # The inherited ``chapter`` / ``part`` (NOT ``ch_pre`` / ``part_pre``) is also
    # threaded: the old parser's whole-target arms (Pattern D ``uusi N §`` and
    # Pattern E ``lukuun uusi N §``) emit with the INHERITED scope, ignoring a
    # ``N luvun`` pre-parse on the current arm — so a ``N luvun [reinst] uusi M §``
    # whole-section insert is chapter-LESS, matching the old parser.
    nodes = _dispatch(scan, effective_part, effective_chapter, chapter, part, verb)
    if nodes is None:
        scan.goto(start)
        return None
    if not nodes:
        scan.goto(start)
        return None
    return ParsedInsertion(span=Span(start, scan.pos), nodes=tuple(nodes))


def _phrase_has_oos_token(scan: _Scan, end: int, cats: frozenset[str] = _OOS_CATS) -> bool:
    """True if any token in [scan.pos, end) is an out-of-scope marker in ``cats``."""
    toks = scan.cur.tokens
    for i in range(scan.pos, min(end, len(toks))):
        if toks[i].cat in cats:
            return True
    return False


def _next_verb_or_end(scan: _Scan) -> int:
    """Index of the next VERB / END token at/after the cursor (or len)."""
    toks = scan.cur.tokens
    for i in range(scan.pos, len(toks)):
        if toks[i].cat in ("VERB", "END", "END_SENTINEL_SPAN"):
            return i
    return len(toks)


# Structural nouns that close an inserted-target arm (the inserted entity itself).
_ARM_CLOSE_NOUNS = frozenset({"PYKALA", "LUKU", "OSA", "MOMENTTI", "KOHTA", "LIITE"})


def _whole_target_arm_boundary(scan: _Scan, hard: int) -> int:
    """Boundary for the whole-target OOS guard: the end of THIS insertion arm.

    The phrase-level out-of-scope guard must inspect only the CURRENT insertion
    arm, not a downstream continuation batch joined by a separator. A reinstatement
    / citation / heading / appendix marker that forces this arm out of scope always
    sits in the arm's own span — before its ``uusi`` (a residue preamble) or as the
    inserted entity right after it — never past the separator that ends the arm.

    Faithful arm extent: walk to the first ``uusi``, then past its inserted-target
    payload (the ``<nums> (§|luku|osa|momentti|kohta|liite)`` it closes on, plus any
    chained ``sep uusi <nums>`` pre-noun groups), and return the position of the
    first list separator (``,`` / ``ja`` / ``sekä``) after that closing noun — the
    point where a fresh continuation batch begins. Falls back to ``hard`` (the next
    VERB / END) when no such arm-closing structure is found, so a malformed arm with
    no ``uusi`` keeps the old whole-phrase scan (never under-declines).
    """
    toks = scan.cur.tokens
    i = scan.pos
    # Find the first ``uusi`` opening this arm (before any VERB / END).
    while i < hard and toks[i].cat != "UUSI":
        i += 1
    if i >= hard:
        return hard
    i += 1  # past ``uusi``
    # Walk the inserted-target payload to its FIRST closing structural noun, then
    # past any further chained ``sep [uusi] <nums> (noun)`` groups in the same arm
    # (``uusi 5 ja 6 sekä uusi 7 §``). The boundary is the first separator that does
    # NOT lead back into another ``<nums> noun`` chain group — i.e. the next batch.
    seen_close = False
    while i < hard:
        cat = toks[i].cat
        if cat in _ARM_CLOSE_NOUNS:
            seen_close = True
            i += 1
            continue
        if cat in ("COMMA", "CONJ", "SEKA"):
            if not seen_close:
                # A separator before any closing noun is internal to the arm's
                # ``uusi <nums> ja <nums> …`` number list — keep walking.
                i += 1
                continue
            # A separator after a closing noun ends this arm.
            return i
        i += 1
    return hard

def _trailing_anaphoric_heading_residue_start(scan: _Scan, hard: int) -> int | None:
    """Start index of a trailing anaphoric heading residue running to ``hard``.

    Detects the EXACT ``[, | ja | sekä] <anaphor> EDELLA [uusi] [N luvun]
    (OTSIKKO | VALIOTSIKKO)`` tail that ends the clause (extends to ``hard`` — the
    next VERB / END). Returns the index of the leading list separator (so the
    structural OOS guard can stop scanning there), or ``None`` when no such
    terminal anaphoric residue is present.

    The ``uusi`` between ``EDELLA`` and the heading noun is OPTIONAL: both the
    ``sen edelle uusi väliotsikko`` and the bare ``sen edelle väliotsikko`` forms
    are the same anaphoric placement the old parser DROPS (it emits a single
    section insertion and no heading node in either case — verified per-statute,
    e.g. 1995/1387 ``lakiin uusi 5 a § ja sen edelle väliotsikko`` → one SECTION
    insert of 5a, the väliotsikko dropped; the consolidated arvo-osuustililaki
    827/1991 carries §5a preceded by a cross-heading, so the section is the
    operative insert and the heading attribution is the legacy drop we reproduce).

    Letting the whole-target arm parse the section insert and leaving this residue
    for the driver's ``_skip_anaphoric_heading_residue`` is byte-identical to the
    legacy fallback (verified per-statute). A non-anaphoric ``N §:n edelle …``
    placement (an explicit §:GEN target before EDELLA) — for which the old parser
    emits a REAL heading node — is NOT matched here (the token before EDELLA must
    be an anaphor pronoun, never a structural noun).
    """
    toks = scan.cur.tokens
    # Locate a single EDELLA before ``hard``.
    edella_idx = None
    for k in range(scan.pos, min(hard, len(toks))):
        if toks[k].cat == "EDELLA":
            if edella_idx is not None:
                return None  # more than one EDELLA: not the simple residue
            edella_idx = k
    if edella_idx is None:
        return None
    # The token directly before EDELLA must be an anaphor pronoun WORD.
    if edella_idx == 0:
        return None
    prev = toks[edella_idx - 1]
    if prev.cat != "WORD" or (prev.lemma or prev.text).lower() not in _ANAPHOR_HEADING_LEMMAS:
        return None
    # Walk the heading payload after EDELLA: [uusi] [N [letter] luvun] (OTSIKKO|VALIOTSIKKO).
    # ``uusi`` is OPTIONAL: the driver's ``_skip_anaphoric_heading_residue`` consumes
    # either ``EDELLA uusi (väli|ala)otsikko`` or the bare ``EDELLA (väli|ala)otsikko``
    # form, dropping the heading in both cases (the old parser does the same), so the
    # recovered section insert is always followed by a residue the driver drops.
    j = edella_idx + 1
    if j < hard and toks[j].cat == "UUSI":
        j += 1
    if j < hard and toks[j].cat == "NUM":
        j += 1
        if j < hard and toks[j].cat == "LETTER":
            j += 1
        if j < hard and toks[j].cat == "LUKU" and toks[j].case == "GEN":
            j += 1
    if j >= hard or toks[j].cat not in ("OTSIKKO", "VALIOTSIKKO"):
        return None
    j += 1  # past the heading noun
    # The residue must run to ``hard`` (the clause / verb-group boundary): nothing
    # operative may follow, or this is not the terminal drop-tail.
    if j != hard:
        return None
    # The residue starts at the separator immediately before the anaphor (``ja`` /
    # ``sekä`` / ``,``), so the OOS guard stops there.
    start = edella_idx - 1
    if start > scan.pos and toks[start - 1].cat in ("COMMA", "CONJ", "SEKA"):
        start -= 1
    return start


# Structural-authority token categories that may precede a citation-stamped
# ``nojalla`` authority lead-in (``N §:n M momentin nojalla uusi …``).
_AUTHORITY_CATS = frozenset(
    {"NUM", "LETTER", "DASH", "CONJ", "PYKALA", "MOMENTTI", "LUKU", "OSA"}
)


def _skip_authority_nojalla_lead_in(
    scan: _Scan, started_with_citation_span: bool = False
) -> bool:
    """Skip a ``<GEN authority> [CITE] uusi`` lead-in to the ``uusi``.

    A faithful narrowing of ``_target._skip_authority_nojalla_lead_in`` for the
    citation-stamped form: when the operative phrase opens with structural
    authority tokens ending in a genitive (``N §:n [M momentin]``) followed
    IMMEDIATELY by a CITATION_SPAN (the ``nojalla``/``sellaisena kuin se on``
    provenance) and then ``uusi``, the leading section is the AUTHORITY for the
    insertion, not an operative target. Advances the cursor to the ``uusi`` and
    returns True; otherwise leaves the cursor untouched and returns False.

    The CITATION_SPAN must sit DIRECTLY before ``uusi`` (the provenance closes
    the authority phrase): an ``N §:n M momenttiin uusi …`` (illative insertion
    target, no citation before ``uusi``) is a genuine sub-target insert, not an
    authority lead-in, and must NOT be skipped.

    The closer that reaches the ``uusi`` is a CITATION_SPAN or a COMMA that
    follows the authority list — faithful to the old
    ``_target._skip_authority_nojalla_lead_in``. The
    citation/comma fires only once the authority has been seen (an explicit
    ``nojalla`` WORD, or — when the group OPENS on a CITATION_SPAN, the old
    ``started_with_citation_span`` hint — any structural authority token). The old
    parser does NOT skip on a bare ``nojalla`` directly abutting ``uusi`` with no
    citation/comma between (``14 §:n 2 momentin nojalla uusi 4 a §``): there it
    reads the authority §:GEN as the operative target, so this recogniser must
    leave that shape untouched to stay byte-identical.
    """
    toks = scan.cur.tokens
    i = scan.pos
    n = len(toks)

    # If already positioned AT a UUSI, the leading CITATION_SPAN was a
    # reinstatement annotation of THIS insertion arm, not an authority lead-in
    # (``[CITE] uusi 16 a § ja [CITE][REINST] uusi 17 §``). Skipping ahead would
    # jump over the current arm to the next ``uusi`` and silently drop it — the old
    # parser's first guard. Bail.
    if i < n and toks[i].cat == "UUSI":
        return False

    saw_nojalla = False
    saw_structural_authority = False
    # The batch may OPEN on a CITATION_SPAN that the driver's sentinel skip already
    # consumed (the ``started_with_citation_span`` hint, threaded from the driver),
    # OR one still sitting at the cursor here — either counts.
    started_with_citation_span = started_with_citation_span or (
        i < n and toks[i].cat == "CITATION_SPAN"
    )

    def _scan_forward_to_uusi(j: int) -> bool:
        """Scan ``[j, …)`` for the next UUSI (stopping at VERB/END); skip there."""
        while j < n:
            look = toks[j].cat
            if look in ("VERB", "END", "END_SENTINEL_SPAN"):
                return False
            if look == "UUSI":
                scan.goto(j)
                return True
            j += 1
        return False

    while i < n:
        cat = toks[i].cat
        if cat == "VERB":
            return False
        if cat in ("NUM", "LETTER", "DASH", "CONJ", "PYKALA", "MOMENTTI"):
            saw_structural_authority = True
        if (
            (saw_nojalla or started_with_citation_span)
            and saw_structural_authority
            and cat == "CITATION_SPAN"
            and _scan_forward_to_uusi(i + 1)
        ):
            return True
        if cat == "WORD" and (toks[i].text or "").lower() == "nojalla":
            saw_nojalla = True
            i += 1
            continue
        if saw_nojalla and cat == "COMMA" and _scan_forward_to_uusi(i + 1):
            return True
        i += 1
    return False


def _dispatch(
    scan: _Scan,
    effective_part: str,
    effective_chapter: str,
    inherited_chapter: str = "",
    inherited_part: str = "",
    verb: SourceVerb | None = None,
) -> list[InsNode] | None:
    """Try each in-scope insertion arm in the old parser's priority order.

    ``effective_part`` / ``effective_chapter`` are the resolved container scope
    (``ch_pre or inherited``), already including any inherited verb-group scope.
    ``inherited_chapter`` / ``inherited_part`` are the inherited scope WITHOUT the
    current arm's ``N luvun`` / ``N osan`` pre-parse — the old parser's whole-target
    arms (Pattern D ``uusi N §``, Pattern E ``lukuun uusi N §``) emit with these,
    NOT ``effective_*``, so a ``N luvun [reinst] uusi M §`` whole-section insert is
    chapter-less just as the old parser leaves it.
    ``verb`` gates the no-``uusi`` DOC:ILL / LUKU:ILL fallback arms (LISATA only).
    """
    # ── Target-prefixed sub-target arms: numlist (§:ILL | §:GEN) … ──────────
    #
    # Tried FIRST, before the phrase-level out-of-scope guard. The old parser's
    # Pattern A (``N §:ILL [reinst] uusi sub_target``) and Pattern B2 (``N §:GEN
    # M MOMENTTI:ILL [reinst] uusi sub_target``) consume only up to the inserted
    # momentti/kohta and leave any TRAILING provenance / citation span for the
    # outer loop to swallow — so a clean kohta-into-momentti insert with a
    # trailing ``sellaisena kuin se on …`` provenance is still a single
    # ``SurfaceInsertion``, not a section reference. These arms also internally
    # reproduce the reinstatement preamble skip (``[, REINST] [N kohdan tilalle]
    # uusi``) the old parser performs between the §/momentti target and ``uusi``.
    # Each arm self-validates (it accepts only a real momentti/kohta sub-target),
    # so authority / whole-target / out-of-scope shapes still fall through to the
    # broad guard and the section-ref recogniser below.
    pre_nums_pos = scan.pos
    nums = _number_list(scan)
    if nums:
        t = scan.peek()
        if t is not None and t.cat == "PYKALA" and t.case == "ILL":
            sub = _try_section_ill_sub_target(
                scan,
                nums,
                effective_chapter,
                effective_part,
                verb=verb,
            )
            if sub is not None:
                return sub
            return None  # §:ILL committed to a sub-target arm; clean form only
        if t is not None and t.cat == "PYKALA" and t.case == "GEN":
            gen = _try_section_gen_sub_target(
                scan,
                nums,
                effective_chapter,
                effective_part,
                verb=verb,
            )
            if gen is not None:
                return gen
            return None
        if t is not None and t.cat == "LUKU" and t.case == "ILL":
            # LUKU:ILL chapter-scoped whole-target insert (old Pattern F). Tried
            # here, BEFORE the broad provenance guard, because the old parser
            # skips a reinstatement preamble between ``N lukuun`` and ``uusi``
            # (``N lukuun siitä lailla X kumotun K §:n tilalle uusi M §``). That
            # REINST / TILALLE span is a preamble this arm consumes itself, not an
            # out-of-scope feature — letting the guard see it would wrongly
            # decline. The arm self-validates (it returns None for any non-clean
            # ``uusi numlist (§|luku)`` shape), so out-of-scope LUKU:ILL forms
            # (heading placement / appendix folds) still decline below.
            luku = _try_luku_scoped(scan, nums, effective_part, verb)
            if luku is not None:
                return luku
            scan.goto(pre_nums_pos)
        else:
            scan.goto(pre_nums_pos)

    # ── DOC:ILL arms ───────────────────────────────────────────────────────
    #
    # Dispatched BEFORE the broad provenance guard (like the LUKU:ILL arm), because
    # the old Pattern C skips a reinstatement preamble between the ``lakiin`` /
    # ``asetukseen`` anchor and ``uusi`` (``lakiin siitä lailla X kumotun K §:n
    # tilalle uusi M §`` — the whole reinstatement clause collapses to a single
    # REINST_SPAN / CITATION_SPAN / PROVENANCE_SPAN run). That preamble is consumed
    # by this arm itself, not an out-of-scope feature, so letting the guard see it
    # would wrongly decline. The arm self-validates (it returns None for any
    # non-clean shape, including the heading / appendix / postfix folds), so
    # out-of-scope DOC:ILL forms still fall through to the guard + section-ref path.
    if _at_cat_case(scan, "DOC", "ILL"):
        doc = _try_doc_ill(scan, effective_part, verb)
        if doc is not None:
            return doc
        # A DOC:ILL anchor that the arm could not reproduce as a clean insertion
        # may still carry a downstream heading / appendix fold the old parser folds
        # into the batch — fall through to the broad guard so it declines loudly
        # rather than silently. The arm rewound the cursor on its None return.

    # ── DOC:ILL appendix insert: ``DOC:ILL uusi liite [numlist]`` ──────────
    #
    # Tried before the structural out-of-scope guard (which lists LIITE) so a
    # clean appendix insert is recognized rather than declined. The arm only
    # fires on the exact ``DOC:ILL [,] uusi liite [numlist]`` shape — anything
    # carrying a reinstatement / citation / provenance / heading-anchor before
    # the ``uusi liite`` falls through and the LIITE guard below still declines
    # it (faithful: those forms need the old parser's residue handling).
    if _at_cat_case(scan, "DOC", "ILL"):
        liite = _try_doc_ill_liite(scan)
        if liite is not None:
            return liite

    # ── Citation-stripped bare ``uusi <numlist> …`` whole-target (old Pattern D) ──
    #
    # Dispatched BEFORE the broad provenance guard (like the DOC:ILL / LUKU:ILL
    # arms) for the same faithfulness reason: the old Pattern D consumes only up to
    # the inserted target and leaves any TRAILING reinstatement / citation /
    # provenance span for the outer separator loop (``uusi 21 a § [REINST]``). The
    # arm self-validates — it returns None for any non-clean whole-target shape
    # (heading / appendix / prefix-chapter folds), so those still fall through to
    # the broad guard + section-ref path and decline loudly. Threads the INHERITED
    # ``chapter`` / ``part`` (matching the old ``_insertion`` args), NOT the current
    # arm's ``N luvun`` pre-parse.
    if _at(scan, "UUSI"):
        bare = recognize_bare_uusi_whole_target(scan, inherited_chapter, inherited_part)
        if bare is not None:
            return bare

    # ── Inverted explicit chapter: ``lukuun N uuden/uudet <sections>`` ─────
    #
    # This is explicit destination syntax, not the anaphoric ``lukuun uusi``
    # back-reference below: the chapter number follows ``lukuun``.
    inverted_lukuun = recognize_inverted_lukuun_chapter_insert_batch(
        scan, effective_part, verb
    )
    if inverted_lukuun is not None:
        return inverted_lukuun

    # ── Bare ``LUKU:ILL [reinst] uusi numlist (§ | luku)`` (old Pattern E) ──
    #
    # A NUMBER-less ``lukuun`` (the ``said chapter``) whose number is the inherited
    # running chapter — an in-batch continuation arm (``…, lukuun uusi 31 a … §``)
    # the old parser owns via Pattern E. Dispatch before
    # the broad structural-tail guard: a later zero-node heading residue belongs to
    # a later arm and must not block this clean chapter-scoped insertion.
    if _at_cat_case(scan, "LUKU", "ILL") and inherited_chapter:
        luku_nodes = recognize_bare_anaphoric_chapter_insert(scan, verb)
        if luku_nodes is not None:
            return [
                InsNode(
                    kind=n.kind,
                    label=n.label,
                    chapter=inherited_chapter,
                    part=n.part or inherited_part,
                )
                for n in luku_nodes
            ]

    # ``luvun 7 §:ään uusi 2 momentti`` — a section sub-target insertion under
    # the inherited chapter in the same insertion chain.
    if _at_cat_case(scan, "LUKU", "GEN") and inherited_chapter:
        saved_luvun = scan.pos
        scan.advance()
        luvun_nums = _number_list(scan)
        if luvun_nums and _at_cat_case(scan, "PYKALA", "ILL"):
            luvun_nodes = _try_section_ill_sub_target(
                scan,
                luvun_nums,
                inherited_chapter,
                inherited_part,
                verb=verb,
            )
            if luvun_nodes is not None:
                return luvun_nodes
        scan.goto(saved_luvun)

    appendix_item = _try_appendix_ill_item_insert(scan)
    if appendix_item is not None:
        return appendix_item

    # Out-of-scope guard for the remaining (whole-target) arms. Two scans:
    #
    #   * Provenance markers (reinstatement / citation / tilalle spans) attach to
    #     the arm they close, so a downstream continuation batch's provenance is
    #     not this arm's concern — scan for them only inside the CURRENT arm.
    #   * Heading / appendix / backref markers signal an in-batch fold the old
    #     parser performs across the whole remaining phrase (folding a trailing
    #     ``§:n edelle … väliotsikko`` / ``liite`` arm into the same batch span);
    #     this driver cannot reproduce that grouping — scan to the next VERB / END.
    hard = _next_verb_or_end(scan)
    arm_boundary = _whole_target_arm_boundary(scan, hard)
    if _phrase_has_oos_token(scan, arm_boundary, _OOS_PROVENANCE_CATS):
        return None
    # A terminal anaphoric heading residue (``[uusi N §] ja sen edelle uusi
    # väliotsikko``) is the ONE structural fold the old parser drops to nothing:
    # it emits the section insert and mints no heading node. The grammar driver's
    # ``_skip_anaphoric_heading_residue`` reproduces that drop after this batch, so
    # the whole-target arm may own the section insert. Stop the structural OOS scan
    # at the residue start so this shape is recovered; any OTHER heading / appendix
    # / backref fold (which the old parser keeps) still trips the guard.
    structural_scan_end = hard
    residue_start = _trailing_anaphoric_heading_residue_start(scan, hard)
    if residue_start is not None:
        structural_scan_end = residue_start
    if _phrase_has_oos_token(scan, structural_scan_end, _OOS_STRUCTURAL_CATS):
        return None

    # ── OSA:ILL-scoped insert: ``[N] OSA:ILL uusi numlist (§ | luku)`` ──────
    osa_nodes = _try_osa_scoped(scan, effective_part)
    if osa_nodes is not None:
        return osa_nodes

    # (The LUKU:ILL-scoped insert arm is dispatched above, before the broad
    # provenance guard, so its reinstatement preamble is consumed faithfully.)

    # ── Bare ``uusi numlist (§ | luku | osa)`` (citation-stripped) ──────────
    #
    # The old Pattern D emits with the INHERITED chapter / part (the ``_insertion``
    # args), NOT a ``N luvun`` pre-parse on this arm — so a ``N luvun [reinst] uusi
    # M §`` whole-section insert is chapter-less. Thread ``inherited_*`` here.
    if _at(scan, "UUSI"):
        scan.advance()
        _skip_optional_comma_nain_kuuluva(scan)
        whole = _recognize_whole_target_list(scan, inherited_chapter, inherited_part)
        if whole is not None:
            return whole
        return None

    return None


# ---------------------------------------------------------------------------
# Per-arm recognizers (each faithful to one clean branch of _insertion).
# ---------------------------------------------------------------------------


def _try_osa_scoped(scan: _Scan, effective_part: str) -> list[InsNode] | None:
    """``[N] OSA:ILL [,] uusi numlist (§ | luku)`` — part-scoped insertion.

    Covers the clean ``V osaan uusi 2 ja 3 luku`` form (explicit part numeral)
    and the inherited-part continuation ``osaan uusi 4-13 luku``.
    """
    saved = scan.pos

    explicit_part = ""
    pn = _number_list(scan)
    if pn and len(pn) == 1 and _at_cat_case(scan, "OSA", "ILL"):
        explicit_part = pn[0][0] + pn[0][1]
        scan.advance()
    else:
        scan.goto(saved)
        if _at_cat_case(scan, "OSA", "ILL") and effective_part:
            scan.advance()
        else:
            scan.goto(saved)
            return None

    _optional_comma(scan)
    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    _skip_optional_comma_nain_kuuluva(scan)
    ins_nums = _number_list(scan)
    t = scan.peek()
    if ins_nums and t is not None and t.cat in ("PYKALA", "LUKU") and t.case != "GEN":
        kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
        scan.advance()
        part_label = explicit_part or effective_part
        return [InsNode(kind=kind, label=n + sf, chapter="", part=part_label) for n, sf in ins_nums]
    scan.goto(saved)
    return None


def _try_appendix_ill_item_insert(scan: _Scan) -> list[InsNode] | None:
    """Compatibility arm for unqualified ``LIITE:ILL num uusi KOHTA numlist``.

    This projects an appendix-level target; conversion refuses the unsupported
    address while accounting for the other arms of the clause.
    """
    saved = scan.pos
    if not _at_cat_case(scan, "LIITE", "ILL"):
        return None
    scan.advance()
    appendix_nums = _number_list(scan)
    if not appendix_nums or len(appendix_nums) != 1:
        scan.goto(saved)
        return None
    appendix_label = appendix_nums[0][0] + appendix_nums[0][1]
    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    if not _at(scan, "KOHTA"):
        scan.goto(saved)
        return None
    scan.advance()
    item_nums = _number_list(scan)
    if not item_nums:
        scan.goto(saved)
        return None
    return [InsNode(kind=TargetKind.APPENDIX, label=appendix_label, chapter="", part="")]


APPENDIX_ITEM_INSERTION_REFUSAL_RULE = "fi.johtolause.appendix_item_insertion_refusal.v1"


@dataclass(frozen=True, slots=True)
class AppendixItemInsertion:
    """Unsupported source arm; the qualifier index addresses the raw token tape."""

    appendix_label: str
    item_labels: tuple[str, ...]
    appendix_token_index: int
    qualifier_index: int


class AppendixItemInsertionDecline(GrammarDecline):
    def __init__(self, arms: tuple[AppendixItemInsertion, ...]) -> None:
        self.arms = arms
        targets = "; ".join(
            f"appendix {arm.appendix_label}, item(s) {', '.join(arm.item_labels)}" for arm in arms
        )
        super().__init__(
            f"Unsupported appendix-item insertion: {targets}",
            token_index=arms[0].appendix_token_index,
        )


def _read_appendix_item_arm(scan: _Scan, appendix_index: int) -> AppendixItemInsertion | None:
    """Read the raw local arm, preserving labels masked by citation annotations."""
    scan.advance()  # LIITE:ILL, under LISATA in the structural view
    letter = lettered_appendix_label(scan.peek())
    if letter is not None:
        appendix_label = letter
        scan.advance()
    else:
        number = _number_with_suffix(scan)
        if number is None:
            return None
        appendix_label = "".join(number)

    cue = scan.peek(1)
    if not _at(scan, "COMMA") or cue is None or cue.cat != "PROV" or cue.lemma != "sellaisena":
        return None
    scan.advance()
    qualifier_index = scan.pos
    scan.advance()
    for lemma in ("kuin", "se", "on"):
        token = scan.peek()
        if token is None or token.cat != "WORD" or token.lemma != lemma:
            return None
        scan.advance()
    # One local anaphoric citation, with no second named target or verb.
    while _at(scan, "WORD", "LANGQUAL"):
        scan.advance()
    if not _at(scan, "CITE"):
        return None
    scan.advance()
    if not _at(scan, "COMMA"):
        return None
    scan.advance()

    if not _consume_uusi(scan):
        return None
    items = _number_list(scan)
    if not items or not _at_cat_case(scan, "KOHTA", "NOM"):
        return None
    scan.advance()
    if scan.peek() is not None and not _at(scan, "COMMA", "CONJ", "VERB", "END", "END_SENTINEL_SPAN"):
        return None
    return AppendixItemInsertion(
        appendix_label=appendix_label,
        item_labels=tuple(" ".join(filter(None, item)) for item in items),
        appendix_token_index=appendix_index,
        qualifier_index=qualifier_index,
    )


def refuse_appendix_item_insertions(
    tokens: list[Token],
    raw_tokens: list[Token],
    parser_to_raw: tuple[tuple[int, int], ...] | None,
) -> None:
    """Refuse ``liitteeseen N, <citation>, uusi <items> kohta`` under LISATA.

    Use the structural tape for verb and arm boundaries. Read the label and
    qualifier from the raw tape because the citation annotation hides them.
    """
    verb = None
    arms: list[AppendixItemInsertion] = []
    for index, token in enumerate(tokens):
        if token.cat == "VERB":
            verb = token.verb_code
        elif token.cat in {"END", "END_SENTINEL_SPAN"}:
            verb = None
        elif (
            verb is SourceVerb.LISATA
            and token.cat == "LIITE" and token.case == "ILL"
            and index > 0 and tokens[index - 1].cat in {"VERB", "COMMA", "CONJ"}
        ):
            raw_index = index if parser_to_raw is None else parser_to_raw[index][0]
            scan = _Scan(Cursor(raw_tokens, raw_index))
            arm = _read_appendix_item_arm(scan, index)
            if arm is not None:
                arms.append(arm)
    if arms:
        raise AppendixItemInsertionDecline(tuple(arms))


def _consume_sub_target_continuation(
    scan: _Scan, sec_nums: list[str], chapter: str, part: str, all_nodes: list[InsNode]
) -> None:
    """Absorb anaphoric ``sep [uusi] <bare sub-target>`` chains (Pattern A loop).

    Faithful to ``_insertion``'s while-loop (lines 2442-2483): the same
    section(s) gain further momentti/kohta sub-targets joined by ``sekä/ja``,
    where the repeated ``uusi`` is optional. A continuation without ``uusi`` is
    only taken when it is a genuine bare sub-target (NUM/LETTER lead) and every
    parsed node is a sub-target insertion of the same section(s) — otherwise the
    cursor is rewound so a fresh ``N §`` / ``N §:ään`` target is left for the
    driver's separator loop.
    """
    while True:
        saved_c = scan.pos
        if scan.peek() is None or not _at(scan, "COMMA", "CONJ"):
            scan.goto(saved_c)
            break
        # Consume the separator (comma / conjunction cluster).
        scan.advance()
        while _at(scan, "COMMA", "CONJ"):
            scan.advance()
        had_uusi = _consume_uusi(scan)
        if not had_uusi:
            nxt = scan.peek()
            if nxt is None or nxt.cat not in ("NUM", "LETTER"):
                scan.goto(saved_c)
                break
            if len(sec_nums) == 1:
                saved_alakohta = scan.pos
                item_nums = _number_list(scan) or []
                if len(item_nums) == 1:
                    item_label = item_nums[0][0] + item_nums[0][1]
                    scan.goto(saved_alakohta)
                    alakohta = _recognize_alakohta_insert_into_item(
                        scan,
                        sec_nums[0],
                        chapter,
                        part,
                        1,
                        item_label,
                    )
                    if alakohta:
                        all_nodes.extend(alakohta)
                        continue
                scan.goto(saved_alakohta)
        batch: list[InsNode] = []
        for sec in sec_nums:
            saved_sub = scan.pos
            more = _recognize_sub_target(scan, sec, chapter, part, 0)
            if more:
                batch.extend(more)
            if sec != sec_nums[-1]:
                scan.goto(saved_sub)
        if not batch:
            scan.goto(saved_c)
            break
        if not had_uusi and not all(
            n.sub_target is not None
            and (n.sub_target.momentti or n.sub_target.item or n.sub_target.facet)
            for n in batch
        ):
            scan.goto(saved_c)
            break
        all_nodes.extend(batch)


def _try_section_ill_sub_target(
    scan: _Scan,
    nums: list[NumSuffix],
    chapter: str,
    part: str,
    *,
    verb: SourceVerb | None = None,
) -> list[InsNode] | None:
    """``numlist §:ILL [,] [uusi] sub_target`` — heading/momentti/kohta insertion.

    The §:ILL has already been peeked (not consumed). Consumes it, the old
    parser's reinstatement preamble (``[, REINST] [N kohdan tilalle] uusi``),
    then requires ``uusi`` except for explicit ``lisätään N §:ään otsikko``
    heading inserts. Absorbs the anaphoric ``ja/sekä <bare sub-target>`` chain
    that the old parser keeps in the same batch.
    """
    saved = scan.pos
    scan.advance()  # consume §:ILL
    repeated_nums = _collect_repeated_section_ill_targets(scan)
    _skip_ill_reinst_preamble(scan)
    # An archaic ``näin kuuluva`` lead-in can sit between the §:ään target (and
    # its skipped provenance) and ``uusi`` (old _insertion line 2421).
    _skip_optional_comma_nain_kuuluva(scan)
    had_uusi = _consume_uusi(scan)
    if not had_uusi and verb != SourceVerb.LISATA:
        scan.goto(saved)
        return None
    sec_nums = [n + sf for n, sf in (*nums, *repeated_nums)]
    all_nodes: list[InsNode] = []
    for sec in sec_nums:
        saved_sub = scan.pos
        sub = _recognize_sub_target(scan, sec, chapter, part, 0)
        if sub:
            all_nodes.extend(sub)
        if sec != sec_nums[-1]:
            scan.goto(saved_sub)
    if not all_nodes:
        scan.goto(saved)
        return None
    _consume_sub_target_continuation(scan, sec_nums, chapter, part, all_nodes)
    return all_nodes


def _collect_repeated_section_ill_targets(scan: _Scan) -> tuple[NumSuffix, ...]:
    """Collect ``ja N §:ään`` peers before a shared ``uusi`` sub-target."""
    results: list[NumSuffix] = []
    while True:
        saved = scan.pos
        if _sep(scan) is None:
            scan.goto(saved)
            break
        nums = _number_list(scan)
        if not nums:
            scan.goto(saved)
            break
        t = scan.peek()
        if t is None or t.cat != "PYKALA" or t.case != "ILL":
            scan.goto(saved)
            break
        scan.advance()
        results.extend(nums)
    return tuple(results)


def _try_section_gen_sub_target(
    scan: _Scan,
    nums: list[NumSuffix],
    chapter: str,
    part: str,
    *,
    verb: SourceVerb | None = None,
) -> list[InsNode] | None:
    """``numlist §:GEN [M MOMENTTI:ILL/GEN] [uusi] sub_target``.

    ``lisätään`` clauses historically omit ``uusi`` when enumerating new
    items (``N §:n M momenttiin 7 a ja 9 a kohta``).  The source verb is the
    typed authority for that omission; other verbs still require the explicit
    insertion marker.  Keeping the exception here, beside the canonical
    ``§:GEN`` recognizer, prevents the frontend from re-scanning raw prose to
    mint the same item operations as a fallback.
    """
    saved = scan.pos
    scan.advance()  # consume §:GEN
    saved_subtarget = scan.pos
    m_nums = _number_list(scan)
    sec_nums = [n + sf for n, sf in nums]
    if m_nums and len(sec_nums) == 1 and _at_cat_cases(scan, "KOHTA", "ILL", "GEN"):
        item_label = m_nums[0][0] + m_nums[0][1]
        scan.goto(saved_subtarget)
        alakohta = _recognize_alakohta_insert_into_item(
            scan,
            sec_nums[0],
            chapter,
            part,
            1,
            item_label,
        )
        if alakohta:
            _consume_same_section_alakohta_insert_continuations(
                scan,
                sec_nums[0],
                chapter,
                part,
                1,
                alakohta,
            )
            return alakohta
        scan.goto(saved_subtarget)

    if m_nums and _at_cat_cases(scan, "MOMENTTI", "ILL", "GEN"):
        scan.advance()
        m_num = int(m_nums[0][0]) if m_nums[0][0].isdigit() else 0
        if m_num and len(sec_nums) == 1:
            saved_alakohta = scan.pos
            item_nums = _number_list(scan) or []
            if len(item_nums) == 1:
                item_label = item_nums[0][0] + item_nums[0][1]
                scan.goto(saved_alakohta)
                alakohta = _recognize_alakohta_insert_into_item(
                    scan,
                    sec_nums[0],
                    chapter,
                    part,
                    m_num,
                    item_label,
                )
                if alakohta:
                    _consume_same_section_alakohta_insert_continuations(
                        scan,
                        sec_nums[0],
                        chapter,
                        part,
                        m_num,
                        alakohta,
                    )
                    return alakohta
            scan.goto(saved_alakohta)
        _skip_gen_reinst_preamble(scan)
        had_uusi = _consume_uusi(scan)
        if not had_uusi and verb != SourceVerb.LISATA:
            scan.goto(saved)
            return None
        all_nodes: list[InsNode] = []
        for sec in sec_nums:
            saved_sub = scan.pos
            sub = _recognize_sub_target(scan, sec, chapter, part, m_num)
            if sub:
                all_nodes.extend(sub)
            if sec != sec_nums[-1]:
                scan.goto(saved_sub)
        # Unlike the §:ILL Pattern A arm, the old §:GEN Patterns B2/B3
        # have NO anaphoric continuation loop: a
        # following ``ja uusi N §`` / ``sekä uusi M momentti`` arm starts a fresh
        # ``_target`` batch (its own witness span), so it is NOT folded here —
        # the driver's separator loop owns it.
        if all_nodes:
            return all_nodes
        scan.goto(saved)
        return None

    # Pattern B3: ``numlist §:GEN uusi sub_target`` (no intervening momentti).
    if not m_nums and _consume_uusi(scan):
        sec_nums = [n + sf for n, sf in nums]
        all_nodes = []
        for sec in sec_nums:
            saved_sub = scan.pos
            sub = _recognize_sub_target(scan, sec, chapter, part, 0)
            if sub:
                all_nodes.extend(sub)
            if sec != sec_nums[-1]:
                scan.goto(saved_sub)
        if all_nodes:
            return all_nodes
    scan.goto(saved)
    return None


def _try_luku_scoped(
    scan: _Scan,
    nums: list[NumSuffix],
    effective_part: str,
    verb: SourceVerb | None = None,
) -> list[InsNode] | None:
    """``N LUKU:ILL [reinst preamble] uusi numlist (§ | luku)`` — chapter-scoped insert.

    Faithful to the old Pattern F (lines 2550-2610). Between ``N lukuun`` and
    ``uusi`` the old parser skips a reinstatement preamble:

      * an optional comma;
      * a single TILALLE / REINST_SPAN span (``siitä lailla X kumotun K §:n
        tilalle`` collapses to one token). A CITATION_SPAN here is a chapter
        provenance attribution the old parser scopes differently (chapter=''), so
        the arm declines rather than mis-scoping the inserted section;
      * a residual ``<nums> §:GEN tilalle`` partial-reinstatement clause (taken
        only when closed by a tilalle/reinst token, else rewound).

    A heading-placement fold (``<nums> §:GEN edelle uusi otsikko``) the old parser
    would consume and emit in-batch is NOT reproducible here, so its presence
    (an EDELLA / OTSIKKO before the inserted ``uusi``) declines the arm.
    """
    saved = scan.pos
    scan.advance()  # consume LUKU:ILL
    chap_num = nums[0][0] + nums[0][1]
    _optional_comma(scan)

    # A CITATION_SPAN between ``lukuun`` and ``uusi`` is a provenance attribution
    # of the chapter (``N lukuun, sellaisena kuin se on laissa X, uusi M §``). The
    # old parser's chapter-scope pre-parse swallows the ``N lukuun , [CITE]`` run
    # and ``_insertion`` then declines (returning the section via the bare-target
    # path with chapter=''). Reproduce that by declining the chapter-scoped arm
    # here, so the citation case is NOT mis-scoped to the chapter.
    if _at(scan, "CITATION_SPAN"):
        scan.goto(saved)
        return None

    # A PROVENANCE_SPAN between ``lukuun`` and ``uusi`` is the pure chapter
    # provenance ``sellaisena kuin se on (siihen) myöhemmin tehtyine muutoksineen``
    # — a self-contained appositive attributing the chapter's prior amendment
    # history, with NO reinstated-slot / tilalle clause inside it. It does not
    # change WHERE the new section lands: ``lisätään rikoslain 30 lukuun,
    # sellaisena kuin se on siihen myöhemmin tehtyine muutoksineen, uusi 3 a §``
    # inserts §3a INTO chapter 30 exactly as the citation-free ``N lukuun uusi M §``
    # does. The OLD parser DROPS this insertion entirely (it emits zero ops for the
    # whole ``N lukuun [PROV] uusi N §`` clause — a silent legacy drop verified
    # per-statute), so recovering it with chapter=N is a STRICT improvement, not a
    # legacy-byte-identity case. A REINST_SPAN / TILALLE reinstatement preamble is a
    # distinct cat handled below; only the pure-provenance PROVENANCE_SPAN is
    # skipped here. (An optional comma may close the span on either side.)
    if _at(scan, "PROVENANCE_SPAN"):
        scan.advance()
        _optional_comma(scan)

    # Single tilalle / reinstatement span (the collapsed reinstatement preamble:
    # ``siitä lailla X kumotun K §:n tilalle``). CITATION_SPAN is excluded above.
    if _at(scan, "TILALLE", "REINST_SPAN"):
        scan.advance()

    # Residual ``<nums> §:GEN tilalle`` partial-reinstatement clause.
    saved_rf = scan.pos
    rf_nums = _number_list(scan)
    if rf_nums and _at_cat_case(scan, "PYKALA", "GEN"):
        scan.advance()
        if _at(scan, "TILALLE", "REINST_SPAN"):
            scan.advance()
        else:
            scan.goto(saved_rf)
    elif rf_nums:
        scan.goto(saved_rf)

    # A heading-placement fold here is out of scope (cannot reproduce in-batch).
    if _at(scan, "EDELLA", "OTSIKKO"):
        scan.goto(saved)
        return None

    if not _consume_uusi(scan):
        # No-``uusi`` fallback (old Pattern F, the retired surface parser): under a
        # ``lisätään`` verb the ``uusi`` may be implicit, so ``N lukuun numlist
        # (§ | luku)`` is still a chapter-scoped insert. Faithful to the old
        # ``elif`` arm: the cursor is NOT restored (it continues from after the
        # comma / reinstatement skips), and the closing structural noun must be
        # non-genitive.
        if verb == SourceVerb.LISATA:
            ins_nums = _number_list(scan)
            t = scan.peek()
            if (
                ins_nums
                and t is not None
                and t.cat in ("PYKALA", "LUKU")
                and t.case != "GEN"
            ):
                kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
                scan.advance()
                out = [
                    InsNode(kind=kind, label=n + sf, chapter=chap_num, part=effective_part)
                    for n, sf in ins_nums
                ]
                _fold_same_whole_target_continuation(
                    scan,
                    kind,
                    chap_num,
                    effective_part,
                    out,
                )
                return out
        scan.goto(saved)
        return None
    _skip_optional_comma_nain_kuuluva(scan)
    ins_nums = _number_list(scan)
    t = scan.peek()
    if ins_nums and t is not None and t.cat in ("PYKALA", "LUKU"):
        kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
        scan.advance()
        out = [
            InsNode(kind=kind, label=n + sf, chapter=chap_num, part=effective_part)
            for n, sf in ins_nums
        ]
        _fold_same_whole_target_continuation(
            scan,
            kind,
            chap_num,
            effective_part,
            out,
        )
        return out
    scan.goto(saved)
    return None


def _fold_same_whole_target_continuation(
    scan: _Scan,
    kind: TargetKind,
    chapter: str,
    part: str,
    out: list[InsNode],
) -> None:
    """Fold ``uusi 12 a § ja 13 b §`` style same-noun whole-target tails."""
    noun = "PYKALA" if kind == TargetKind.SECTION else "LUKU"
    while True:
        saved = scan.pos
        if _sep(scan) is None:
            scan.goto(saved)
            return
        _consume_uusi(scan)
        more_nums = _number_list(scan)
        if not more_nums or not _at_cat_case(scan, noun, "NOM"):
            scan.goto(saved)
            return
        scan.advance()
        out.extend(
            InsNode(kind=kind, label=n + sf, chapter=chapter, part=part)
            for n, sf in more_nums
        )


def _skip_chapter_scoped_heading_residue(scan: _Scan) -> bool:
    """Consume a chapter-scoped heading residue before a kept insert arm.

    A historical ``lisätään`` list may place a heading before a section inside a
    chapter and then continue with another insertion, e.g. ``10 lukuun 6 §:n
    edelle uusi väliotsikko, 12 lukuun ... uusi 11 §``.  The incumbent parser
    consumes the heading arm without emitting a heading node; the following
    insertion is the operative continuation.  The insertion recognizer must
    therefore skip this *only* when a typed insertion anchor follows.  A terminal
    heading (or a heading followed by an unrelated target) remains out of scope
    and is never silently discarded.

    The successor check is deliberately category-based and bounded: it accepts a
    numbered ``LUKU:ILL`` anchor, a bare ``LUKU:ILL`` continuation, or a ``DOC:ILL``
    anchor whose reinstatement/provenance spans lead to ``UUSI``.  It does not
    infer scope or mint a node; the next driver iteration owns the successor.
    """
    saved = scan.pos
    nums = _number_list(scan)
    if nums is None or len(nums) != 1 or not _at_cat_case(scan, "LUKU", "ILL"):
        scan.goto(saved)
        return False
    scan.advance()  # chapter destination (``N lukuun``)

    target_nums = _number_list(scan)
    if target_nums is None or len(target_nums) != 1:
        scan.goto(saved)
        return False
    if not _at_cat_case(scan, "PYKALA", "GEN"):
        scan.goto(saved)
        return False
    scan.advance()
    if not _at(scan, "EDELLA"):
        scan.goto(saved)
        return False
    scan.advance()
    _consume_uusi(scan)
    if not _at(scan, "OTSIKKO", "VALIOTSIKKO"):
        scan.goto(saved)
        return False
    scan.advance()

    # The old parser only drops this heading when the target list continues.  Do
    # not turn a terminal/otherwise unrelated heading into a silent success.
    successor = scan.pos
    while successor < len(scan.cur.tokens) and scan.cur.tokens[successor].cat in (
        "COMMA",
        "CONJ",
        "SEKA",
        "DASH",
    ):
        successor += 1
    toks = scan.cur.tokens
    if successor >= len(toks):
        scan.goto(saved)
        return False

    cat = toks[successor].cat
    if cat == "DOC" and toks[successor].case == "ILL":
        successor += 1
    elif cat == "LUKU" and toks[successor].case == "ILL":
        successor += 1
    elif cat == "NUM":
        probe = successor
        while probe < len(toks) and toks[probe].cat in (
            "NUM",
            "LETTER",
            "DASH",
            "CONJ",
            "COMMA",
        ):
            probe += 1
        if probe >= len(toks) or toks[probe].cat != "LUKU" or toks[probe].case != "ILL":
            scan.goto(saved)
            return False
        successor = probe + 1
    else:
        scan.goto(saved)
        return False

    # The successor's ``uusi`` may follow the same bounded reinstatement spans
    # that the insertion recognizers already own.  A bare ``TILALLE`` is kept out
    # of this probe because it is not a typed insertion preamble in the DOC arm.
    while successor < len(toks) and toks[successor].cat in (
        "COMMA",
        "REINST_SPAN",
        "CITATION_SPAN",
        "PROVENANCE_SPAN",
    ):
        successor += 1
    if successor >= len(toks) or toks[successor].cat != "UUSI":
        scan.goto(saved)
        return False
    return True


# Heading-facet and appendix markers for arms this DOC fold does not own.
_DOC_CONT_OOS_CATS = frozenset({"EDELLA", "OTSIKKO", "VALIOTSIKKO", "LIITE"})


def _fold_doc_section_continuation(
    scan: _Scan,
    out_nodes: list[InsNode],
    *,
    fold_plain_sections: bool = True,
) -> bool:
    """Fold post-``§`` ``[sekä/ja] [DOC:ILL] [uusi] <nums> § (NOM)`` arms.

    Faithful to the in-scope subset of the old Pattern C continuation loop
   : a plain whole-section continuation joined by
    a separator extends the SAME batch. Each folded arm appends SECTION
    ``InsNode``s to ``out_nodes`` so they share the driver's batch witness span.

    Returns ``True`` when the continuation was fully folded / cleanly ended (the
    cursor is left after the last folded arm, with any unparsed separator rewound
    so the driver's loop owns the next arm).  A non-terminal target-first
    heading-placement arm is also handed to the driver when a later DOC-level
    insertion is present, allowing a typed mixed insertion/heading sequence to
    remain one accountable batch. The outer driver also owns postfix-chapter,
    heading-placement and section sub-target continuations. Other unsupported
    in-batch folds return ``False`` so the caller declines.
    """
    while True:
        cont_saved = scan.pos
        # A plain appendix target is a separate container continuation, not an
        # unsupported insertion arm: ``lakiin uusi 9 a § sekä liite``. Let the
        # outer target-list driver re-enter at the separator so the existing
        # appendix recognizer emits its typed ``fi.appendix_ref`` node. This is
        # deliberately limited to the plain target form; ``uusi liite`` remains
        # an insertion-family shape and must still be handled (or declined) by
        # the insertion recognizer itself.
        scan.goto(cont_saved)
        if _sep(scan) is not None:
            if recognize_appendix_ref(scan) is not None:
                scan.goto(cont_saved)
                return True
        scan.goto(cont_saved)
        if _sep(scan) is None:
            scan.goto(cont_saved)
            return True
        # A clean chapter insertion may precede a terminal ``uusi liite`` arm:
        # ``lakiin uusi 29 a §, uusi 10 a luku ja uusi liite 4``.  The legacy
        # parser keeps the section and chapter nodes and drops the appendix
        # arm.  Let the driver own the chapter arm separately, but bound this
        # DOC-level fold before the known benign appendix residue so it does not
        # reject the whole preceding batch merely because LIITE is downstream.
        chapter_probe = scan.pos
        doc_token = scan.peek()
        if doc_token is not None and doc_token.cat == "DOC" and doc_token.case == "ILL":
            scan.advance()
        if _consume_uusi(scan):
            chapter_nums = _number_list(scan)
            if chapter_nums and _at_cat_case(scan, "LUKU", "NOM"):
                scan.advance()
                if _terminal_uusi_liite_residue_start(
                    scan, _next_verb_or_end(scan)
                ) is not None:
                    scan.goto(cont_saved)
                    return True
        scan.goto(chapter_probe)
        # A chapter-scoped heading arm can be folded away by the legacy target
        # list when a later insertion remains operative.  Keep that exact
        # residue behavior here, before the DOC/whole-section continuation
        # dispatch; terminal headings still fail closed in the helper.
        if _skip_chapter_scoped_heading_residue(scan):
            # Leave the following separator for the driver's continuation loop.
            # The next arm may be chapter- or document-scoped, so forcing it
            # through this DOC-only fold would either mis-scope it or decline the
            # otherwise recoverable insertion batch.
            return True
        # A terminal appendix reinstatement tail (``… asetuksesta kumotun C
        # liitteen tilalle uusi C liite``) is source residue the incumbent parser
        # drops after keeping the preceding section insertion.  Hand the
        # separator back to the outer driver so its typed drop accounting owns
        # the residue; do not let the LIITE marker make the whole DOC batch
        # decline.
        scan.goto(chapter_probe)
        if _terminal_appendix_reinstatement_residue(scan, chapter_probe):
            scan.goto(cont_saved)
            return True
        # Optional ``…, lakiin uusi …`` re-anchor and repeated ``uusi``.
        if _at_cat_case(scan, "DOC", "ILL"):
            scan.advance()
        _consume_uusi(scan)

        arm_start = scan.pos
        more_nums = _number_list(scan)
        nxt = scan.peek()
        if more_nums and nxt is not None and nxt.cat == "PYKALA" and nxt.case == "NOM":
            if not fold_plain_sections:
                # A preceding CHAPTER insert leaves a following bare section
                # arm to the outer driver, which emits the incumbent fresh
                # SurfaceTargetRef batch. The helper still owns any heading
                # residue encountered before this point.
                scan.goto(cont_saved)
                return True
            scan.advance()  # consume § (NOM)
            # A chapter after § governs this arm. Leave it at the separator for
            # the postfix insertion recognizer, with its own scope and witness.
            if recognize_postfix_chapter(scan) is not None:
                scan.goto(cont_saved)
                return True
            if _at_cat_case(scan, "LUKU", "ILL"):
                scan.goto(cont_saved)
                return False
            out_nodes.extend(
                InsNode(kind=TargetKind.SECTION, label=n + sf, chapter="")
                for n, sf in more_nums
            )
            continue

        if more_nums and nxt is not None and nxt.cat == "PYKALA" and nxt.case in {"ILL", "GEN"}:
            # A fresh section sub-target arm (``9 §:ään otsikko`` /
            # ``9 §:n 2 momentti``) belongs to the outer target-list loop, not to
            # the DOC-level whole-section insertion fold.  The target-first
            # heading-placement form ``9 §:n edelle ...`` is likewise owned by
            # the outer target-list loop.  Rewind to the separator in both cases
            # so the driver can emit the typed heading/sub-target continuation
            # while retaining the leading insertion batch's witness span.
            after = scan.peek(1)
            if nxt.case == "GEN" and after is not None and after.cat == "EDELLA":
                if not _has_later_doc_insert_arm(scan, cont_saved):
                    scan.goto(cont_saved)
                    return False
            scan.goto(cont_saved)
            return True

        # Not a plain NOM-section arm. If this arm carries a heading-facet /
        # postfix / appendix marker (which the old parser folds into THIS batch),
        # we cannot reproduce it — decline. Otherwise (a §:ILL / §:GEN sub-target
        # arm, or any other shape the old parser leaves for the outer target-list
        # loop) rewind to the separator and let the driver own the next arm.
        boundary = _doc_cont_arm_boundary(scan, arm_start)
        heading_anchor_end = _chapter_heading_anchor_arm_end(scan, arm_start)
        if heading_anchor_end is not None and heading_anchor_end <= boundary:
            scan.goto(heading_anchor_end)
            continue
        if _arm_has_oos_marker(scan, arm_start, boundary):
            # An anaphoric heading-placement arm (``[sen] edellä uusi [N luvun]
            # (väli|ala)otsikko``) is NOT folded into the insertion batch by the
            # old parser — it mints no node. If it is terminal, end the fold
            # cleanly. If it is followed by another plain section/chapter insert
            # arm, step over the zero-node heading residue so that the following
            # operative insert remains reachable.
            heading_end = _foldable_anaphoric_heading_arm_end(scan, arm_start)
            if heading_end is not None:
                # Hand the zero-node residue back to the outer target-list
                # driver.  It owns the typed residue skip and the following
                # arm, while this insertion arm keeps its legacy-local witness
                # ending at the section target.  Consuming the heading here
                # would extend every preceding DOC insertion's witness across
                # presentation-only text and would also hide a later re-anchor.
                scan.goto(cont_saved)
                return True
            scan.goto(cont_saved)
            return False
        scan.goto(cont_saved)
        return True


def _doc_cont_arm_boundary(scan: _Scan, start: int) -> int:
    """Index of the next separator / verb / end at/after ``start`` (one arm)."""
    toks = scan.cur.tokens
    for i in range(start, len(toks)):
        if toks[i].cat in ("VERB", "END", "END_SENTINEL_SPAN", "COMMA", "CONJ", "SEKA"):
            return i
    return len(toks)


def _has_later_doc_insert_arm(scan: _Scan, start: int) -> bool:
    """Whether a later DOC anchor keeps a mixed heading continuation operative.

    The insertion recognizer may hand a target-first heading arm to the outer
    target-list driver only when the same source verb still contains a later
    ``DOC:ILL`` arm.  A terminal explicit heading remains declined (the driver
    cannot reproduce the legacy whole-batch witness without over-claiming it),
    while a heading followed by another statute-level insertion is a typed mixed
    sequence the driver can own.  Stop at the next verb/end so a following verb
    group cannot qualify the current insertion.
    """
    toks = scan.cur.tokens
    for i in range(start + 1, len(toks)):
        cat = toks[i].cat
        if cat in ("VERB", "END", "END_SENTINEL_SPAN"):
            return False
        if cat == "DOC" and toks[i].case == "ILL":
            return True
    return False


def _chapter_heading_anchor_arm_end(scan: _Scan, start: int) -> int | None:
    """End of ``luvun otsikko N §:n edelle`` chapter-placement metadata.

    This arm is not a replay operation on its own. The amendment-body chapter
    insertion and apply-time chapter-membership migration consume it as placement
    evidence; the insertion grammar must only step over it so a following
    operative insert arm remains reachable.
    """
    toks = scan.cur.tokens
    n = len(toks)
    i = start
    if not (i < n and toks[i].cat == "LUKU" and toks[i].case == "GEN"):
        return None
    i += 1
    if not (i < n and toks[i].cat == "OTSIKKO"):
        return None
    i += 1
    nums = _number_list_at(toks, i)
    if nums is None:
        return None
    i = nums
    if not (i < n and toks[i].cat == "PYKALA" and toks[i].case == "GEN"):
        return None
    i += 1
    if not (i < n and toks[i].cat == "EDELLA"):
        return None
    return i + 1


def _number_list_at(toks: Sequence[Token], start: int) -> int | None:
    i = start
    if not (i < len(toks) and toks[i].cat == "NUM"):
        return None
    i += 1
    if i < len(toks) and toks[i].cat == "LETTER":
        i += 1
    return i


def _arm_has_oos_marker(scan: _Scan, start: int, end: int) -> bool:
    """True if a heading / postfix / appendix marker lives in [start, end)."""
    toks = scan.cur.tokens
    for i in range(start, min(end, len(toks))):
        if toks[i].cat in _DOC_CONT_OOS_CATS:
            return True
        # A ``§ lukuun`` postfix-chapter arm: a PYKALA immediately followed by a
        # LUKU:ILL destination.
        if (
            toks[i].cat == "PYKALA"
            and i + 1 < len(toks)
            and toks[i + 1].cat == "LUKU"
            and toks[i + 1].case == "ILL"
        ):
            return True
    return False


def _foldable_anaphoric_heading_arm_end(scan: _Scan, start: int) -> int | None:
    """End of a zero-node anaphoric heading residue, if safe to skip.

    Pure token-peek (no cursor mutation). Identifies the anaphoric heading
    placement (``ja sen edelle uusi väliotsikko`` / ``uusi 2 a luvun otsikko``)
    the old parser consumes but mints no node for — distinct from the
    non-anaphoric ``N §:n edelle …`` form (a §:GEN target before EDELLA), which
    it DOES emit a node for.

    The residue is safe to skip when it is terminal, when the next separator
    opens another plain insertion arm, or when the next separator opens a typed
    ``JOLLOIN_MOVE`` consequence-renumber sentinel.  The latter is still owned
    by the parser driver: this helper returns the separator position so the
    outer loop can consume the sentinel and emit the existing
    ``fi.jolloin_renumber`` group.  Unrelated prose remains declined.
    """
    toks = scan.cur.tokens
    n = len(toks)
    i = start
    # Optional anaphor pronoun (``sen`` / ``niiden`` / …) directly before EDELLA.
    if i < n and toks[i].cat == "WORD" and i + 1 < n and toks[i + 1].cat == "EDELLA":
        i += 1
    if not (i < n and toks[i].cat == "EDELLA"):
        return None
    i += 1
    if not (i < n and toks[i].cat == "UUSI"):
        return None
    i += 1
    # Optional ``N [letter] luvun`` chapter-genitive qualifier.
    if i < n and toks[i].cat == "NUM":
        j = i + 1
        if j < n and toks[j].cat == "LETTER":
            j += 1
        if j < n and toks[j].cat == "LUKU" and toks[j].case == "GEN":
            i = j + 1
    elif i < n and toks[i].cat == "LUKU" and toks[i].case == "GEN":
        i += 1
    if not (i < n and toks[i].cat in ("OTSIKKO", "VALIOTSIKKO")):
        return None
    j = i + 1
    if j >= n or toks[j].cat == "END_SENTINEL_SPAN":
        return j
    if toks[j].cat not in {"COMMA", "CONJ", "SEKA"}:
        return None
    k = j + 1
    if k < n and toks[k].cat == "JOLLOIN_MOVE":
        return j
    if k < n and toks[k].cat == "DOC" and toks[k].case == "ILL":
        k += 1
        # The following insertion arm may carry the same typed source
        # preambles that ``recognize_insertion`` already owns (for example
        # ``lakiin siitä ... kumotun 97–99 §:n tilalle uusi 133 r–133 y §``).
        # These spans are evidence/residue, not a second semantic heading;
        # stepping over them lets the driver reach the next structural noun
        # without reinterpreting their raw text.
        while k < n and toks[k].cat in {
            "REINST_SPAN",
            "CITATION_SPAN",
            "PROVENANCE_SPAN",
            "COMMA",
        }:
            k += 1
    if k < n and toks[k].cat == "UUSI":
        k += 1
    # The following insertion arm may be a range/list (``127 a–127 c §``),
    # not just one number.  Walk only the typed number-list vocabulary until its
    # closing structural noun; prose or another heading cannot qualify.
    nums_end = k
    while nums_end < n and toks[nums_end].cat in {"NUM", "LETTER", "DASH", "CONJ"}:
        nums_end += 1
    if nums_end < n and toks[nums_end].cat in {"PYKALA", "LUKU"} and toks[nums_end].case != "GEN":
        return j
    # An explicit target-first heading can follow the zero-node anaphoric
    # residue before the next DOC insertion (``sen edelle …, 127 §:n edelle
    # uusi väliotsikko, lakiin uusi …``).  It is owned by the outer heading
    # recognizer, so hand the separator back only when a later DOC arm proves
    # this is a mixed operative chain rather than terminal prose.
    if (
        nums_end < n
        and toks[nums_end].cat == "PYKALA"
        and toks[nums_end].case == "GEN"
        and nums_end + 1 < n
        and toks[nums_end + 1].cat == "EDELLA"
        and _has_later_doc_insert_arm(scan, j)
    ):
        return j
    return None


def _try_doc_ill_liite(scan: _Scan) -> list[InsNode] | None:
    """``DOC:ILL [,] uusi liite [numlist]`` — appendix (liite) insertion.

    Faithful to the old appendix arm: after the
    DOC:ILL anchor and ``uusi``, a ``liite`` closes a whole-appendix insert.
    A trailing number list gives one APPENDIX node per appendix number; with no
    number the appendix is unlabelled (``label=""``). All appendix inserts return
    to statute level, so ``chapter`` / ``part`` are empty.

    Only the clean shape fires: a comma is the sole element tolerated between the
    DOC:ILL anchor and ``uusi`` (mirroring the old optional comma). Any
    reinstatement / citation / provenance / named-heading-anchor between the
    anchor and ``uusi liite`` leaves the cursor rewound (returns None) so the
    broad LIITE out-of-scope guard still declines the clause — those forms need
    the old parser's residue handling this recogniser does not reproduce.
    """
    saved = scan.pos
    scan.advance()  # consume DOC:ILL
    _optional_comma(scan)
    if not _consume_uusi(scan):
        scan.goto(saved)
        return None
    _skip_optional_comma_nain_kuuluva(scan)
    appendix = scan.peek()
    if appendix is None or appendix.cat != "LIITE":
        scan.goto(saved)
        return None
    scan.advance()
    label = lettered_appendix_label(scan.peek())
    if label is not None:
        tail = scan.peek(1)
        if appendix.case != "NOM" or (
            tail is not None and tail.cat not in {"END", "END_SENTINEL_SPAN"}
        ):
            scan.goto(saved)
            return None
        scan.advance()
        return [
            InsNode(
                kind=TargetKind.APPENDIX,
                label=label,
                witness_rule_id="fi.insertion_lettered_appendix",
            )
        ]
    post_nums = _number_list(scan)
    if post_nums:
        return [
            InsNode(kind=TargetKind.APPENDIX, label=n + sf, chapter="", part="")
            for n, sf in post_nums
        ]
    return [InsNode(kind=TargetKind.APPENDIX, label="", chapter="", part="")]


def _try_doc_ill_no_uusi(
    scan: _Scan, saved: int, verb: SourceVerb | None
) -> list[InsNode] | None:
    """No-``uusi`` DOC:ILL insert fallback (old Pattern C, the retired surface parser).

    ``lisätään … lakiin N §`` leaves the ``uusi`` implicit. Faithful to the old
    fallback: only under ``LISATA``; restore to the DOC:ILL anchor and re-consume
    it fresh (NO comma / reinstatement skip), then accept a clean
    ``numlist (§ | luku)`` whose closing structural noun is non-genitive. The
    inserted entity is statute-level (chapter=''). Any other shape returns None
    (the caller restores and declines).
    """
    if verb != SourceVerb.LISATA:
        return None
    scan.goto(saved)
    scan.advance()  # re-consume DOC:ILL
    nums2 = _number_list(scan)
    if not nums2:
        return None
    t = scan.peek()
    if t is None or t.cat not in ("PYKALA", "LUKU") or t.case == "GEN":
        return None
    kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
    scan.advance()
    return [InsNode(kind=kind, label=n + sf, chapter="") for n, sf in nums2]


def _skip_doc_citation_residue(scan: _Scan) -> None:
    """Skip a parenthetical target citation that annotation left after DOC:ILL.

    Some historical source clauses spell the affected statute citation with
    spacing inside the slash, e.g. ``asetukseen (1546 /2011)``. The sentence-level
    annotation can leave that citation as ``NUM`` + ``WORD('/2011')`` after the
    document noun instead of folding it into the statute-name span. This is still
    target-statute identity evidence, not an inserted section label. Consume only
    this exact citation residue shape; ordinary ``DOC:ILL N lukuun`` prefix
    chapters and ``DOC:ILL N §`` no-``uusi`` inserts are left untouched.
    """
    saved = scan.pos
    nums = _number_list(scan) or []
    if len(nums) != 1 or nums[0][1]:
        scan.goto(saved)
        return
    tail = scan.peek()
    tail_text = (tail.text or "") if tail is not None else ""
    if tail is not None and tail.cat == "WORD" and tail_text.startswith("/"):
        year = tail_text[1:]
        if year.isdigit() and len(year) in (2, 4):
            scan.advance()
            return
    scan.goto(saved)


def _bare_doc_section_insert_is_closed(scan: _Scan) -> bool:
    """True when a bare ``uusi N [letter]`` arm is closed immediately.

    This owns the old-parser historical family documented in the retired surface parser:
    ``päätökseen ... uusi 8 b seuraavasti:``. Without a closing structural noun
    (``§``), accept only the singular whole-section form and only when the next
    token is an end marker. We do not infer multi-target lists or sub-targets.
    """
    next_token = scan.peek()
    return next_token is None or next_token.cat in ("END", "END_SENTINEL_SPAN")


def _try_doc_ill(
    scan: _Scan, part: str, verb: SourceVerb | None = None
) -> list[InsNode] | None:
    """``DOC:ILL [N LUKU:ILL] uusi numlist (§ | luku | osa)`` — doc-level insert.

    Covers the dominant ``lakiin uusi N §`` form, the whole-part/whole-chapter
    variants, the prefix-chapter ``DOC:ILL N lukuun uusi M §``, and the narrow
    historical bare-section form ``DOC:ILL (parent) uusi N [letter] seuraavasti``.
    Declines the GEN §/luku sub-target variant, the appendix/heading/postfix/
    continuation tails, and any chained ``sekä/ja uusi …`` enumeration (out of
    scope).

    When ``verb`` is ``LISATA`` and no clean ``uusi``-anchored shape matches, a
    final no-``uusi`` fallback (old parser line 2828) accepts ``DOC:ILL numlist
    (§ | luku)`` with the ``uusi`` left implicit by ``lisätään`` — e.g. the
    ``ja lakiin 19 a §`` second batch of ``lisätään 16 §:ään uusi … ja lakiin
    19 a §``. The inserted entity returns to statute level (chapter='').
    """
    saved = scan.pos
    scan.advance()  # consume DOC:ILL
    _optional_comma(scan)

    # Reinstatement preamble between the ``lakiin`` / ``asetukseen`` anchor and
    # ``uusi`` (old Pattern C:
    # ``s.skip_cats(_REINST_OR_CITE | {PROVENANCE_SPAN})``). The whole
    # ``siitä lailla X kumotun K §:n tilalle`` reinstatement clause collapses to a
    # single REINST_SPAN / CITATION_SPAN / PROVENANCE_SPAN run; the inserted
    # section's scope is the statute (chapter='') — the consumed reinstatement
    # slot does NOT propagate onto the inserted node. A bare ``TILALLE`` token is
    # NOT skipped here (the old parser's skip-set excludes it), so a residual
    # ``tilalle`` left after the span run leaves ``uusi`` unreachable and the arm
    # declines, exactly as the old parser does.
    _skip_doc_reinst_preamble(scan)
    _skip_doc_citation_residue(scan)

    # Prefix-chapter: ``DOC:ILL N lukuun [,] uusi M §``.
    saved_pc = scan.pos
    pc_nums = _number_list(scan)
    if pc_nums and len(pc_nums) == 1 and _at_cat_case(scan, "LUKU", "ILL"):
        pc_chapter = pc_nums[0][0] + pc_nums[0][1]
        scan.advance()
        _optional_comma(scan)
        if _consume_uusi(scan):
            _skip_optional_comma_nain_kuuluva(scan)
            pc2 = _number_list(scan)
            t = scan.peek()
            if pc2 and t is not None and t.cat == "PYKALA" and t.case != "GEN":
                scan.advance()
                return [
                    InsNode(kind=TargetKind.SECTION, label=n + sf, chapter=pc_chapter)
                    for n, sf in pc2
                ]
        scan.goto(saved_pc)
    else:
        scan.goto(saved_pc)

    if not _consume_uusi(scan):
        # No-``uusi`` fallback (old Pattern C, the retired surface parser): under a
        # ``lisätään`` verb the ``uusi`` may be left implicit, so a bare
        # ``DOC:ILL numlist (§ | luku)`` is still an insertion. Reproduced ONLY
        # for LISATA, re-scanning from the DOC:ILL anchor with NO comma /
        # reinstatement skip (the old fallback restores to the arm entry and
        # re-consumes the document fresh), so a ``DOC:ILL , …`` or any provenance
        # form is left to decline. The inserted entity returns to statute level.
        fb = _try_doc_ill_no_uusi(scan, saved, verb)
        if fb is not None:
            return fb
        scan.goto(saved)
        return None
    _skip_optional_comma_nain_kuuluva(scan)

    nums2 = _number_list(scan)
    if not nums2:
        scan.goto(saved)
        return None

    # Pre-``§`` chained ``[sekä/ja] uusi <nums>`` groups: the old Pattern C
    # (lines 2680-2689) collects every ``uusi <range>`` arm joined by a separator
    # before the closing structural noun into one batch (``lakiin uusi 5 ja 6
    # sekä uusi 7 ja 8 §``). Reproduce the collection so the closing ``§`` applies
    # to the whole list.
    all_nums = list(nums2)
    while True:
        saved_chain = scan.pos
        if _sep(scan) is not None and _consume_uusi(scan):
            _skip_optional_comma_nain_kuuluva(scan)
            more = _number_list(scan)
            if more:
                all_nums.extend(more)
                continue
        scan.goto(saved_chain)
        break

    # A small historical variant omits the repeated ``uusi`` before the final
    # number in a coordinated DOC-level list (``lakiin uusi 126 e sekä 126 f
    # §``).  The separator is a conjunction, so this cannot consume a fresh
    # continuation arm (which is comma- or DOC-anchored); require the final
    # structural noun to close the whole list before accepting it.  Keeping this
    # in the typed insertion recognizer preserves the shared batch witness and
    # avoids treating the second number as an unrelated target.
    saved_coord = scan.pos
    if _at(scan, "CONJ"):
        _sep(scan)
        more = _number_list(scan)
        if more:
            candidate_nums = [*all_nums, *more]
            closing = scan.peek()
            if closing is not None and closing.cat in ("PYKALA", "LUKU", "OSA") and closing.case != "GEN":
                all_nums = candidate_nums
            else:
                scan.goto(saved_coord)
        else:
            scan.goto(saved_coord)

    t = scan.peek()
    if _bare_doc_section_insert_is_closed(scan):
        if len(all_nums) == 1:
            n, sf = all_nums[0]
            return [
                InsNode(
                    kind=TargetKind.SECTION,
                    label=n + sf,
                    chapter="",
                    witness_rule_id="fi.insertion_law_level_bare_section",
                )
            ]
        scan.goto(saved)
        return None
    if t is None:
        scan.goto(saved)
        return None
    if t.cat == "OSA":
        scan.advance()
        return [InsNode(kind=TargetKind.PART, label=n + sf, chapter="") for n, sf in all_nums]
    if t.cat in ("PYKALA", "LUKU") and t.case != "GEN":
        # Malformed section/luku is the incumbent chapter-repair serialization.
        if t.cat == "PYKALA":
            t1 = scan.peek(1)
            if t1 is not None and t1.cat == "LUKU" and t1.case == "NOM":
                scan.advance()
                scan.advance()
                return [
                    InsNode(
                        kind=TargetKind.CHAPTER,
                        label=n + sf,
                        chapter="",
                        witness_rule_id="fi.insertion_malformed_section_luku_chapter",
                    )
                    for n, sf in all_nums
                ]
        kind = TargetKind.SECTION if t.cat == "PYKALA" else TargetKind.CHAPTER
        scan.advance()
        out_nodes = [InsNode(kind=kind, label=n + sf, chapter="") for n, sf in all_nums]
        # DOC-level whole-section continuation after a statute-level SECTION.
        # chapter insert, fold further ``[sekä/ja] [DOC:ILL] [uusi] <nums> §
        # (NOM)`` arms into the same insertion batch. Reproduce the plain
        # NOM-section arms directly; typed heading/sub-target continuations are
        # rewound to the driver's separator loop so their own recognizers emit
        # the correct node family and witness.
        # A CHAPTER insert deliberately leaves a following bare section arm to
        # the outer driver, matching the incumbent fresh section-reference batch.
        if kind in {TargetKind.SECTION, TargetKind.CHAPTER}:
            if not _fold_doc_section_continuation(
                scan,
                out_nodes,
                fold_plain_sections=kind == TargetKind.SECTION,
            ):
                scan.goto(saved)
                return None
        return out_nodes

    # ``DOC:ILL uusi numlist §:GEN M momentti/kohta`` (old Pattern C, lines
    # 2766-2795): the genitive §:n is a sub-target insert into the single section.
    if t.cat == "PYKALA" and t.case == "GEN":
        saved_gen = scan.pos
        scan.advance()  # consume §:GEN
        sec_num = nums2[0][0] + nums2[0][1]
        sub_nums = _number_list(scan)
        st = scan.peek()
        if sub_nums and st is not None and st.cat in ("MOMENTTI", "KOHTA"):
            is_kohta = st.cat == "KOHTA"
            scan.advance()
            out: list[InsNode] = []
            for n, sf in sub_nums:
                for rn in _expand_range_single(n):
                    if is_kohta:
                        st_sub = InsSubTarget(momentti=1, item=rn + sf)
                    else:
                        st_sub = InsSubTarget(
                            momentti=int(rn) if rn.isdigit() else 0,
                            momentti_suffix=sf,
                        )
                    out.append(
                        InsNode(kind=TargetKind.SECTION, label=sec_num, chapter="", sub_target=st_sub)
                    )
            return out
        # Plain stylistic ``DOC:ILL uuden N §:n`` variant (no momentti/kohta). The
        # old parser (line 2957) consumes the §:GEN and emits a plain
        # whole-section insert, one node per pre-§ number. Reproduce it: rewind to
        # the §:GEN, consume it, and emit whole-section nodes for ``all_nums``.
        scan.goto(saved_gen)
        scan.advance()  # consume §:GEN
        return [InsNode(kind=TargetKind.SECTION, label=n + sf, chapter="") for n, sf in all_nums]

    # Other GEN luku stylistic variants → out of scope for this slice.
    scan.goto(saved)
    return None


# ---------------------------------------------------------------------------
# Emitter — ParsedInsertion -> frozen SurfaceInsertion nodes.
#
# The witness is NOT attached here: the old parser stamps one shared batch
# witness (``_stamp_default_witness``) spanning the whole ``_target`` call, with
# a rule_id inferred from each node's shape. The driver owns that stamping so it
# can supply the batch span; this emitter produces witness-free nodes.
# ---------------------------------------------------------------------------


def emit_insertion_nodes(parsed: ParsedInsertion) -> list[SurfaceNode]:
    """Turn a recognized ``ParsedInsertion`` into witness-free SurfaceInsertions."""
    out: list[SurfaceNode] = []
    for node in parsed.nodes:
        sub_target = None
        if node.sub_target is not None:
            st = node.sub_target
            special = ""
            if st.facet == FacetKind.HEADING:
                special = "otsikko"
            elif st.facet == FacetKind.INTRO:
                special = "johd"
            sub_target = SurfaceSubRef(
                momentti=st.momentti,
                item=st.item,
                subitem=st.subitem,
                facet=st.facet,
                special=special,
                momentti_suffix=st.momentti_suffix,
            )
        out.append(
            SurfaceInsertion(
                kind=node.kind,
                label=node.label,
                chapter=node.chapter,
                part=node.part,
                sub_target=sub_target,
                witness=(
                    SurfaceWitness(rule_id=node.witness_rule_id, source_span=(0, 0))
                    if node.witness_rule_id
                    else None
                ),
            )
        )
    return out


def insertion_rule_id(node: SurfaceInsertion) -> str:
    """Infer the witness rule_id for an insertion node (mirrors stamping)."""
    if node.sub_target and node.sub_target.facet == FacetKind.HEADING:
        return "fi.insertion_heading"
    if node.sub_target and node.sub_target.momentti:
        return "fi.insertion_sub_target"
    if node.kind == TargetKind.SECTION:
        return "fi.insertion_section"
    if node.kind == TargetKind.CHAPTER:
        return "fi.insertion_chapter"
    return "fi.insertion_other"
