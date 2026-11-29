"""Finland HE proposed-effect reading and op-lowering primitives (semantic owner).

Shared by disposition adapters and the fi-he-ir-compare tooling shim.
"""
import re
from dataclasses import dataclass
from collections.abc import Callable, Iterable

from lxml import etree

from lawvm.finland.he_branch_parser import (
    BranchProposedOp,
    _element_text,
)
from lawvm.finland.provenance_tail import HISTORY_MARKER_RE
from lawvm.finland.op_equivalence import dehyphenate
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.ingest.source_semantic_split import (
    SemanticSplitFinding,
)
from lawvm.ingest.text_layer_repair import (
    repair_glyph_substitution,
)
from lawvm.core.xml_parse import parse_corpus_xml

class HEIrCompareError(Exception):
    """Base for all typed failures of the HE proposed-effect IR comparison."""


class HEReadGarbledError(HEIrCompareError):
    """The PDF text layer read back PERVASIVELY GARBLED (a corrupt-font / broken-CMap
    layer that renders to control codes or PUA glyphs).

    Raised at the read boundary (:func:`he_pdf_reading_text`) so a corruption-dominated
    read is NEVER returned raw and NEVER silently collapses to a benign no-clause bucket.
    :func:`compare_he_from_farchive` catches it and types the HE ``garble_suspect`` — a
    first-class VISION re-read escalation candidate (un-accounted, escalation-pending),
    not a clean read. Carries the deterministic garble reason for the typed detail, AND
    the raw garbled text layer as the ``candidate`` an injected vision witness is later
    confronted against (the CORROBORATE edge — see :func:`_maybe_corroborate`).
    """

    def __init__(self, reason: str, *, garbled_text: str = "") -> None:
        super().__init__(reason)
        #: The pervasively-garbled read (the deterministic candidate a vision witness
        #: corroborates); empty when the raw layer was not retained.
        self.garbled_text = garbled_text


class HESemanticSplitError(HEIrCompareError):
    """The PDF is a scan+hidden-OCR SANDWICH: its visible content is a page raster and its
    "text layer" is a bank of render-invisible OCR text objects.

    Raised at the read boundary (:func:`he_pdf_reading_text`) when the deterministic
    semantic-split screen (:func:`~lawvm.ingest.source_semantic_split.detect_semantic_split`)
    types the doc a sandwich — BEFORE the dense (but untrustworthy) text layer is returned as
    if it were the document's own glyphs. The extracted text layer is itself an OCR pass
    (HE 91/1998: OCR ``Karvaus`` for the raster ``Korvaus``), so it must NOT be silently
    trusted. :func:`compare_he_from_farchive` catches it and types the HE
    ``source_semantic_split`` — a first-class VISION re-read escalation candidate, alongside
    ``garble_suspect``. Carries the typed :class:`~lawvm.ingest.source_semantic_split.\
SemanticSplitFinding` (with the OCR text layer's language prior — an ``lm_prior``, NEVER
    ``no_prior``) and the raw OCR text layer as the candidate a vision witness is later
    confronted against (the CORROBORATE edge — see :func:`_maybe_corroborate`).
    """

    def __init__(self, finding: "SemanticSplitFinding", *, text_layer: str = "") -> None:
        super().__init__(finding.evidence)
        #: The typed semantic-split finding (kind, page, evidence, the OCR prior tag).
        self.finding = finding
        #: The extracted (untrusted OCR) text layer — the deterministic candidate a vision
        #: witness corroborates; empty when the raw layer was not retained.
        self.text_layer = text_layer


class HEReaderUnavailableError(HEIrCompareError):
    """The PDF text backend (``pypdfium2``) is not installed — the PDF witness cannot be
    read AT ALL on this machine.

    This is an ENVIRONMENT/configuration failure, categorically NOT a per-HE "no
    divergence" result: a missing backend yields NO witness, and absence of a witness must
    never be reported as absence of divergence. It is therefore surfaced DISTINCTLY (and
    propagated past the per-HE ``error`` typing in :func:`compare_he_from_farchive`) so a
    corpus sweep on a backend-less machine fails LOUDLY instead of typing every HE a benign
    read failure — which an aggregate would silently read as a clean/empty ("0 residual")
    pass, masking real divergences. Install the backend with ``uv sync --extra pdf``.
    """


# --------------------------------------------------------------------------- #
# Enacting-clause span extraction from PDF reading text (named recognizer).    #
# --------------------------------------------------------------------------- #
#
# A modern Finnish HE bill's enacting clause is the amendment directive
#   "<Eduskunnan|Valtioneuvoston|...> päätöksen mukaisesti muutetaan <lain (NUM/YEAR)>
#    <provisions> ... [ja lisätään ...] seuraavasti:"
# terminated by "... seuraavasti:".  Geom reading order over the lakiehdotus /
# rinnakkaistekstit page layout can REORDER the clause's lines (the centered
# "... päätöksen mukaisesti" formula lands mid-clause; a provenance segment
# "sellaisina kuin ne ovat, ..." can migrate onto the bill-title line), so we do NOT
# require a specific token order.  We anchor each span on its "... seuraavasti:"
# terminator, take a bounded window back, GATE it on the enactment formula being
# present (this rejects perustelut prose that merely contains an operative verb), and
# START the span at the earliest operative-verb-or-formula token in the window so a
# reordered "muutetaan ..." head is still captured.  Both witnesses then flow through
# the identical ``_parse_one_clause``.

_TERMINATOR_RE = compile_classifier_regex(
    r"seuraavasti\s*:",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.terminator",
    enable_prefilter=True,
)

#: STRONG amendment-directive head verbs used to locate a clause span's START anchor.
#: Deliberately EXCLUDES bare "säädetään" / "siirretään" / "poistetaan": those are
#: ubiquitous in body prose ("tarkemmin säädetään valtioneuvoston asetuksella",
#: "säädetään rajavartiolain 34 g §:ssä"), so anchoring on them drags the span head far
#: back into prose and pulls a neighbouring statute citation into the clause → spurious
#: cross-statute ops.  The amendment heads below are rare in prose, and the START anchor
#: is additionally BOUNDED to within ``_VERB_HEAD_REACH`` chars of the enactment formula,
#: so only a genuine (possibly geom-reordered) "muutetaan ..." directive head is captured.
_HE_HEAD_VERB_RE = compile_classifier_regex(
    r"\b("
    r"muut(?:etaan|tanut|ettu)|"
    r"lis[äa]t[äa]{1,2}n|"
    r"lis[äa](?:nnyt|tty)|"
    r"kumo(?:taan|nnut|ttu)|"
    r"korv(?:ataan|annut|attu)"
    r")\b",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.head_verb",
    enable_prefilter=True,
)

#: A bare Finnish statute citation "(NUM/YEAR)" — the target-statute anchor an amendment
#: directive head must be followed by (the parser resolves the op targets against it).
#: The year is FOUR digits in the modern convention ("(758/1989)") but TWO in the pre-2000
#: typographic convention the 1990s HEs used ("(178/76)", "(452/72)"); a bare 2-digit-year
#: cite defeated this anchor on the whole old-format stratum (14 pdf_no_clause HEs, all
#: 1992–1999), so the enacting clause was never detected. Admitting the 2-digit form recovers
#: it. This is ONLY the span-detection ANCHOR (an existence check): the span text still flows
#: through the SHARED :func:`_parse_one_clause`, whose statute resolver keeps the 4-digit form
#: — so a 2-digit-cite HE resolves an EMPTY statute id on BOTH witnesses identically (the XML
#: johtolause carries the same 2-digit cite) and the ops match on their provision paths. A
#: 3-digit year is not a real statute year, so it is excluded (``\d{2}|\d{4}``).
_CITE_RE = compile_classifier_regex(
    r"\(\d{1,5}/(?:\d{2}|\d{4})\)",
    classifier_id="fi.he_proposed_effect_reading.cite",
    enable_prefilter=True,
)

#: Max distance from an amendment-verb head to the statute citation it governs. Must
#: span a full Finnish law TITLE, which for EU-implementation acts is long ("lisätään
#: hallinnollisesta yhteistyöstä verotuksen alalla … annettuun lakiin (185/2013)" ≈ 238
#: chars) — at 160 the second bill of a multi-bill HE was dropped (op_missing). The head
#: verb matches only enacting-PRESENT forms (not the conditional perustelut discuss in),
#: and a "§" + "seuraavasti" are still required in-window, so a wide title budget does not
#: admit perustelut prose.
_HEAD_TO_CITE = 400

#: The Finnish amendment-HISTORY marker that opens a provenance sub-clause: "sellaisena kuin
#: se on …" / "sellaisina kuin ne ovat …" / "sellaisina kuin niistä ovat …" = "as it stands,
#: [as] amended by acts …".  Everything AFTER this marker, up to the directive's terminator
#: (the next amendment-verb head or "seuraavasti:"), is a list of the PRIOR AMENDING acts of
#: the sections being touched — NOT the governing (amended) act.  Those ids are frequently
#: parenthesised ("… ja (668/2013), 80 § …"), so a naive "(NUM/YEAR)" head-cite anchor picks
#: the MOST RECENT amending act as a phantom op TARGET (HE 139/2013: 26 phantom ops on 668/2013,
#: the whole ulkomaalaislaki 301/2004 provision list mis-attributed to a history id).  A cite
#: that lies past this marker within a directive is excluded from head-cite / bill-scope
#: resolution (:func:`_governing_cite_after`).  Purely PDF-structural; never reads the XML.
#: The marker itself is the shared FI primitive (canonical home:
#: :data:`lawvm.finland.provenance_tail.HISTORY_MARKER_RE`); aliased here for the
#: existing call sites.
_HISTORY_MARKER_RE = HISTORY_MARKER_RE

#: A provision marker ("§") — a genuine amendment directive lists the provisions it
#: touches (7 §, 9 §:n 2 momentti, ...) between its statute citation and "seuraavasti:".
#: Requiring one INSIDE the candidate span is the structural discriminator that separates
#: an enacting clause from a stray perustelut sentence ("muutetaan lakia X merkittävästi
#: ... seuraavasti:") — and, unlike the enactment formula, it is ALWAYS co-located with
#: the clause, so geom scattering the centered "... päätöksen mukaisesti" formula far from
#: its clause does not cause the (genuine) clause to be dropped.
_PROVISION_MARK_RE = compile_classifier_regex(
    r"§",
    classifier_id="fi.he_proposed_effect_reading.provision_mark",
    enable_prefilter=True,
)

#: A WHOLE-ANNEX / WHOLE-CHAPTER amendment target — the one genuine johtolause shape that lists
#: NO "§": "muutetaan … lain (N/YEAR) liite … seuraavasti:" (replace an annex, HE 151/2013) and
#: "lisätään … (N/YEAR) … uusi 4 a luku seuraavasti:" (insert a chapter, HE 101/2020). Both lower
#: to a clean op ("1471/1994"; "1227/2016/4a"), but the §-only provision guard
#: (:data:`_PROVISION_MARK_RE`) dropped the whole clause. Accepted ONLY as a FALLBACK when no "§"
#: is present in the same head→terminator window (a §-listing directive is unaffected), and the
#: word must be the nominative annex/chapter target ("liite"/"luku"), never an inflected
#: cross-reference ("5 luvun", "liitteessä"), so a perustelut sentence mentioning a chapter in
#: passing is not admitted. Flat/bounded quantifiers (FW-07); local to
#: :func:`extract_enacting_clause_spans` (the body-scoping recognizers stay §-strict).
_ANNEX_CHAPTER_TARGET_RE = compile_classifier_regex(
    r"\bliite\b|\bluku\b",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.annex_chapter_target",
    enable_prefilter=True,
)

#: The enactment FORMULA token ("<Eduskunnan|Valtioneuvoston|…ministeriön> päätöksen
#: mukaisesti") that introduces every genuine johtolause.  It is NOT required in general (geom
#: can scatter the centered formula far from its clause — see
#: :func:`extract_enacting_clause_spans`), but it is the corroboration demanded of the one
#: AMBIGUOUS head verb, "korvataan" (:func:`_korvataan_head_is_directive`).  Matched by
#: ``str.find`` on a lowercased window (no regex — the same flat-census discipline as
#: :data:`_LAKIEHDOTUS_HEADING` / :data:`_ASETUSLUONNOS_HEADING`); the flattened reading text
#: collapses whitespace runs to single spaces, so the single-space form is reliable.
_ENACTMENT_FORMULA = "päätöksen mukaisesti"

#: How far BEFORE a "korvataan" head, and AFTER its citation, the enactment formula is
#: accepted as corroboration (a genuine johtolause prints "… päätöksen mukaisesti korvataan
#: … (N/YEAR) … seuraavasti:", the formula abutting the head; geom may reorder the centered
#: formula onto the line just AFTER the provision list, hence the small forward window too).
_KORVATAAN_FORMULA_REACH = 300
_KORVATAAN_FORMULA_AFTER_CITE = 60

#: Any amendment verb (vs the new-law-only "säädetään"): tells a proposed-AMENDMENT HE
#: apart from a pure new-statute enactment when the XML lowers to zero ops.
_AMEND_VERB_RE = compile_classifier_regex(
    r"\b(muut(?:etaan|tanut|ettu)|lis[äa]t|kumo|korv|poist|siirr)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.amend_verb",
    enable_prefilter=False,
)


def _korvataan_head_is_directive(flat: str, hstart: int, cite_end: int) -> bool:
    """True iff an ambiguous ``korvataan`` head is a genuine amendment directive, not body prose.

    ``korvataan`` is the ONE amendment-head verb (:data:`_HE_HEAD_VERB_RE`) that is ALSO
    pervasive body prose.  As a directive it means "is replaced" (rare — a replacement is
    normally written ``muutetaan``); as substantive prose it means "is reimbursed / compensated",
    which saturates social-insurance and health-law bill BODIES ("… sairaanhoidon kustannuksia,
    jos kustannukset korvataan vankeuslain (767/2005) 10 luvun 7 §:n perusteella; 7) …").  Such
    a body cross-reference carries an amendment verb + a parenthesised statute citation + "§" +
    a downstream "seuraavasti:", so it MIMICS an enacting clause and was lowered as a phantom
    amendment of the merely CROSS-REFERENCED statute (HE 103/2013: 12 phantom ops on vankeuslaki
    767/2005 — a law the HE never amends — that the reclassifier then force-typed benign
    ``pdf_out_of_scope_statute``, masking a target-misresolution defect).

    Unlike ``muutetaan`` / ``lisätään`` / ``kumotaan`` — rare in prose, so admitted with no
    corroboration (a genuine clause needs no formula; geom may scatter it) — a ``korvataan`` head
    is admitted ONLY when the enactment FORMULA (:data:`_ENACTMENT_FORMULA`) corroborates it:
    just BEFORE the head (the formula abutting it) or just AFTER its citation (geom reordered the
    centered formula past the provision list).  Purely PDF-structural; never reads the XML.
    """
    lo = max(0, hstart - _KORVATAAN_FORMULA_REACH)
    if _ENACTMENT_FORMULA in flat[lo:hstart].lower():
        return True
    return _ENACTMENT_FORMULA in flat[cite_end : cite_end + _KORVATAAN_FORMULA_AFTER_CITE].lower()


def _governing_cite_after(flat: str, lo: int, hi: int) -> "re.Match[str] | None":
    """First GOVERNING statute cite "(NUM/YEAR)" in ``flat[lo:hi]``, skipping history-list ids.

    The GOVERNING (amended) act of a johtolause directive is cited right after the verb head
    and its law-name — BEFORE any "sellaisena kuin se on … / sellaisina kuin ne ovat …"
    amendment-history sub-clause (:data:`_HISTORY_MARKER_RE`).  Every parenthesised id that
    appears AFTER that marker within the directive is a PRIOR AMENDING act of the touched
    sections, not the target (e.g. "muutetaan 3 §:n 6 ja 7 kohta … sellaisina kuin niistä ovat,
    73 § osaksi laissa 449/2012, 79 § laeissa … ja (668/2013), …": (668/2013) is merely the most
    recent amending act).  We therefore return the first ``(NUM/YEAR)`` with NO history marker
    between ``lo`` and the cite — the genuine governing anchor — and ``None`` when a directive
    head carries ONLY history-list ids (a same-bill continuation verb whose governing act was
    named by an earlier head; the earlier head's span already covers these provisions).

    Purely PDF-structural (it reads only the johtolause word order), so it never risks dropping
    a real SECOND bill: a real bill prints its own "muutetaan <name> (id)" with the governing id
    BEFORE any "sellaisina", which this returns unchanged.
    """
    for cite in _CITE_RE.finditer(flat, lo, hi):
        if _HISTORY_MARKER_RE.search(flat, lo, cite.start()) is None:
            return cite
    return None


def _is_continuation_head(flat: str, hstart: int, scan_lo: int) -> bool:
    """True iff an amendment-verb head at ``hstart`` continues an already-open johtolause.

    A CONTINUATION head is preceded — since the last "seuraavasti:" terminator (or the scan
    start) — by another amendment-verb head that opened the current johtolause: the two share a
    directive block ("kumotaan (id) … muutetaan … lisätään … seuraavasti:").  The opening head's
    span already runs to the shared terminator and covers this head's provisions, so a
    continuation head that carries no governing cite of its own is a redundant duplicate.  An
    OPENING head (none precedes it in the block) is NOT a continuation and is kept.
    """
    prev_term = None
    for t in _TERMINATOR_RE.finditer(flat, scan_lo, hstart):
        prev_term = t
    block_lo = prev_term.end() if prev_term is not None else scan_lo
    return _HE_HEAD_VERB_RE.search(flat, block_lo, hstart) is not None


#: Bounded window back from a "... seuraavasti:" terminator (AGENTS.md §1.11 bound).
_MAX_CLAUSE_CHARS = 2400

#: Widened head→"seuraavasti:" bound used ONLY once the scan is anchored at the genuine
#: "Lakiehdotukset" bills-section heading (:func:`_lakiehdotus_scan_start`). A STRUCTURAL
#: mega-amendment johtolause enumerates hundreds of provisions and runs 3k–13k chars to its
#: terminator, overflowing the narrow default → the whole clause (and every op it carries) was
#: silently dropped (the dominant mega-omnibus op_missing cause). The narrow default cannot
#: simply be raised: a wide window over the FULL region lets detailed-perustelut prose (which
#: repeats the amendment-verb + citation + "§" + "seuraavasti" signature) be mis-read as
#: clauses (op_extra explosion). Anchoring at the bills heading FENCES the perustelut out, so
#: the bound can be widened here without that regression. Set just above the largest real
#: johtolause (~13.4k over the census) with margin, yet finite so a terminator-less head cannot
#: grab an arbitrarily distant terminator. Bounded (FW-07).
_LAKIEHDOTUS_SCAN_BOUND = 16000

#: The genuine bills-section heading token a modern multi-bill HE prints its lakiehdotus
#: directives under ("Lakiehdotukset 1. Laki …", nominative plural). Matched by ``str.rfind``
#: (no regex — keeps the semantic-plane regex census flat, the same discipline as
#: :func:`_resolve_span_end` / :func:`_statute_id_of`).
_LAKIEHDOTUS_HEADING = "Lakiehdotukset"

#: End-of-lakiehdotus marker: after the bill directives an HE carries the
#: Rinnakkaistekstit (parallel-texts appendix — a two-column
#: "Voimassa oleva laki | Ehdotus" reprint of every amended law) and the Liitteet.
#: Those appendices reprint amendment-verb + citation + "§ ... seuraavasti"
#: signatures that flatten into SPURIOUS enacting-clause spans resolving to extra
#: (often foreign-statute) targets — the dominant op_extra source. We bound the
#: clause scan to the text BEFORE the first such heading. Only the UNAMBIGUOUS
#: section headings match — "Rinnakkaisteksti(t)" and the PLURAL "Liitteet" — never
#: bare "Liite", which occurs in genuine bill text ("muutetaan liite 1 ...").
#: Flat quantifiers only (FW-07).
_LAKIEHDOTUS_END_RE = compile_classifier_regex(
    r"\b(?:Rinnakkaisteksti[a-zä]{0,4}|Liitteet)\b",
    classifier_id="fi.he_proposed_effect_reading.lakiehdotus_end",
    enable_prefilter=True,
)

#: Minimum dots that mark a TABLE-OF-CONTENTS dotted leader ("Rinnakkaistekstit . . . . 41").
#: A genuine sentence following a heading never opens with a run of bare dots, so four is an
#: ample, false-positive-safe floor.
_TOC_LEADER_MIN_DOTS = 4


#: A table-of-contents dotted-leader RUN ("muuttamisesta . . . . . . 30"), space-tolerant.
#: Used to convict an appendix heading that a PREVIOUS TOC line's leader immediately precedes.
_TOC_LEADER_RUN_RE = re.compile(r"\.(?:\s?\.){%d,}" % (_TOC_LEADER_MIN_DOTS - 1))

#: How far BEFORE an appendix heading a preceding TOC dotted leader may sit and still convict it
#: as a front-matter entry (the previous line's "<title> . . . . <page> LIITE" furniture).
_TOC_LEADER_BEFORE_REACH = 60


def _toc_leader_precedes(flat: str, pos: int) -> bool:
    """True iff a table-of-contents dotted-leader run sits just BEFORE ``flat[pos]``.

    The genuine appendix heading is preceded by the last bill's substantive text / signature
    block (prose, never a dot run); a TABLE-OF-CONTENTS entry is preceded by the PREVIOUS
    entry's dotted leader and page number ("… muuttamisesta . . . . . . 30 LIITE
    Rinnakkaisteksti"). This catches the TOC entry whose OWN leader trails the bill TITLE it
    names ("Rinnakkaistekstit 1. Laki … muuttamisesta . . . 37"), which
    :func:`_starts_with_toc_leader` (an immediately-after check) misses. Purely PDF-structural.
    """
    # lawvm-regex: witness_only PDF-witness structural anchor (TOC dotted-leader run); never reads XML.
    return _TOC_LEADER_RUN_RE.search(flat[max(0, pos - _TOC_LEADER_BEFORE_REACH):pos]) is not None


def _starts_with_toc_leader(flat: str, pos: int) -> bool:
    """True iff ``flat[pos:]`` opens with a table-of-contents dotted-leader run.

    A TOC entry prints its label then a dotted leader to the page number
    ("Rinnakkaistekstit . . . . . . 41"); a GENUINE body appendix heading is immediately
    followed by parallel-text content ("Voimassa oleva laki | Ehdotus …"), never a leader.
    So a leader immediately trailing an appendix-heading match convicts it as a front-matter
    TOC entry. Bounded MANUAL scan (no regex — the flat-census / FW-07 discipline of
    :func:`_numbered_bill_follows` / :func:`_lakiehdotus_scan_start`): count dots, tolerate the
    single spaces the flattener leaves between them, stop at the first other char. A run of
    ``_TOC_LEADER_MIN_DOTS`` dots convicts; anything else (a real word, a page digit, a stray
    single dot) does not.
    """
    dots = 0
    for c in flat[pos : pos + 256]:
        if c == ".":
            dots += 1
            if dots >= _TOC_LEADER_MIN_DOTS:
                return True
        elif c != " ":  # a leader tolerates the single spaces between its dots
            return False
    return False


def _first_appendix_end(flat: str, *, aggressive: bool = False) -> "re.Match[str] | None":
    """First GENUINE appendix-heading match in ``flat``, skipping table-of-contents entries.

    :data:`_LAKIEHDOTUS_END_RE` locates the "Rinnakkaistekstit"/"Liitteet" heading that opens
    the post-bill appendix. In an old-format HE the same word FIRST appears in the front-matter
    table of contents ("… Rinnakkaistekstit . . . . 41"), and cutting there dropped the entire
    bill body (4 of the 14 pdf_no_clause HEs). A TOC entry is distinguished PURELY STRUCTURALLY
    by the dotted leader immediately trailing its label (:func:`_starts_with_toc_leader`),
    whereas a real body heading is followed by the parallel-text reprint. We return the first
    match that is NOT a TOC entry, or ``None`` if every match is one (then the region is left
    uncut — correct: the real appendix is beyond the page window or absent, bills stay in scope).
    """
    # lawvm-regex: witness_only PDF-witness structural anchor (appendix heading enumeration); never reads XML.
    for m in _LAKIEHDOTUS_END_RE.finditer(flat):
        # A TOC entry is convicted by a dotted leader trailing its label (an old-format HE
        # lists "Rinnakkaistekstit … 41" — the always-on check). The FALLBACK adds the
        # preceding-leader signal, which catches a TOC entry whose OWN leader trails the bill
        # TITLE it names ("Rinnakkaistekstit 1. Laki … muuttamisesta . . . 37") — that cut the
        # whole bill body to the cover page (HE 47/1999, 73/1996, 82/1997). Gated to the fallback
        # so it can never skip a genuine appendix cut on a currently-detected HE.
        if _starts_with_toc_leader(flat, m.end()) or (
            aggressive and _toc_leader_precedes(flat, m.start())
        ):
            continue
        return m
    return None


#: The editorial section heading a multi-instrument HE prints its DRAFT-DECREE
#: (asetusluonnos) proposals under — the decrees sit AFTER the law-bills and their
#: rinnakkaistekstit appendix, so :data:`_LAKIEHDOTUS_END_RE` truncates them away with the
#: appendix (their genuine "muutetaan … (N/YEAR) … § … seuraavasti:" directives were dropped
#: as op_missing while the XML witness parses them).  Matched by ``str.find`` (no regex — the
#: same discipline as :data:`_LAKIEHDOTUS_HEADING`).  A draft decree's enacting clause carries
#: the SAME amendment-directive grammar as a law bill; only its enactment FORMULA differs — a
#: decree is issued "Valtioneuvoston/…ministeriön päätöksen mukaisesti" (never the law bills'
#: "Eduskunnan päätöksen mukaisesti"), which is the structural discriminator below.
_ASETUSLUONNOS_HEADING = "Asetusluonnokset"

#: A DRAFT-DECREE amendment johtolause head: the decree enactment formula immediately
#: followed by a STRONG amendment verb.  The formula ("Valtioneuvoston …" / a
#: "…ministeriön päätöksen mukaisesti") is unique to a proposed asetus and never appears in a
#: law bill or its rinnakkaisteksti (those read "Eduskunnan päätöksen mukaisesti"), so this is
#: the structural anchor that (a) CONFIRMS a genuine draft-decree section (rejecting a stray
#: "Asetusluonnokset" heading word) and (b) marks where in that section the amendment decrees
#: begin — a leading NEW-decree ("… päätöksen mukaisesti säädetään … nojalla:") carries no
#: amendment op, so ``säädetään`` is deliberately EXCLUDED here: the appended region starts at
#: the FIRST amendment decree, keeping a new-decree's provision bodies out of the scan. The
#: amend-verb list mirrors :data:`_HE_HEAD_VERB_RE`. Flat/bounded quantifiers only (FW-07).
_DECREE_ENACT_RE = compile_classifier_regex(
    r"(?:Valtioneuvoston|ministeri[öo]n)\s{1,4}p[aä]{1,2}t[öo]ksen\s{1,4}mukaisesti\s{1,4}"
    r"(?:muut(?:etaan|ettu)|lis[äa]t[äa]{1,2}n|kumo(?:taan|ttu)|korv(?:ataan|attu))",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.decree_enact",
    enable_prefilter=True,
)

#: The per-page running header "HE <n>/<year> vp" (with its adjacent page number) that the
#: text layer emits at every page top/bottom. It lands MID-body when a provision spans a
#: page break ("…joka 4 HE 84/1998 vp omistajan…"), breaking payload equality. It is never
#: part of a proposed body, so deleting it (and the immediately-adjacent page digits) is
#: safe. Bounded/flat quantifiers (FW-07). "HE n/year vp" ≠ a "(n/year)" statute citation,
#: so this does not touch the enacting-clause citation anchor. The SECOND alternative is the
#: DASH form the lakiehdotus reprint carries at each page top — "<YEAR> vp - HE <NUM> <page>"
#: ("1992 vp - HE 231 3", "1993 vp - HE 285 7") — same running-header furniture, opposite
#: token order and no "/year"; its trailing digits are the liite / page number.
#:
#: This header is stripped BEFORE de-hyphenation (see :func:`_flatten_reading_text`), for the
#: SAME reason as the signature-date furniture below: when a word wraps at a PAGE break the
#: header is emitted BETWEEN the trailing hyphen and its continuation ("eyden jär-\n2 HE
#: 195/1996 vp\njestämisestä" for "järjestämisestä"). If the header is stripped only AFTER
#: de-hyphenation, de-hyphenation sees the header's leading page digit right after the hyphen
#: ("jär-\n2…"), mis-reads it as a NUMERIC compound seam ("40-vuotias") and KEEPS the hyphen;
#: the later strip then leaves a spurious "jär- jestämisestä" residual (the residual-hyphen-
#: at-seam payload_mismatch stratum). Stripping the header first lets the trailing hyphen abut
#: its real continuation so the EXISTING corroboration gate in ``dehyphenate`` decides it
#: correctly — fusing the wrapped word and PRESERVING a genuine compound ("maa- ja",
#: "rakennus- tai", which are NOT header-interleaved and survive untouched). The residual
#: single mid-word space the " " replacement leaves ("jär jestämisestä") is then folded by the
#: adjudicator-proven WHITESPACE_MIDWORD quotient at comparison time.
_PAGE_FURNITURE_RE = compile_classifier_regex(
    r"(?:\d{0,4}\s{0,3}HE\s{1,3}\d{1,4}/\d{4}\s{1,3}vp\s{0,3}\d{0,4}"
    r"|\d{4}\s{1,3}vp\s{0,3}-?\s{0,3}HE\s{1,3}\d{1,4}\s{0,3}\d{0,4})",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.page_furniture",
    enable_prefilter=False,
)

#: The Helsinki signature-DATE line ("Helsingissä 9 päivänä lokakuuta 1992") the centered
#: enacting furniture carries between the President's name and the bill body. On a two-column
#: lakiehdotus reprint the text layer SCATTERS this centered line INTO a mid-column word,
#: splitting an end-of-line hyphenation ("työnan-<Helsingissä 9 päivänä lokakuuta 1992>tajanaan
#: …") so de-hyphenation can no longer rejoin "työnantajanaan". It is pure enacting furniture,
#: never provision text, so it is deleted BEFORE de-hyphenation (letting the split word rejoin).
#: The day digit + "…kuuta" month + 4-digit year make it specific enough to never hit body
#: prose. Flat/bounded quantifiers (FW-07). The trailing ``\s{0,4}`` swallows the line break
#: that followed the scattered furniture so the split hyphen glyph ("työnan¬<date>¬tajanaan")
#: abuts its continuation ("työnan¬tajanaan") and de-hyphenation can fuse "työnantajanaan";
#: the phrase is replaced by "" (not a space) for the same reason.
_SIGNATURE_DATE_RE = compile_classifier_regex(
    r"Helsingiss[aä]\s{0,3}\d{1,2}\s{0,3}p[aä]iv[aä]n[aä]\s{0,3}[a-zäö]{3,12}kuuta\s{0,3}\d{4}\s{0,4}",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.signature_date",
    enable_prefilter=False,
)

#: A CHAPTER ordinal glued to its "luku"/"luvu" chapter noun ("15lukuun", "16luvun") — a geom
#: text-layer artifact that drops the thin space between the number and the chapter word in a
#: two-column lakiehdotus reprint.  The XML clause always spaces it ("15 lukuun"), so the shared
#: johtolause lexer tokenizes the XML "15" + "lukuun" as NUM + LUKU (chapter scope resolved) but
#: the glued PDF "15lukuun" as a single opaque WORD — dropping the chapter, so the op target reads
#: bare ("39/1889/12a" vs XML "39/1889/luku_15/12a") and never pairs (double-counted op_missing +
#: op_extra).  Restoring the missing space is a PDF-reading-faithfulness fix on PDF-STRUCTURAL
#: signal only (a digit abutting the chapter-noun stem is never a legitimate token); it lets BOTH
#: witnesses flow through the IDENTICAL lexer with the chapter intact, and never reads the XML
#: answer key.  Fixed-width look-behind + bounded stem alternation, no variable quantifiers
#: (FW-07); the zero-width insert leaves an already-spaced "15 luvun" untouched.
_PDF_GLUED_CHAPTER_RE = compile_classifier_regex(
    r"(?<=\d)(?=luku|luvu)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_glued_chapter",
    enable_prefilter=False,
)

#: A statute citation "(NUM/YEAR)" whose SLASH glyph the text layer mis-read as a digit "1".
#: In a stratum of 1990s HEs the "/" in a parenthesised cite renders as "1" in the embedded
#: font ("(1505/1992)" → "(150511992)", "(543/1994)" → "(54311994)", "(704/75)" →
#: "(704175)"), so the cite ANCHOR (:data:`_CITE_RE`) never fires and the whole enacting clause
#: is dropped (pdf_no_clause) even though the johtolause is fully present. We REPAIR the token
#: back to "(NUM/YEAR)" so BOTH the anchor AND the shared :func:`_parse_one_clause` resolver see
#: the correct citation — and, crucially, resolve it IDENTICALLY to the XML witness (whose
#: johtolause carries the clean "(NUM/YEAR)"): a 4-digit-year cite resolves the same statute id
#: on both, and a 2-digit-year cite that the shared resolver leaves EMPTY does so on both (the
#: XML op then also carries an empty statute id — they still match on the provision path). This
#: is a PDF-reading-faithfulness repair on PDF-STRUCTURAL signal only; it never reads the XML.
#:
#: SAFETY: the YEAR is anchored to the token's LAST digits (4-digit form first) and constrained
#: to a real statute-year band (1600–2099) by :func:`_cite_year_band_plausible`, and the slash
#: surrogate is the single "1" that must sit immediately before it — so the split is unambiguous
#: and a parenthesised non-citation number (a monetary figure, a long id) whose trailing digits
#: are not a plausible year is left untouched. The 4-digit form runs first (tighter, band-gated);
#: the 2-digit fallback recovers the pre-2000 typographic convention ("(704/75)"). Flat/bounded
#: quantifiers (FW-07).
#:
#: The restore-then-VALIDATE mechanic is jurisdiction-agnostic and lives in
#: :func:`lawvm.ingest.text_layer_repair.repair_glyph_substitution`; only the "(NUM/YEAR)" cite
#: SHAPE (below) and the 1600–2099 YEAR BAND (the validator) are FI/EU-citation-specific surface.
#: The 4-digit shape captures the trailing 4 digits as the year; the band check is the validator,
#: not baked into the pattern, so this token repair is ONE registered caller of the general seam.
_CITE_SLASH_AS_ONE_4_RE = compile_classifier_regex(
    r"\((\d{1,4})1(\d{4})\)",
    classifier_id="fi.he_proposed_effect_reading.cite_slash_as_one_4",
    enable_prefilter=False,
)
_CITE_SLASH_AS_ONE_2_RE = compile_classifier_regex(
    r"\((\d{1,4})1(\d{2})\)",
    classifier_id="fi.he_proposed_effect_reading.cite_slash_as_one_2",
    enable_prefilter=False,
)

#: The FI/EU statute-year band the restored 4-digit cite must sit in (1600–2099) for the slash
#: repair to be adopted — the independent validator that keeps a parenthesised monetary figure /
#: long id from being mangled into a phantom citation.
_CITE_YEAR_LO, _CITE_YEAR_HI = 1600, 2099


def _cite_year_band_plausible(match: "re.Match[str]") -> bool:
    """Is the restored cite's 4-digit YEAR (group 2) inside the statute-year band? (validator)."""
    return _CITE_YEAR_LO <= int(match.group(2)) <= _CITE_YEAR_HI


def _repair_slash_as_one_cites(text: str) -> str:
    """Restore the "/" a text layer rendered as "1" inside a statute citation (see above).

    Delegates the restore-then-validate mechanic to the general
    :func:`~lawvm.ingest.text_layer_repair.repair_glyph_substitution` seam, supplying the
    FI/EU cite SHAPE + the "/"↔"1" confusion + the 1600–2099 year-band VALIDATOR (4-digit form),
    then the 2-digit-year fallback (whose 2-digit tail carries no band constraint).
    """
    # lawvm-regex: witness_only PDF-witness glyph-substitution repair (cite slash-as-"1"); never reads XML.
    text = repair_glyph_substitution(
        text,
        corrupt_re=_CITE_SLASH_AS_ONE_4_RE,
        restore=r"(\1/\2)",
        is_plausible=_cite_year_band_plausible,
    )
    # lawvm-regex: witness_only PDF-witness glyph-substitution repair (2-digit-year form); never reads XML.
    return repair_glyph_substitution(
        text, corrupt_re=_CITE_SLASH_AS_ONE_2_RE, restore=r"(\1/\2)"
    )


#: A private-use sentinel marking where an isolated mid-body page-number line was removed (i.e. a
#: PAGE BREAK fell inside a section body).  Used ONLY by :func:`_pdf_proposed_bodies`: when a
#: dash-elided body SPANS one, the capture stitched text across a page break whose text layer may
#: carry an unresolved hyphen seam or scattered furniture ("…Pää-<hdr><pagenum>töksen…" for
#: "Päätöksen"); such a body is DEFERRED, never forced into a payload_mismatch (AGENTS.md: a
#: segmentation / extraction miss is a deferral, never a "the HE proposes different text" diff).
_PDF_PAGE_BREAK_SENTINEL = ""

#: An ISOLATED page-number line ("…eläkelain mukaisen\n119\nvanhuuseläkkeen…") the text layer
#: emits mid-body at a page break.  It is distinct from the running header (:data:`_PAGE_FURNITURE_RE`)
#: and survives it when a blank line separates the two (the header's tight trailing bound cannot
#: reach across it).  Captured WITH its preceding line so a genuine REFERENCE number ("§:n 1
#: momentissa", "1 momentin 3 kohta" — preceded by a section marker or a legal-unit word, via
#: :data:`_PDF_REF_NUMBER_CONTEXT_RE`) is KEPT while a page number (preceded by ordinary prose) is
#: dropped.  The following-content guard requires prose / a "N)" marker after the digit line so a
#: section header ("14 §") or a wrapped list marker ("2\n)") is never eaten.  Flat/bounded (FW-07).
_PDF_PAGE_NUMBER_LINE_RE = compile_classifier_regex(
    r"([^\n]{0,24})\n[ \t\r]*\d{1,4}[ \t\r]*\n"
    r"(?=[ \t\r]*(?:[a-zà-öø-ÿ]|\d{1,2}\s{0,2}\)))",
    classifier_id="finland.he_proposed_effect_reading.PDF_PAGE_NUMBER_LINE_RE",
    enable_prefilter=False,
)
_PDF_REF_NUMBER_CONTEXT_RE = compile_classifier_regex(
    r"(?:§[:a-zäö]{0,4}|moment\w*|kohd\w*|pykäl\w*|luvu\w*|luku)\s*$",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_ref_number_context",
    enable_prefilter=True,
)


def _strip_page_number_lines(reading_text: str) -> str:
    """Replace isolated mid-body page-number lines with :data:`_PDF_PAGE_BREAK_SENTINEL`.

    A legal REFERENCE number (preceded by a section marker / legal-unit word) is KEPT; only a
    genuine PAGE number (preceded by ordinary prose) is removed.  Applied ONLY on the body-
    segmentation path (:func:`_pdf_proposed_bodies`), so the shared op-segmentation flatten and
    its de-hyphenation are untouched.
    """

    def repl(m: "re.Match[str]") -> str:
        if _PDF_REF_NUMBER_CONTEXT_RE.search(m.group(1)):
            return m.group(0)  # a legal reference number, not page furniture
        return m.group(1) + "\n" + _PDF_PAGE_BREAK_SENTINEL + "\n"

    return _PDF_PAGE_NUMBER_LINE_RE.sub(repl, reading_text or "")


def _flatten_reading_text(reading_text: str, *, aggressive: bool = False) -> str:
    """De-hyphenate, strip per-page running headers, and whitespace-flatten reading text.

    ``aggressive`` enables the reading-fidelity REPAIRS that recover an otherwise-undetectable
    enacting clause (a text-layer glyph-substitution fix — the slash-as-"1" citation, see
    :func:`_repair_slash_as_one_cites`). It is OFF by default and is only ever set on the
    :func:`compare_he` FALLBACK for an HE the normal path found NO clause in, so a currently-
    detected HE's text is byte-identical and cannot be perturbed (0 collateral). The repair is a
    correct read, but it also surfaces additional GENUINE content on already-detected HEs
    (secondary decree bills, extra cross-references) that shifts their divergence set — gating it
    to the no-clause fallback keeps the recovery from disturbing the working corpus.

    BOTH page furniture classes — the centered signature-date line
    (:data:`_SIGNATURE_DATE_RE`) and the per-page running header (:data:`_PAGE_FURNITURE_RE`)
    — are stripped BEFORE de-hyphenation, because either can be emitted BETWEEN a wrapped
    word's trailing hyphen and its continuation at a column/page break. Removing them first
    lets the trailing hyphen abut its real continuation so ``dehyphenate``'s corroboration
    gate resolves it correctly (fuse a wrapped word, PRESERVE a genuine compound) instead of
    mis-reading the header's leading page digit as a numeric compound seam and stranding a
    spurious "word- word" residual. The header is replaced by a SPACE (not ""): unlike the
    hyphen-adjacent case, an INLINE header glues its neighbours if deleted, so the space is
    kept and the one residual mid-word space it leaves at a hyphen seam ("jär jestämisestä")
    is folded by WHITESPACE_MIDWORD at comparison time.
    """
    # P3.2b: this is READ-TIME normalisation of the PDF witness (asymmetric — the XML side is not
    # flattened here). The later refactor would keep this reading RAW and move the equalisation to
    # comparison time (the symmetric HE_OP_EQUIVALENCE_SPEC folds), so the reading a disposition
    # cites is the unaltered source. GATED on the P3.2 masking measurement — do not move it before
    # re-measuring (tools.fi_he_equivalence_masking).
    text = _SIGNATURE_DATE_RE.sub("", reading_text or "")
    text = _PAGE_FURNITURE_RE.sub(" ", text)
    text = dehyphenate(text)
    text = re.sub(r"[ \t\r\n­]+", " ", text).strip()
    # Un-glue a chapter ordinal welded to its "luku"/"luvu" noun ("15lukuun" → "15 lukuun"),
    # a geom text-layer artifact, so the shared lexer resolves the chapter scope on the PDF
    # witness exactly as it does on the XML witness (see :data:`_PDF_GLUED_CHAPTER_RE`).
    text = _PDF_GLUED_CHAPTER_RE.sub(" ", text)
    # FALLBACK only: repair a statute citation whose "/" the text layer rendered as "1"
    # ("(150511992)" → "(1505/1992)"), so the cite anchor fires and the shared parser resolves it
    # exactly as the XML witness does (see :func:`_repair_slash_as_one_cites`).
    if aggressive:
        text = _repair_slash_as_one_cites(text)
    return text


def _asetusluonnos_region(flat: str, lo: int) -> str:
    """The DRAFT-DECREE (asetusluonnos) directive block in ``flat[lo:]``, or "" if none.

    In a multi-instrument HE the proposed decrees (asetusluonnokset) are printed UNDER their
    own section heading AFTER the law-bills' rinnakkaistekstit appendix — i.e. after the
    :data:`_LAKIEHDOTUS_END_RE` cut ``lo``.  They carry the identical
    "muutetaan … (N/YEAR) … § … seuraavasti:" amendment grammar the XML witness parses, so
    dropping them with the appendix strands their ops as op_missing.  This recovers ONLY that
    block, LABEL-INDEPENDENTLY (never reads the XML answer key):

      * The genuine section is fixed by the "Asetusluonnokset" editorial heading (``str.find``
        after the appendix cut, so a table-of-contents entry that precedes the cut is skipped).
      * A stray heading word is rejected — and a leading NEW decree's provision bodies are
        excluded — by anchoring the returned region at the FIRST **amendment** decree johtolause
        (:data:`_DECREE_ENACT_RE`: the "Valtioneuvoston/…ministeriön päätöksen mukaisesti" +
        amend-verb signature that a law bill / rinnakkaisteksti can never carry).  No such
        amendment directive ⇒ nothing to recover ⇒ "" (unchanged behaviour).
      * The block ends at the next appendix heading after it (a decree's own rinnakkaisteksti,
        were one ever printed), else the document end.

    Because the appended block BEGINS at the decree amendment formula, only genuine draft-decree
    directives — never perustelut (which precede the law-bills) or the rinnakkaistekstit
    (which lie between ``lo`` and this block) — enter the scan.
    """
    d = flat.find(_ASETUSLUONNOS_HEADING, lo)
    if d < 0:
        return ""
    # lawvm-regex: witness_only PDF-witness structural anchor (draft-decree johtolause); never reads XML.
    enact = _DECREE_ENACT_RE.search(flat, d)
    if enact is None:
        return ""
    # lawvm-regex: witness_only bound the decree block before any trailing appendix reprint of it.
    end = _LAKIEHDOTUS_END_RE.search(flat, enact.start())
    return flat[enact.start() : end.start()] if end else flat[enact.start() :]


def _lakiehdotus_region(flat: str, *, aggressive: bool = False) -> str:
    """Flattened reading text with the appendix elided but the draft decrees kept.

    The bill directives (lakiehdotus) always precede the parallel-texts appendix, so cutting at
    the first appendix heading drops the spurious enacting-clause spans the two-column reprint
    would otherwise yield — without touching a genuine directive.  No heading present (the
    common case: HEs with no rinnakkaistekstit) → unchanged.

    A multi-instrument HE, however, prints its DRAFT-DECREE (asetusluonnos) proposals AFTER that
    appendix; they carry the same amendment grammar the XML witness parses, so eliding them with
    the appendix stranded their ops as op_missing.  When such a block is present
    (:func:`_asetusluonnos_region`) it is re-appended after the pre-appendix text (joined by a
    single space, which cannot bridge an enacting clause across the seam because the pre-appendix
    text ends at a completed bill).  HEs with no draft decrees are byte-for-byte unchanged.

    The appendix heading is resolved by :func:`_first_appendix_end`, which SKIPS a front-matter
    table-of-contents entry (an old-format HE lists "Rinnakkaistekstit … 41" in its
    sisällysluettelo; cutting there truncated the whole bill body to the cover page). A HE whose
    only appendix match is a TOC entry is left uncut.
    """
    m = _first_appendix_end(flat, aggressive=aggressive)
    if m is None:
        return flat
    head = flat[: m.start()]
    decree = _asetusluonnos_region(flat, m.end())
    return f"{head} {decree}" if decree else head


def _numbered_bill_follows(flat: str, p: int) -> bool:
    """True iff a numbered bill token ("<digits>. <bill-title>") begins at/just after ``flat[p:]``.

    The genuine "Lakiehdotukset" section heading is ALWAYS immediately followed by its first
    numbered bill; a stray capitalized "Lakiehdotukset" word in prose is not. Confirming the
    numbered-bill follow lets the heading anchor reject that stray word without a regex
    (bounded manual scan → the regex census stays flat).

    A numbered bill's title is either an AMEND-bill "Laki … / Laiksi … / Laeiksi …" (the
    common case) or a NEW-law bill whose title is a single capitalized COMPOUND word ENDING
    in "laki"/"laiksi" ("Lakiehdotukset 1. Yleistukilaki …", "… 1. Ampuma-aselaki …").
    Requiring only the "Laki …" head DROPPED the anchor for a compound-titled new-law bill,
    leaving the narrow char bound in force — which then silently drops that HE's long
    chapter-organized johtolause past the bound (its whole op-set lost as op_missing). The
    window is widened to 48 chars so the full first title word is seen for the ending test.
    """
    seg = flat[p : p + 48].lstrip(" ")
    i = 0
    while i < len(seg) and seg[i].isdigit():
        i += 1
    if i == 0:  # no bill ordinal
        return False
    rest = seg[i:].lstrip(" ")
    if not rest.startswith("."):
        return False
    title = rest[1:].lstrip(" ")
    if title.startswith(("Laki", "Laiksi", "Laeiksi")):
        return True
    first = title.split(" ", 1)[0].rstrip(".,:;").lower()
    return bool(first) and first.endswith(("laki", "laiksi"))


def _lakiehdotus_scan_start(flat: str) -> int:
    """Offset of the genuine "Lakiehdotukset" bills-section heading in ``flat``, else 0.

    A modern multi-bill HE prints its bill directives under a "Lakiehdotukset 1. Laki …"
    (nominative-plural) section heading. The perustelut that PRECEDE it discuss the same
    provisions with the same amendment-verb + citation + "§" + "seuraavasti" signature, so a
    widened char bound over the whole region would mis-read them as enacting clauses (op_extra).
    Anchoring the scan at this heading FENCES the perustelut out, which is what lets
    :func:`extract_enacting_clause_spans` widen the bound (:data:`_LAKIEHDOTUS_SCAN_BOUND`) to
    admit a mega-johtolause without that regression. An EARLIER "Lakiehdotukset" is the
    table-of-contents entry, so the LAST heading is taken (``str.rfind`` back-scan, no regex);
    each candidate must be followed by a numbered bill ("N. Laki") so a stray capitalized word
    is skipped. No heading (single-bill / older HEs) → 0: the scan opens at the region start and
    :func:`extract_enacting_clause_spans` keeps the unchanged narrow default bound.
    """
    end = len(flat)
    probe = len(_LAKIEHDOTUS_HEADING)
    while True:
        pos = flat.rfind(_LAKIEHDOTUS_HEADING, 0, end)
        if pos < 0:
            return 0
        if _numbered_bill_follows(flat, pos + probe):
            return pos
        end = pos  # skip this stray occurrence, keep back-scanning for the real heading


def _next_bill_head_pos(flat: str, lo: int, hi: int) -> int:
    """Start offset of the next amendment-verb head+citation in ``flat[lo:hi]``, else -1.

    An amendment-verb head (:data:`_HE_HEAD_VERB_RE`) followed by a parenthesized statute
    citation ``(NUM/YEAR)`` (:data:`_CITE_RE`) is the candidate signature of a NEW enacting
    directive — but it is only a CANDIDATE: a same-bill continuation verb
    ("kumotaan (id) N §, muutetaan 3 §:n 6 kohta ... sellaisina kuin ... ja (668/2013) ...")
    also matches, because a provenance clause's LAST enumerated law is sometimes
    parenthesized. The caller (:func:`_resolve_span_end`) disambiguates on a sentence-ending
    period, so this only has to locate the nearest candidate head.
    """
    for h in _HE_HEAD_VERB_RE.finditer(flat, lo, hi):
        cite = _CITE_RE.search(flat, h.end(), min(hi, h.end() + _HEAD_TO_CITE))
        if cite is not None:
            return h.start()
    return -1


def _resolve_span_end(flat: str, cite_end: int, term: "re.Match[str]") -> int:
    """Resolve a directive span's end, guarding a terminator-less repeal from a foreign one.

    Normally a directive ends at its own "... seuraavasti:" terminator (``term.end()``).
    A **terminator-less repeal** ("kumotaan <laki> (329/1999)." / "kumotaan (id) 5 §.") owns
    no "seuraavasti:", so its nearest FORWARD terminator belongs to whatever bill comes next
    — binding that bill's whole provision list to the repealed statute (the dominant op_extra
    source). We detect this by the SENTENCE BOUNDARY: a genuine repeal ends in a PERIOD, and
    the next bill's head+citation lies AFTER that period. So if a candidate later-bill head
    (:func:`_next_bill_head_pos`) is separated from this citation by a sentence-ending period,
    the terminator is FOREIGN and we re-bound the span to that period (a whole-law repeal then
    carries no "§" and is dropped by the caller's provision guard; a single-§ repeal keeps its
    "§" and lowers to its genuine repeal op). If NO period separates them, the "later head" is
    really a SAME-BILL continuation verb ("kumotaan (id) N §, muutetaan ... seuraavasti:")
    whose provenance clause merely happens to carry a parenthesized citation — so the full
    span to "seuraavasti:" is kept, and the combined bill's ops are preserved.

    A geom text-layer can GARBLE the next bill's amendment-verb head ("muutetaan" → the split
    "m uutetacm" seen in HE 114/1998), hiding the boundary from :func:`_next_bill_head_pos` so a
    consequential repeal in a voimaantulo clause ("Tällä lailla kumotaan (264/1961) 17 luvun 10
    §.") grabbed the NEXT bill's "seuraavasti:" and swept that bill's whole provision list onto
    the repealed statute (4 phantom ops on 264/1961 mis-cloned from the 547/1994 bill). The
    enactment FORMULA (:data:`_ENACTMENT_FORMULA`) that introduces EVERY johtolause is a second,
    garble-independent boundary signal (it survives when the verb does not, and it can never sit
    between this citation and its OWN terminator — it precedes the head verb), so we take the
    EARLIER of the verb-head boundary and the formula boundary.
    """
    nxt = _next_bill_head_pos(flat, cite_end, term.start())
    # ``str.find`` (not a regex) locates the enactment formula that opens the next bill's
    # johtolause — a boundary the verb-head detector misses when geom garbles the verb.
    formula = flat.find(_ENACTMENT_FORMULA, cite_end, term.start())
    candidates = [p for p in (nxt, formula) if p >= 0]
    if not candidates:
        return term.end()
    boundary = min(candidates)
    # A plain ``str.find`` (not a regex) locates the sentence-ending period between this
    # citation and the boundary — keeping the raw-``re.compile`` census flat.
    period = flat.find(".", cite_end, boundary)
    return period + 1 if period >= 0 else term.end()


def extract_enacting_clause_spans(
    reading_text: str, *, max_clause_chars: int = _MAX_CLAUSE_CHARS, aggressive: bool = False
) -> list[str]:
    """Segment PDF reading text into enacting-clause spans (named recognizer).

    ``aggressive`` (OFF by default; set only on the :func:`compare_he` no-clause FALLBACK)
    enables the reading-fidelity RECOVERIES that rescue an otherwise-undetectable clause without
    perturbing the working corpus: the slash-as-"1" cite repair + preceding-TOC-leader appendix
    uncut (both via ``_flatten_reading_text`` / ``_lakiehdotus_region``), and admitting a
    WHOLE-ANNEX / WHOLE-CHAPTER target (:data:`_ANNEX_CHAPTER_TARGET_RE`) as the provision
    marker for a "§"-less directive ("… lain (N/YEAR) liite … seuraavasti:").

    An enacting clause has a reliable SIGNATURE that survives geom line-reordering: a
    strong amendment-verb head ("muutetaan"/"lisätään"/"kumotaan"/"korvataan")
    immediately followed by a statute citation "(NUM/YEAR)", then at least one provision
    marker ("§"), running forward to a "... seuraavasti:" terminator.  We anchor on that
    signature rather than on the enactment formula's position — geom can scatter the
    centered "... päätöksen mukaisesti" formula arbitrarily far from its clause, so gating
    on it drops genuine clauses; the co-located "§" provision marker is the robust
    discriminator against a stray perustelut sentence.  A bare body-prose "säädetään" has
    no adjacent citation and is rejected.  Each qualifying span runs from the head to its
    nearest following terminator (bounded by ``max_clause_chars``).  Overlapping /
    duplicate spans (a second head before the same terminator; the rinnakkaistekstit
    repeat) are harmless — the op-set diff de-duplicates by target.  Returns spans in
    reading order.

    When the reading text carries the genuine "Lakiehdotukset N. Laki" bills-section heading
    (:func:`_lakiehdotus_scan_start`), the scan is ANCHORED there — the detailed-perustelut
    that precede it (which carry the same amendment-verb + citation + "§" + "seuraavasti"
    signature) are fenced out — and the head→terminator bound is WIDENED to
    :data:`_LAKIEHDOTUS_SCAN_BOUND` so a STRUCTURAL mega-johtolause (thousands of chars
    enumerating hundreds of provisions) is captured whole rather than dropped past the narrow
    default (the dominant mega-omnibus op_missing cause). With no bills heading (single-bill /
    older HEs) the scan opens at the region start with the unchanged narrow ``max_clause_chars``
    default, so those HEs — and the op_extra guard — are untouched.
    """
    flat = _lakiehdotus_region(
        _flatten_reading_text(reading_text, aggressive=aggressive), aggressive=aggressive
    )
    scan_lo = _lakiehdotus_scan_start(flat)
    # Anchored at the genuine bills heading the perustelut are fenced out, so the char bound
    # can be widened to admit a mega-johtolause; otherwise keep the narrow default.
    bound = _LAKIEHDOTUS_SCAN_BOUND if scan_lo else max_clause_chars
    spans: list[str] = []
    for head in _HE_HEAD_VERB_RE.finditer(flat, scan_lo):
        hstart = head.start()
        # The head must be followed by a statute citation "(NUM/YEAR)" within the window — the
        # existence anchor that separates a genuine johtolause from a stray perustelut sentence.
        cite = _CITE_RE.search(flat, head.end(), min(len(flat), head.end() + _HEAD_TO_CITE))
        if cite is None:
            continue
        # DROP a redundant CONTINUATION head whose only nearby "(NUM/YEAR)" is a history-list
        # amending act.  A combined johtolause ("kumotaan <name> (301/2004) N §, … muutetaan 3 §
        # … sellaisina kuin niistä ovat … ja (668/2013) …, seuraavasti:") is split by finditer
        # into one span per verb head; the CONTINUATION heads (muutetaan/lisätään) carry no
        # governing cite of their own — only the trailing history id — so they would lower the
        # SAME provisions the opening head's span already covers, but mis-attributed to the most
        # recent amending act (HE 139/2013: 26 phantom ops on 668/2013). We drop such a head only
        # when (a) it has NO governing cite (only history ids follow) AND (b) it is a continuation
        # (an earlier amendment-verb head shares its johtolause — no "seuraavasti:" between them).
        # An OPENING head whose sole cite is a history id is KEPT (existence anchor): a law named
        # by DATE, not a "(NUM/YEAR)" id ("kumotaan 3 päivänä joulukuuta 1895 annetun ulosottolain
        # … sellaisina kuin ne ovat … (389/73) …"), has no governing "(NUM/YEAR)" at all, and its
        # ops resolve to an EMPTY statute id on BOTH witnesses identically (both skip the history
        # id via _extract_statute_citation) so they still match — dropping it would strand them.
        if (
            _governing_cite_after(flat, head.end(), min(len(flat), head.end() + _HEAD_TO_CITE))
            is None
            and _is_continuation_head(flat, hstart, scan_lo)
        ):
            continue
        # The ambiguous "korvataan" head ("is reimbursed" in prose vs "is replaced" as a
        # directive) is admitted ONLY when the enactment formula corroborates it (else a body
        # cross-reference "… kustannukset korvataan (N/YEAR) …" lowers phantom ops on the
        # merely-referenced statute). The unambiguous heads need no corroboration.
        if head.group()[:4].lower() == "korv" and not _korvataan_head_is_directive(
            flat, hstart, cite.end()
        ):
            continue
        term = _TERMINATOR_RE.search(flat, hstart, hstart + bound)
        if term is None:
            continue
        # A terminator-less repeal ("kumotaan (id).") owns no "seuraavasti:"; if the nearest
        # one belongs to a LATER bill, re-bound the span to this directive's own sentence so
        # that bill's provision list is not mis-attributed to the repealed statute.
        end = _resolve_span_end(flat, cite.end(), term)
        # A genuine amendment directive lists provisions ("§") it touches; a stray
        # perustelut sentence with an amendment verb + citation does not. (A whole-law repeal
        # names no "§" and is dropped here; a single-§ repeal keeps its "§".) A WHOLE-ANNEX /
        # WHOLE-CHAPTER amendment ("… lain (N/YEAR) liite … seuraavasti:", "… uusi 4 a luku
        # seuraavasti:") lists no "§" yet is a genuine directive, so a nominative liite/luku
        # target (:data:`_ANNEX_CHAPTER_TARGET_RE`) is accepted as an equivalent marker — but
        # only on the no-clause FALLBACK (``aggressive``), so a §-listing corpus is untouched.
        # lawvm-regex: witness_only PDF-witness structural anchor (annex/chapter target); never reads XML.
        if _PROVISION_MARK_RE.search(flat, cite.end(), end) is None and not (
            aggressive and _ANNEX_CHAPTER_TARGET_RE.search(flat, cite.end(), end) is not None
        ):
            continue
        # No (hstart, end) dedup needed: finditer yields non-overlapping heads, so each span's
        # start is strictly increasing and unique (any two heads sharing a terminator still get
        # distinct starts; harmless same-target repeats de-dup downstream in the op-set diff).
        spans.append(flat[hstart:end])
    return spans


#: The candidate window handed to the LLM johtolause classifier — head + this many chars, enough
#: to see whether the candidate ENUMERATES provisions toward "seuraavasti:" (genuine) or reads as
#: explanatory perustelut prose. Must match what the tag cache keys on, so it is a fixed constant.
_LLM_CLASSIFY_WINDOW = 500

#: Safety cap on the head→"seuraavasti:" search for the LLM lane. The LLM gate (not a char count)
#: is the precision discriminator, so this is only a runaway guard: it is set well ABOVE the
#: largest real johtolause (~13.4k over the census) so a genuine mega-amendment is never truncated,
#: yet finite so a head that genuinely has NO terminator cannot grab an arbitrarily distant one.
_MAX_LLM_CLAUSE_CHARS = 60000


def extract_enacting_clause_spans_llm(
    reading_text: str,
    *,
    classify_fn: "Callable[[str], object]",
    max_clause_chars: int = _MAX_LLM_CLAUSE_CHARS,
    aggressive: bool = False,
) -> list[str]:
    """LLM-gated enacting-clause extraction: mechanical candidates, LLM johtolause gate, UNBOUNDED span.

    The mechanical :func:`extract_enacting_clause_spans` has no clean bound: small drops mega-bill
    johtolauses (~13k chars → whole-bill op_missing, 82% of op_missing over the 8435-HE census),
    large turns perustelut prose into false clauses (op_extra explosion). This variant removes the
    length decision. It enumerates the SAME candidate heads (amendment verb + statute citation +
    "§" before a "seuraavasti:") but replaces the tight char bound with an LLM CLASSIFICATION:
    ``classify_fn(window)`` returns a :class:`~lawvm.finland.he_johtolause_tagger.JohtolauseTag`
    (real use: the cache-through ``classify_candidate_cached`` bound to a store + local-LLM
    ``chat_fn``); only a genuine ``JOHTOLAUSE`` candidate is kept, and its span runs UNBOUNDED to
    its own terminator (up to a generous runaway cap). ``classify_fn`` is injected so the whole
    lane is hermetically testable with a scripted classifier — and the LLM only SEGMENTS here; the
    spans still flow through the deterministic ``_parse_one_clause`` and the ops are still
    EXACT-compared against the trusted XML, so the exactness invariant is untouched.
    """
    from lawvm.finland.he_johtolause_tagger import JohtolauseTag

    flat = _lakiehdotus_region(
        _flatten_reading_text(reading_text, aggressive=aggressive), aggressive=aggressive
    )
    spans: list[str] = []
    for head in _HE_HEAD_VERB_RE.finditer(flat):
        hstart = head.start()
        cite = _CITE_RE.search(flat, head.end(), min(len(flat), head.end() + _HEAD_TO_CITE))
        if cite is None:
            continue
        # Same ambiguous-"korvataan" structural gate as the mechanical lane: a body cross-
        # reference "… kustannukset korvataan (N/YEAR) …" must not be lowered as a phantom clause.
        if head.group()[:4].lower() == "korv" and not _korvataan_head_is_directive(
            flat, hstart, cite.end()
        ):
            continue
        # LLM gate (cheap, cached): reject perustelut prose before locating a terminator.
        tag = classify_fn(flat[hstart : hstart + _LLM_CLASSIFY_WINDOW])
        if tag is not JohtolauseTag.JOHTOLAUSE:
            continue
        term = _TERMINATOR_RE.search(flat, hstart, hstart + max_clause_chars)
        if term is None:
            continue
        # Terminator-less repeal guard (see extract_enacting_clause_spans): a foreign later
        # bill's terminator is not claimed for this repeal — re-bound to its own sentence.
        end = _resolve_span_end(flat, cite.end(), term)
        # A §-less WHOLE-ANNEX / WHOLE-CHAPTER target is admitted only on the fallback, mirroring
        # the mechanical lane (:func:`extract_enacting_clause_spans`).
        # lawvm-regex: witness_only PDF-witness structural anchor (annex/chapter target); never reads XML.
        if _PROVISION_MARK_RE.search(flat, cite.end(), end) is None and not (
            aggressive and _ANNEX_CHAPTER_TARGET_RE.search(flat, cite.end(), end) is not None
        ):
            continue
        # No (hstart, end) dedup set needed: finditer yields non-overlapping heads, so hstart —
        # and thus each span's start — is strictly increasing and unique.
        spans.append(flat[hstart:end])
    return spans


# --------------------------------------------------------------------------- #
# Flattened op model + diff (matched on statute/provision target + kind).      #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class HEFlatOp:
    """One proposed op flattened to its comparable ``(kind, target)`` shape.

    ``target_ref`` is the ``BranchProposedOp.target_provision_ref`` (statute id +
    provision, e.g. ``577/2005/9/2``), the key the op-diff pairs the two witnesses on.
    ``action`` is the lowered ``operation_kind`` (replace / insert / repeal / ...).
    ``relocation_dest`` is the DESTINATION ref of a relabel/move op (''; part of its locus, task #39).
    """

    action: str
    target_ref: str
    relocation_dest: str = ""

    @property
    def render(self) -> str:
        return f"{self.action} {self.target_ref}"


def partition_branch_ops(
    ops: Iterable[BranchProposedOp],
) -> tuple[tuple[HEFlatOp, ...], tuple[BranchProposedOp, ...]]:
    """Partition a ``BranchProposedOp`` iterable into (comparable flat ops, TARGETLESS drops).

    An op with an empty target reference (no statute citation resolved) cannot be matched
    op-to-op, so it is NOT a comparable ``HEFlatOp``. Instead of DISCARDING it (which would
    silently shrink a census denominator — the universal-census hole this feeds), the original
    ``BranchProposedOp`` is returned in the second tuple so a caller can inventory it as a typed
    terminal ``Unresolved`` (targetless) unit rather than dropping it. The first tuple is exactly
    what :func:`flatten_branch_ops` returns (kept, comparable ops); order is preserved on each side.
    """
    kept: list[HEFlatOp] = []
    targetless: list[BranchProposedOp] = []
    for op in ops:
        ref = op.target_provision_ref
        if not ref or ref.strip("/") == "":
            targetless.append(op)
            continue
        kept.append(
            HEFlatOp(
                action=op.operation_kind,
                target_ref=ref,
                relocation_dest=op.relocation_dest_ref,
            )
        )
    return tuple(kept), tuple(targetless)


def flatten_branch_ops(ops) -> tuple[HEFlatOp, ...]:
    """Flatten a ``BranchProposedOp`` iterable to comparable ``HEFlatOp``s.

    Ops with an empty target reference (no statute citation resolved) are dropped: a
    proposed op that names no structural target cannot be matched op-to-op (it surfaces
    on the trusted XML side as a target-resolution finding, not as a comparable op). A caller
    that must INVENTORY the drops (a universal census) uses :func:`partition_branch_ops` instead,
    which returns the dropped ops alongside the kept ones.
    """
    kept, _targetless = partition_branch_ops(ops)
    return kept


def _canon_ordinal_homograph_key(target_ref: str) -> str:
    """Fold the capital-``I``/digit-``1`` glyph HOMOGRAPH in a ``target_ref``'s ordinal tokens.

    An old-format born-digital HE text layer renders an arabic ordinal run of ``1`` digits
    ("11 luku", "11 §") with the capital-letter-I glyph ("II luku", "II §"), so one witness
    derives ``…/luku_11/…`` while the other derives ``…/luku_II/…`` for the SAME provision —
    spurious ``op_missing`` + ``op_extra`` DUALS of a single op (HE 233/1998 ``1062/1979/luku_11``
    ↔ ``luku_II``; HE 259/1996 ``180/1958/11`` ↔ ``180/1958/II``). This is a MATCHING-LAYER
    normalization ONLY: it rewrites the KEY the op-diff pairs on, never the emitted
    ``target_ref`` (which stays each witness's own derived text), and is applied IDENTICALLY to
    both witnesses — it never consults the other witness's value to pick a form.

    A ``/``-segment that is a pure capital-``I`` run — optionally after the ``luku_`` prefix —
    is folded to the same-length ``1`` run (``I``→``1``, ``II``→``11``, ``III``→``111``). This is
    the GLYPH reading (per-character ``I``≡``1``), not the Roman VALUE (``II``=2): the fold only
    ever CREATES a match when the OTHER witness independently derived the ``1``-run form, and a
    ``1``-run form only arises from an arabic ordinal — a genuine Roman-numbered unit arabicizes
    to its minimal value (Roman ``II`` → ``2``, never ``11``), so a ``11``↔``II`` disagreement is
    necessarily the glyph corruption while a ``2``↔``II`` disagreement stays distinct (precision:
    two genuinely-different ordinals are never merged). Sections/kohta are always arabic, so an
    ``II`` there is unambiguously the glyph ``11``. Roman-``V``/``X``/``L`` tokens are untouched.
    """
    out: list[str] = []
    for seg in target_ref.split("/"):
        prefix = ""
        body = seg
        if seg.startswith("luku_"):
            prefix, body = "luku_", seg[5:]
        if body and set(body) == {"I"}:  # pure capital-I run: I / II / III …
            out.append(prefix + "1" * len(body))
        else:
            out.append(seg)
    return "/".join(out)


class UnknownOperationActionError(ValueError):
    """An HE proposed-op ``action`` outside the CLOSED locus-family table (fail-closed, task #39).

    The locus-family table (:data:`_OPERATION_LOCUS_FAMILY`) is EXHAUSTIVE over the action vocabulary
    the HE lowering can emit. An action NOT in it is NEVER silently folded into the modification
    family (that was the review defect — a coarse ``{insert}/{else→mod}`` binary hid ``relabel`` in
    ``mod``); it raises so a new op verb is a VISIBLE, deliberate classification decision.
    """


#: The EXHAUSTIVE, CLOSED map from an HE proposed-op ``action`` to its LOCUS FAMILY. The live action
#: vocabulary is the image of ``he_branch_parser._VERB_TO_OPERATION_KIND`` — ``replace`` (M), ``repeal``
#: (K), ``insert`` (L), ``relabel`` (S), ``commencement`` (META) — extended with the wider set
#: ``he_branch_parser.BranchProposedOp.operation_kind`` documents it MAY carry (``text_replace`` /
#: ``move`` / ``expiry``) and the heading amend, so a future op verb is mapped by INTENT, not folded.
#: An action not present here FAILS CLOSED (:class:`UnknownOperationActionError`). Families:
#:
#:   * ``ins`` insertion-destination — CREATES new structure AT a destination distinct from any
#:     existing provision (``insert``);
#:   * ``mod`` existing-content / existence — modifies or removes the EXISTING provision's content in
#:     place; ``replace`` / ``repeal`` / ``text_replace`` at ONE provision MUST share this family so a
#:     genuine replace-vs-repeal-vs-text_replace conflict there still collides into a real
#:     ``WITHIN_SOURCE_CONTRADICTION``;
#:   * ``rel`` label / relocation — renames or relocates an existing provision; carries a DESTINATION
#:     (folded into the key), so it is a DIFFERENT locus than a content modification of the same
#:     source address (``relabel`` / ``move``);
#:   * ``tmp`` temporal — acts on the whole enactment's force in time, not a provision (``commencement``
#:     / ``expiry``);
#:   * ``hdg`` heading — amends a structural heading, not the provision body (``heading`` /
#:     ``heading_replace``).
_OPERATION_LOCUS_FAMILY: dict[str, str] = {
    "insert": "ins",
    "replace": "mod",
    "repeal": "mod",
    "text_replace": "mod",
    "relabel": "rel",
    "move": "rel",
    "commencement": "tmp",
    "expiry": "tmp",
    "heading": "hdg",
    "heading_replace": "hdg",
}

#: The marker appended to a fully-specified locus key per NON-modification family. A ``mod`` op keeps
#: the BARE canonical ``target_ref`` as its key (so a modification locus key — and every RX cell over a
#: modification — is byte-identical to the pre-#39 target-only key). ``~`` never appears in a
#: ``target_provision_ref`` (statute-id / chapter / section / momentti / kohta tokens are alphanumerics
#: + ``/`` + ``_``), so a marker cannot collide with a real segment, and the markers are pairwise
#: non-prefixing so :func:`split_locus_key` recovers the family unambiguously.
_LOCUS_FAMILY_MARKER: dict[str, str] = {
    "ins": "~insert-destination",
    "rel": "~relocation",
    "tmp": "~temporal",
    "hdg": "~heading",
}

#: Back-compat alias: the insertion-destination marker (kept for the census RX-report projection).
_INSERTION_DESTINATION_LOCUS_MARKER: str = _LOCUS_FAMILY_MARKER["ins"]


def operation_locus_family(action: str) -> str:
    """The LOCUS FAMILY an op ``action`` belongs to (:data:`_OPERATION_LOCUS_FAMILY`); fail-closed.

    Raises :class:`UnknownOperationActionError` for an action outside the closed table — an unmapped
    verb is a VISIBLE classification decision, never a silent modification.
    """
    try:
        return _OPERATION_LOCUS_FAMILY[action]
    except KeyError as exc:
        raise UnknownOperationActionError(
            f"HE op action {action!r} is not in the closed locus-family table "
            f"{sorted(_OPERATION_LOCUS_FAMILY)} — classify it explicitly (do not fold into 'mod')"
        ) from exc


def operation_locus_key(action: str, target_ref: str, *, relocation_dest: str = "") -> str:
    """The FULLY-SPECIFIED operation-locus key an op-occurrence is matched/grouped on .

    The finest fully-specified structural position the lowering produces on each side's OWN reading:
    the ``target_provision_ref`` (statute id + chapter + section + subsection/momentti + point/kohta,
    canonicalized through :func:`_canon_ordinal_homograph_key` for the capital-``I``/digit-``1``
    ordinal glyph homograph) PLUS the op's LOCUS FAMILY (:func:`operation_locus_family`) — and, for a
    ``rel`` (label/relocation) op that carries one, the relocation DESTINATION. So:

      * an INSERTION at a destination is a different locus than a MODIFICATION of the existing
        provision at the same textual address (the real HE 1/2023 §137 case: ``replace`` of 137/1 vs
        ``insert`` at 137/1);
      * a RELABEL/MOVE of an existing provision is a different locus than a content MODIFICATION of
        the same source address (the review defect: a ``relabel`` folded into ``mod`` FALSELY collided
        with a ``replace``), and two DISTINCT relocations of one source (different destinations) do
        not share a key, while two relocations to the SAME destination still collide.

    A ``mod`` (existing-content/existence) op's key is the BARE canonical ``target_ref`` —
    byte-identical to the pre-#39 target-only key — so every already-unique modification locus (and
    thus every RX cell over a modification) is unchanged, and a genuine replace-vs-repeal-vs-
    text_replace conflict at ONE provision still collides into a ``WITHIN_SOURCE_CONTRADICTION``.
    Applied IDENTICALLY to both witnesses, each computed from that side's own reading — it never
    consults the other side's value.
    """
    base = _canon_ordinal_homograph_key(target_ref)
    family = operation_locus_family(action)
    if family == "mod":
        return base
    marker = _LOCUS_FAMILY_MARKER[family]
    if family == "rel" and relocation_dest:
        return f"{base}{marker}:{_canon_ordinal_homograph_key(relocation_dest)}"
    return f"{base}{marker}"


@dataclass(frozen=True, slots=True, kw_only=True)
class LocusKeyParts:
    """Named parts of one fully-specified operation locus key."""

    structural_address: str
    family: str
    relocation_dest: str = ""


def split_locus_key(locus_key: str) -> LocusKeyParts:
    """Recover named locus parts from a full locus key.

    The inverse of :func:`operation_locus_key`'s serialization: the bare ``target_ref`` (structural
    address), the locus family (``ins`` / ``mod`` / ``rel`` / ``tmp`` / ``hdg``), and the relocation
    destination (``""`` unless a ``rel`` op carried one). A key with NO family marker is a ``mod``
    locus. Used by the census to report FULL, honest unit identity (structural address + family +
    marker) rather than cosmetically projecting a marked unit id back to the bare address.
    """
    for family, marker in _LOCUS_FAMILY_MARKER.items():
        idx = locus_key.find(marker)
        if idx != -1:
            address = locus_key[:idx]
            rest = locus_key[idx + len(marker):]
            dest = rest[1:] if rest.startswith(":") else ""
            return LocusKeyParts(
                structural_address=address,
                family=family,
                relocation_dest=dest,
            )
    return LocusKeyParts(structural_address=locus_key, family="mod")


#: artifact + params + ICU/shaping deps); this version is the interim bridge.
_PARSER_BEHAVIOR_VERSION = 1

#: Stable id of the SHARED clause parser BOTH witnesses (XML + PDF) flow through
#: (:func:`lawvm.finland.he_branch_parser._parse_one_clause`, via :func:`parse_he_branch`). It
#: qualifies a payload ``ReferenceExact`` as reference-EQUIVALENT-UNDER-THIS-PARSER, NOT proven
#: operation-correct: reading both witnesses through one clause grammar cannot convict that
#: grammar. Fully-qualified NAME + a behavior version (``@bN``): a genuine parser SWAP (rename)
#: OR a behavior bump both re-key the claim; inert refactors do not.
PARSER_ID = f"lawvm.finland.he_branch_parser._parse_one_clause@b{_PARSER_BEHAVIOR_VERSION}"

#: A bill-TITLE head word ("Laki …" / "Laiksi …" / "Laeiksi …"): the case-sensitive
#: NOMINATIVE heading word that opens every numbered bill. Kept as spaced string literals
#: (not a regex) — the same flat-census discipline as :data:`_ENACTMENT_FORMULA` /
#: :data:`_LAKIEHDOTUS_HEADING` (FW-07: no new semantic-plane raw ``re.compile``). Capital
#: "L" is load-bearing: a mid-sentence inflected "…tätä lakia…" or a compound "…rikoslaki…"
#: uses a lowercase "l", so it is not a bill title.
_BILL_TITLE_HEADS = (" Laki ", " Laiksi ", " Laeiksi ")

#: An amend-bill title's TAIL ("Laki <act>:n muuttamisesta" / "… kumoamisesta"). Matched by
#: ``str.find`` (no regex); the title HEAD word must sit within :data:`_TITLE_HEAD_REACH`
#: chars before it. This is the GENUINE-second-bill signature the benign
#: :data:`_PDF_OUT_OF_SCOPE_STATUTE` gate requires — a coherent op block alone (or a
#: consequential repeal) does NOT qualify.
_BILL_TITLE_TAILS = ("muuttamisesta", "kumoamisesta", "muutoksesta")

#: Max chars from a bill-title HEAD word to its amend TAIL (the amended act's name spans the
#: gap; budgeted wide for long EU-implementation act names).
_TITLE_HEAD_REACH = 240

#: Max distance from a bill TITLE's amend tail to the "(N/YEAR)" citation of the act it
#: amends (the title is followed by the enactment formula + verb head + long act name +
#: cite). Mirrors :data:`_HEAD_TO_CITE`'s budget with margin for the intervening formula.
_TITLE_TO_CITE = 500

#: The consequential-repeal formula that opens a commencement clause's repeal ("Tällä lailla
#: kumotaan …", lowercased for a case-insensitive ``str.find`` — the same discipline as
#: :data:`_ENACTMENT_FORMULA`). "By this act is repealed", categorically distinct from a
#: johtolause repeal head ("kumotaan <act> (N/YEAR) … seuraavasti:").
_CONSEQUENTIAL_REPEAL_MARK = "lailla kumotaan"

#: How far BEFORE an outside-act "(N/YEAR)" citation the consequential-repeal formula may sit
#: ("Tällä lailla kumotaan 19 päivänä toukokuuta 1961 annetun vesilain (264/1961) …" ≈ 60
#: chars). Bounded so an unrelated earlier repeal formula is not swept in.
_CONSEQUENTIAL_REPEAL_REACH = 160

#: Amendment-history / cross-reference tails that END a repeal enumeration ("… 10 §, sellaisena
#: kuin se on laissa 467/1987." / "… 105 §, niistä 9 luku siihen myöhemmin tehtyine
#: muutoksineen"). The enumeration of NAMED provisions stops BEFORE these, so a repealed
#: provision's amendment-history YEAR ("467/1987" → 467, 1987) never enters the named-token set.
#: ", sellaise" covers both "sellaisena" (sg.) and "sellaisina" (pl.).
_CONSEQUENTIAL_REPEAL_TAILS = (", sellaise", ", niistä")

#: Max chars a repeal enumeration may run past its "(sid)" citation before a terminator caps the
#: scan — a backstop when no next-citation "(", sentence "."/";", or history tail is nearby.
_CONSEQUENTIAL_REPEAL_ENUM_CAP = 300

def _statute_id_of(target_ref: str) -> str:
    """Reduce a ``target_provision_ref`` to its statute id ("1707/1995/9/2" → "1707/1995").

    A bare / malformed ref with fewer than two path parts yields "" (never a statute).
    Uses ``str.split`` (no regex) so the semantic-plane regex census stays flat.
    """
    parts = [p for p in target_ref.split("/") if p]
    if len(parts) < 2:
        return ""
    return f"{parts[0]}/{parts[1]}"


def _titled_bill_statute_ids(flat: str) -> set[str]:
    """Statute ids GOVERNED BY A REAL BILL TITLE in the lakiehdotus reading text.

    A genuine second bill is introduced by a nominative bill TITLE — a heading word
    (:data:`_BILL_TITLE_HEADS`) + the amended act's name + an amend TAIL
    (:data:`_BILL_TITLE_TAILS`), e.g. "Laki … annetun lain muuttamisesta". The amended act's
    ``(N/YEAR)`` citation sits in the johtolause that FOLLOWS the title (past the enactment
    formula + verb head); we map each title tail to the FIRST citation within
    :data:`_TITLE_TO_CITE` chars after it — that bill's own act — and return the resolved
    statute-id set. A citation that is NOT the first one after a title (a consequential repeal
    buried in a voimaantulo clause, a body cross-reference) never enters this set, so it
    cannot be force-benigned as a second bill. All matching is ``str.find`` on the flat
    reading text (no semantic-plane regex); purely PDF-structural, never reads the XML op-set.
    """
    ids: set[str] = set()
    # Pad so a title head word flush at offset 0 still carries its leading-space form.
    padded = " " + flat
    for tail in _BILL_TITLE_TAILS:
        pos = padded.find(tail)
        while pos >= 0:
            window = padded[max(0, pos - _TITLE_HEAD_REACH):pos]
            # Nearest title HEAD word before the tail, and — the discriminator against
            # perustelut prose (a stray "Laki …" and a later "…muuttamisesta" in separate
            # sentences) — NO sentence/clause break ('.'/':' ) between the head and the tail.
            hi = max(window.rfind(h) for h in _BILL_TITLE_HEADS)
            if hi >= 0 and "." not in window[hi:] and ":" not in window[hi:]:
                real = pos - 1  # un-pad back to a ``flat`` offset for the cite search
                # lawvm-regex: witness_only PDF-witness cite anchor after a bill title; never reads XML.
                cite = _CITE_RE.search(flat, real, min(len(flat), real + _TITLE_TO_CITE))
                if cite is not None:
                    ids.add(_statute_id_of_cite(cite.group()))
            pos = padded.find(tail, pos + 1)
    ids.discard("")
    return ids


def _scan_repeal_provision_tokens(span: str) -> "tuple[bool, set[str]]":
    """``(has_provision_marker, {section tokens})`` parsed from a repeal enumeration.

    A section token is a provision number with an OPTIONAL single-letter suffix ("24 a" /
    "24a" → "24a"; "10" → "10") — the same shape :func:`_op_provision_section_token` reduces an
    op ``target_ref`` to, so the two compare directly. A bare numeric range ("15-19") expands to
    every integer in the interval (a repeal span retires each). ``has_provision_marker`` is True
    iff the span carries a "§" or a chapter word ("luku"/"luvun"); False means a WHOLE-ACT repeal
    (no provision enumerated — "kumotaan … laki (sid);"). Pure ``str`` scanning (no regex);
    reads only the PDF clause text, never a resolved label.
    """
    low = span.lower()
    has_marker = "§" in span or "luku" in low or "luvun" in low
    tokens: set[str] = set()
    i, length = 0, len(span)
    while i < length:
        if not span[i].isdigit():
            i += 1
            continue
        j = i
        while j < length and span[j].isdigit():
            j += 1
        num = span[i:j]
        # A single-letter suffix ("24 a" / "24a" → "24a"), a LONE letter only (so "104 ja 105"
        # never fuses the "ja" conjunction into "104j").
        k = j
        while k < length and span[k] == " ":
            k += 1
        suffix = ""
        if k < length and span[k].isalpha() and (k + 1 >= length or not span[k + 1].isalpha()):
            suffix = span[k].lower()
        tokens.add(num + suffix)
        # A numeric range ("15-19" / "15–19" / "15 - 19") → fill the interval.
        k = j
        while k < length and span[k] == " ":
            k += 1
        if k < length and span[k] in "-–—":
            k += 1
            while k < length and span[k] == " ":
                k += 1
            m = k
            while m < length and span[m].isdigit():
                m += 1
            if m > k:
                lo_n, hi_n = int(num), int(span[k:m])
                if 0 < hi_n - lo_n <= 200:
                    for v in range(lo_n, hi_n + 1):
                        tokens.add(str(v))
        i = j
    return has_marker, tokens


def _op_provision_section_token(target_ref: str) -> str:
    """The SECTION identity token of an op ``target_ref`` ("264/1961/luku_17/10" → "10").

    Reduces the provision path (everything after the statute id) to the single section token a
    consequential-repeal clause NAMES: the section within a chapter ("luku_17/10" → "10"), a
    bare chapter repeal ("luku_9" → "9"), a plain section (momentti dropped — "24a/2" → "24a",
    "125/2" → "125"). A statute-level op (no provision path) yields "". Normalized (lowercased,
    spaces stripped) to match :func:`_scan_repeal_provision_tokens`. ``str.split`` only (no regex).
    """
    path = [p for p in target_ref.split("/") if p][2:]
    if not path:
        return ""
    head = path[0]
    if head.startswith("luku_"):
        chapter = head[len("luku_"):]
        section = path[1] if len(path) >= 2 else chapter
    else:
        section = head
    return section.replace(" ", "").lower()


def _consequential_repeal_named_provisions(
    flat: str, sid: str
) -> "tuple[bool, frozenset[str]] | None":
    """The provisions of ``sid`` a COMMENCEMENT clause repeals — PER-provision (metric integrity).

    Returns ``None`` when ``flat`` carries no consequential-repeal of ``sid`` at all. Otherwise
    ``(whole_act, tokens)``:

    * ``whole_act=True`` — the clause repeals the WHOLE act ("Tällä lailla kumotaan … laki
      (sid);", no "§"/chapter enumerated); EVERY op on ``sid`` is a genuine consequential effect.
      ``tokens`` is empty.
    * ``whole_act=False`` — the clause NAMES specific provisions ("… (sid) 17 luvun 10 §.");
      ``tokens`` is the set of named section tokens. ONLY an op whose section token is in this set
      is the named repeal; any OTHER op on ``sid`` is a phantom (a sibling bill's provision
      mis-attributed onto ``sid`` by a span-boundary slip — HE 300/2022's ``(812/2000) 24 ja 24 a
      §`` cloned onto ``785/1992``) and MUST stay ``op_extra_in_pdf``. A statute-granular mask
      would silently absolve it; benigning at PROVISION granularity surfaces it.

    The signature is the formula (:data:`_CONSEQUENTIAL_REPEAL_MARK`) within
    :data:`_CONSEQUENTIAL_REPEAL_REACH` chars BEFORE a ``(sid)`` citation. The enumeration is read
    from AFTER that citation up to the FIRST of: the next citation's "(", a sentence terminator
    ("."/";"), an amendment-history tail (:data:`_CONSEQUENTIAL_REPEAL_TAILS`), or
    :data:`_CONSEQUENTIAL_REPEAL_ENUM_CAP` chars — so a following statute's provisions ("… (785/
    1992) 11 § ja … (812/2000) 24 ja 24 a §") never bleed into ``sid``'s token set. All ``str``
    scanning (no regex); purely PDF-structural, never reads the XML op-set or a resolved label.
    """
    needle = f"({sid})"
    low = flat.lower()
    pos = flat.find(needle)
    found = False
    whole_act = False
    tokens: set[str] = set()
    while pos >= 0:
        lo = max(0, pos - _CONSEQUENTIAL_REPEAL_REACH)
        if _CONSEQUENTIAL_REPEAL_MARK in low[lo:pos]:
            found = True
            start = pos + len(needle)
            end = min(len(flat), start + _CONSEQUENTIAL_REPEAL_ENUM_CAP)
            # The next statute citation opens with "(" (a repeal enumeration itself carries no
            # parens); bounding there keeps a FOLLOWING act's provisions out of ``sid``'s set.
            cut = flat.find("(", start, end)
            if cut >= 0:
                end = cut
            for term in (".", ";"):
                t = flat.find(term, start, end)
                if t >= 0:
                    end = t
            for tail in _CONSEQUENTIAL_REPEAL_TAILS:
                t = flat.find(tail, start, end)
                if t >= 0:
                    end = t
            has_marker, span_tokens = _scan_repeal_provision_tokens(flat[start:end])
            if has_marker:
                tokens |= span_tokens
            else:
                whole_act = True
        pos = flat.find(needle, pos + 1)
    if not found:
        return None
    return whole_act, frozenset(tokens)


_PDF_SECTION_HEADER_RE = compile_classifier_regex(
    r"(\d{1,4}\s{0,3}[a-zä]?)\s{0,3}§(?!\s{0,2}:)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_section_header",
    enable_prefilter=True,
)

#: Leading "N §" address header stripped from a payload so the comparison is over prose.
_LEADING_SECTION_HEADER_RE = compile_classifier_regex(
    r"^\s{0,4}\d{1,4}\s{0,3}[a-zä]?\s{0,3}§\s*",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.leading_section_header",
    enable_prefilter=False,
)

#: A section body's trailer boundary: a bill/appendix/rinnakkaistekstit heading or the ENACTING
#: FURNITURE that follows a bill's last provision.  The last section of a bill otherwise runs to
#: the next "N §" (or EOF) and swallows the parallel-texts / appendix / signature block that the
#: trusted XML section body never carries — a spurious payload_mismatch.  We bound each PDF
#: section body at the FIRST such marker: the signature block ("Tasavallan Presidentti <NAME>",
#: case-sensitive "Presidentti" so a body's own "…tasavallan presidentin asetuksella" is
#: untouched), the next-law title heading ("2. Laki …", case-sensitive "Laki" so a mid-sentence
#: "…2. laki…" is untouched), and a chapter heading ("10 luku …", nominative "luku" only so an
#: inflected "…5 luvun…" cross-reference is untouched).  The commencement clause is handled
#: separately by :data:`_PDF_BODY_VOIMAANTULO_RE` (a genuine voimaantulo §-body STARTS with it).
#: Flat/bounded quantifiers; case scoped with ``(?-i:…)`` (FW-07).
#:
#: A dash-run divider ("———"/"— — — —") is NOT a terminator here: it is split out into
#: :data:`_PDF_BODY_DIVIDER_RE` and disambiguated per-run by :func:`_pdf_divider_is_omission`,
#: because a run has two roles — a MID-body OMISSION divider (the XML elides it and KEEPS the
#: text on both sides) vs an END divider (the XML drops everything after it).  Folding the run
#: in with the genuine terminators truncated a role-(a) omission body at its FIRST dash.
_PDF_BODY_TRAILER_RE = compile_classifier_regex(
    r"(?:\bRinnakkaistekstit\b"
    r"|\bLiitteet?\b"
    r"|\bVoimassa\s+oleva\s+laki\b"
    r"|\bEhdotus\b"
    r"|(?-i:Tasavallan\s+Presidentti)"
    r"|(?-i:\b\d{1,2}\.\s{0,3}Laki\b)"
    r"|\b\d{1,3}\s{0,3}luku\b)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_body_trailer",
    enable_prefilter=True,
)

#: An entry-into-force / omission divider run.  The first alternative matches a CONTIGUOUS run
#: ("———"/"—————"); the second the SPACED run ("— — — —") the text layer emits when a centered
#: divider's glyphs are laid out with intervening spaces.  Requiring at least THREE dashes is
#: conservative: a single in-sentence em-dash ("sana — toinen") or a two-dash pair never fires —
#: only a genuine divider run does.  Flat/bounded quantifiers (FW-07).
_PDF_BODY_DIVIDER_RE = compile_classifier_regex(
    r"(?:[—–\-]{3,}|[—–\-](?:\s[—–\-]){2,40})",
    classifier_id="fi.he_proposed_effect_reading.pdf_body_divider",
    enable_prefilter=True,
)

#: Collapse a whitespace run to a single space when re-joining elided body segments.
_WS_RUN_RE = compile_classifier_regex(
    r"\s+",
    classifier_id="fi.he_proposed_effect_reading.ws_run",
    enable_prefilter=False,
)

#: Per-divider role classifier support.  An OMISSION divider is followed by RETAINED provision
#: text (a "N)" kohta marker or a prose sentence); an END divider is followed by the commencement
#: clause, only page furniture, or nothing.  Flat/bounded quantifiers (FW-07).
_PDF_DIVIDER_LEAD_RE = compile_classifier_regex(
    r"^[—–\-\s]+",
    classifier_id="fi.he_proposed_effect_reading.pdf_divider_lead",
    enable_prefilter=False,
)
_PDF_DIVIDER_PAGENUM_RE = compile_classifier_regex(
    r"^\d{1,3}(?:\s|$)",
    classifier_id="fi.he_proposed_effect_reading.pdf_divider_pagenum",
    enable_prefilter=True,
)
#: The commencement-clause head that, when it FOLLOWS a divider run, marks the run an END
#: divider (see :func:`_pdf_divider_is_omission`). Kept in lock-step with the two heads of
#: :data:`_PDF_BODY_VOIMAANTULO_RE` (the direct "Tämä laki tulee voimaan …" and the deferred
#: "Tämän lain voimaantulosta säädetään …" forms) — an older HE prints the deferred form after
#: a dash divider ("… 9 §:ssä. — — — ——— Tämän lain voimaantulosta säädetään valtioneuvoston
#: asetuksella."), which the direct-form-only head mis-read as retained prose (an OMISSION
#: divider), so the commencement clause was kept as body text (HE 80/2008). Anchorless (used with
#: ``.match`` on the post-divider remainder). Flat/bounded quantifiers (FW-07).
_PDF_COMMENCEMENT_HEAD_RE = compile_classifier_regex(
    r"(?:Tämä\s+(?:laki|asetus)\s+tulee\s+voimaan"
    r"|Tämän\s+(?:lain|asetuksen)\s+voimaantulosta\s+säädetään)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_commencement_head",
    enable_prefilter=True,
)
_PDF_KOHTA_MARKER_RE = compile_classifier_regex(
    r"\d{1,2}\s{0,2}\)",
    classifier_id="fi.he_proposed_effect_reading.pdf_kohta_marker",
    enable_prefilter=True,
)


def _pdf_divider_is_omission(after: str) -> bool:
    """True iff a dash-run is a MID-body OMISSION divider (elide + keep reading), else END (trim).

    Decided PURELY from the PDF text that FOLLOWS the run up to the next genuine terminator — the
    XML body / answer key is NEVER consulted, so the rule holds on novel PDFs (phase 5).  A
    POSITIVE continuation signal (a "N)" kohta marker or a retained prose sentence) => omission;
    the commencement clause ("Tämä laki tulee voimaan …"), only page furniture, or nothing => END.
    Precision-first / ASYMMETRIC risk: a false ELIDE over-captures the next section (a regression),
    a false TRIM only misses a recovery — so the omission verdict requires the positive signal.
    """
    s = _PDF_DIVIDER_LEAD_RE.sub("", after)  # skip any further dash glyphs / spaces
    m = _PDF_DIVIDER_PAGENUM_RE.match(s)  # skip a lone page number (never a "N)" kohta marker)
    if m:
        s = _PDF_DIVIDER_LEAD_RE.sub("", s[m.end():])
    if not s:
        return False  # nothing retained before the terminator -> END divider
    if _PDF_COMMENCEMENT_HEAD_RE.match(s):
        return False  # commencement clause follows -> END divider
    if _PDF_KOHTA_MARKER_RE.match(s):
        return True  # a retained "N)" kohta -> OMISSION divider
    return s[0].isalpha()  # a retained prose sentence -> OMISSION divider

#: The commencement clause appended after a bill's last substantive provision (the XML keeps it
#: as a SEPARATE unnumbered section, so the PDF's last numbered §-body over-captures it → a
#: spurious payload_mismatch).  TWO boilerplate heads are recognized, both trimmed ONLY when they
#: follow a sentence-ending period (the substantive provision's own final "."), via the fixed-
#: width look-behind — a genuine voimaantulo §-body (a §-body that IS the commencement clause) is
#: NOT preceded by an in-body period and is left whole, so this never truncates a real
#: commencement provision:
#:   (a) the direct form "Tämä laki tulee voimaan …" (and the DECREE form "Tämä asetus tulee
#:       voimaan …", so a recovered draft-decree §-body — see :func:`_asetusluonnos_region` —
#:       sheds its tail exactly as a law body does; a law body never contains "Tämä asetus …");
#:   (b) the DEFERRED-commencement form "Tämän lain voimaantulosta säädetään …" (…valtioneuvoston
#:       asetuksella / …erikseen lailla), which older/framework HEs use INSTEAD of a dated
#:       "tulee voimaan" line — the period guard slipped it (HE 80/2008, 88/2008, 19/2014), and
#:       the decree variant "Tämän asetuksen voimaantulosta säädetään …" is accepted symmetrically.
#: Both heads are commencement BOILERPLATE (never substantive body prose), so trimming from the
#: head onward removes the whole over-captured commencement section.  Flat/bounded quantifiers
#: (FW-07): fixed-width look-behind, an alternation of two fixed-token heads.
_PDF_BODY_VOIMAANTULO_RE = compile_classifier_regex(
    r"(?<=\.)\s{0,3}(?:Tämä\s+(?:laki|asetus)\s+tulee\s+voimaan"
    r"|Tämän\s+(?:lain|asetuksen)\s+voimaantulosta\s+säädetään)",
    re.IGNORECASE,
    classifier_id="fi.he_proposed_effect_reading.pdf_body_voimaantulo",
    enable_prefilter=True,
)

#: A lone page number the text layer appends at the very END of a body ("…tulosta. 40"). It is
#: stripped only when it is BOTH end-anchored AND preceded by the provision's own sentence-
#: ending period — a genuine provision does not end "<sentence>. <bare integer>", whereas a
#: real trailing figure sits BEFORE its period ("…enintään 40."), so the period+end anchoring
#: leaves genuine content untouched.  Fixed-width look-behind, flat quantifiers (FW-07).
_PDF_BODY_TRAILING_PAGENUM_RE = compile_classifier_regex(
    r"(?<=\.)\s{1,3}\d{1,3}\s{0,3}$",
    classifier_id="fi.he_proposed_effect_reading.pdf_body_trailing_pagenum",
    enable_prefilter=False,
)

#: A NEXT-provision start whose section NUMBER the geom read DROPPED, leaving a bare "§" head.
#: A section heading is "N §  <Title>" ("5 § Vakuutuksenantaja"); when the two-column reprint /
#: page break strands the "5" the text layer emits a BARE "§ Vakuutuksenantaja …" — a provision
#: start with no number. :data:`_PDF_SECTION_HEADER_RE` requires a digit before "§", so it does
#: NOT see this head, and the CURRENT section's body over-runs it, absorbing the entire next
#: provision (HE 91/1998 op 585/1986/3: the XML §3 body is 388 chars, but the PDF body ran on
#: through "§ Vakuutuksenantaja …" to swallow the whole §5 block, 1815 chars — a spurious
#: payload_mismatch). We bound the body at this bare-"§" head.
#:
#: PRECISION / ASYMMETRIC (a false trim that cuts real content is a REGRESSION, forbidden): the
#: head is admitted ONLY as a SENTENCE-ending period + whitespace + "§" + whitespace + a CAPITAL
#: letter (the start of a provision otsikko). A genuine in-body "§" cross-reference is never this
#: shape — it carries its section NUMBER immediately BEFORE the "§" ("4 §:n 2 momentissa",
#: "15 luvun 14 §:ssä") and a case-inflection ":" AFTER it, so the fixed-width look-behind (which
#: demands a "." immediately before the leading space run, i.e. NOT a digit) and the required
#: post-"§" Capital (never a ":") both reject it. When the shape does not hold the body is left
#: whole (an under-trim → a still-typed divergence, never a content cut). Flat/bounded (FW-07).
_PDF_BARE_SECTION_HEAD_RE = compile_classifier_regex(
    r"(?<=\.)\s{1,3}§\s{1,3}[A-ZÅÄÖ]",
    classifier_id="fi.he_proposed_effect_reading.pdf_bare_section_head",
    enable_prefilter=True,
)

#: A section's TITLE heading (otsikko) sits in reading order just BEFORE that section's "N §"
#: number, so when a body runs up to the FOLLOWING "N §" header it over-captures the next
#: section's title ("…1 luvun 1 §:ssä. Poliisimiehen virka-asemaan liittyvät säännökset" —
#: the trailing phrase is the NEXT section's heading; "…virkamieslaissa. Erinäiset säännökset").
#: The current boundary stops at the next "N §" NUMBER, but the title precedes that number, so
#: the boundary is too LATE. The XML section body never carries the next title, so it is a
#: spurious payload_mismatch. A section otsikko is a SHORT, Capitalized noun phrase (often
#: ending "…säännökset", "Voimaantulo", "Määritelmät", "Soveltamisala") that — unlike genuine
#: body prose — carries NO sentence-ending period; we trim it off the body's tail, keeping the
#: body's own final sentence (through its last period) INTACT. Below are the precision bounds:
#: only a short, few-word, punctuation-free, digit-free Capitalized trailing phrase is treated
#: as a title. Anything else leaves the body slightly under-trimmed (a typed divergence) rather
#: than risk CUTTING real content — a title is short/Capitalized/§-adjacent, body prose is not.
_SECTION_TITLE_MAX_CHARS = 64
_SECTION_TITLE_MAX_WORDS = 8


def _looks_like_section_title(tail: str) -> bool:
    """True iff ``tail`` is a short Capitalized section-title heading (no sentence period).

    A section otsikko is a brief Capitalized noun phrase ("Erinäiset säännökset",
    "Voimaantulo", "Määritelmät") carrying NO sentence-ending period, ":" list-intro, ";",
    "§" marker, or digit — the discriminators that separate it from a genuine trailing body
    SENTENCE (which ends in a period) or a provision cross-reference. Pure bounded ``str``
    scan (no regex) so the semantic-plane regex census stays flat (the same discipline as
    :func:`_statute_id_of` / :func:`_resolve_span_end`). Precision-first: a phrase failing
    ANY test is NOT trimmed, leaving the body under-trimmed rather than cutting real content.
    """
    if not tail or len(tail) > _SECTION_TITLE_MAX_CHARS:
        return False
    if not tail[0].isupper():
        return False
    for ch in tail:
        if ch in ".:;§" or ch.isdigit():
            return False
    return len(tail.split()) <= _SECTION_TITLE_MAX_WORDS


#: A chapter (luku) heading over-capture. In reading order a "N [a] luku <Title>" chapter head
#: sits between the previous chapter's last §-body and the new chapter's first "N §" section, so
#: a body that ran up to that next "N §" header swallows the intervening chapter heading (HE
#: 118/2007 "…vaatimukset. 5 a luku Sähkölaitteiden … yhteensopivuus"; HE 218/2013 "…tilanteisiin.
#: 3 a luku Huleveden … hoitaminen"; HE 210/2020 "…soveltaen. 5 a luku Jäsenvaltioiden …"). Unlike
#: a §-title, a chapter head CARRIES A DIGIT (its chapter number), so :func:`_looks_like_section_
#: title` rejects it — hence a dedicated recognizer. The XML §-body never carries the next
#: chapter's heading, so it is a spurious payload_mismatch.
_CHAPTER_HEADING_MAX_CHARS = 80
_CHAPTER_HEADING_MAX_TITLE_WORDS = 10


def _looks_like_chapter_heading(tail: str) -> bool:
    """True iff ``tail`` is a "N [a] luku <Title>" chapter heading (precision-first).

    Shape: a 1–3 digit chapter number, an OPTIONAL single lowercase letter suffix ("3 a"), the
    bare nominative keyword "luku", then a short Capitalized, DIGIT-FREE, punctuation-free title
    ("Huleveden viemäröinnin järjestäminen ja hoitaminen"). Pure bounded ``str`` scan (no regex),
    the same discipline as :func:`_looks_like_section_title`. This is asymmetric / precision-first:
    only a heading matches — a genuine trailing cross-reference uses an INFLECTED, lowercase form
    ("… säädetään 5 luvussa.") and is left whole, so real body prose is never cut. The nominative
    "luku" + immediately-following Capitalized title is the heading signature. A tail failing ANY
    test is NOT trimmed (an under-trim leaves a typed divergence, never a content cut).
    """
    if not tail or len(tail) > _CHAPTER_HEADING_MAX_CHARS:
        return False
    parts = tail.split()
    if len(parts) < 3:  # need <number> "luku" <title-word …>
        return False
    if not parts[0].isdigit() or len(parts[0]) > 3:
        return False
    idx = 1
    if len(parts[idx]) == 1 and parts[idx].isalpha() and parts[idx].islower():
        idx += 1  # optional single-letter chapter suffix ("3 a luku")
    if idx >= len(parts) or parts[idx] != "luku":
        return False
    title = parts[idx + 1 :]
    if not title or not title[0][:1].isupper():
        return False
    if len(title) > _CHAPTER_HEADING_MAX_TITLE_WORDS:
        return False
    for word in title:  # a genuine chapter title carries no digit / clause punctuation
        for ch in word:
            if ch in ".:;§" or ch.isdigit():
                return False
    return True


#: Payload-body containers whose <section> children are proposed statute text.
_PAYLOAD_WRAPPER_NAME = "statuteProvisionsWrapper"

_PAYLOAD_CANON_TRIM = 80


def _section_label_of(target_ref: str) -> str:
    """Reduce a ``target_provision_ref`` to its section label ("577/2005/9/2" → "9").

    Sub-section / item ops share their section's proposed body, so the momentti / kohta
    tail is dropped; a bare statute-level ref ("577/2005") yields "".
    """
    parts = [p for p in target_ref.split("/") if p]
    # parts: [num, year, section, momentti?, kohta?] — the section is index 2.
    if len(parts) < 3:
        return ""
    sec = parts[2]
    if sec.startswith("luku_"):
        return ""
    return sec


def _normalize_section_label(raw: str) -> str:
    """Canonicalize a section label token ("12 a" → "12a", "7" → "7")."""
    return re.sub(r"\s+", "", raw or "").lower()


def _governing_amendment_statute_id(text: str) -> str:
    """Statute id AMENDED by the enacting clause in ``text`` ("609/1986"), else "".

    The amended act is the citation "(N/YEAR)" governed by an amendment-verb head
    ("muutetaan … lain (609/1986) 17 § … seuraavasti:") — NOT merely the first citation in
    the text, because a NEW-law bill ("… säädetään:") carries no amended act yet its section
    bodies cross-reference other laws ("… yhdenvertaisuuslain ja tasa-arvolain (609/1986)"),
    whose citation would otherwise mis-scope that new law's sections onto an unrelated statute.
    We take the FIRST amendment-head-governed citation followed by a "§" provision marker — the
    same gate :func:`_enacting_clause_regions` uses on the PDF side, so both witnesses resolve a
    bill's scope identically. A johtolause precedes its section bodies in document order, so this
    first gated head+cite is the genuine amended act; a new-law bill (no amendment head) yields "".
    """
    for h in _HE_HEAD_VERB_RE.finditer(text):
        cite = _CITE_RE.search(text, h.end(), min(len(text), h.end() + _HEAD_TO_CITE))
        if cite is None:
            continue
        if _PROVISION_MARK_RE.search(text, cite.end(), min(len(text), cite.end() + _MAX_CLAUSE_CHARS)):
            return _statute_id_of_cite(cite.group())
    return ""


def _wrapper_statute_id(wrapper) -> str:
    """Governing statute id of a ``statuteProvisionsWrapper``'s bill ("609/1986"), else "".

    A wrapper sits inside its bill's ``hcontainer name="bill"`` (or, defensively, its direct
    parent). Its bill scope is the act AMENDED by the bill's enacting clause
    (:func:`_governing_amendment_statute_id`) — the same governing-citation the parser resolves
    each op's ``target_statute_id`` from. Scoping the section bodies to this id keeps an omnibus
    HE's cross-bill "N §" reuse from first-wins collapsing (bill A "17 §" vs bill B "17 §"). A
    new-law bill / unresolvable scope → "" (the op payload is then deferred, precision-first,
    never paired to a wrong bill's body).
    """
    node = wrapper
    while node is not None and node.attrib.get("name") != "bill":
        node = node.getparent()
    scope = node if node is not None else wrapper.getparent()
    if scope is None:
        return ""
    return _governing_amendment_statute_id(_element_text(scope))


def _xml_proposed_bodies(xml_bytes: bytes) -> dict[tuple[str, str], str]:
    """Map (statute-id, section label) → proposed body text from the HE bill wrappers.

    Each ``statuteProvisionsWrapper``'s section bodies are scoped to their bill's governing
    statute id (:func:`_wrapper_statute_id`) so an omnibus HE that reuses a section number
    across bills keeps the two bodies DISTINCT — a bare-label key first-wins-collapsed them,
    so an op matched to bill A's ``.../17`` was compared against bill B's ``17 §`` body. A
    wrapper whose bill scope is unresolvable ("") is skipped (its ops defer, precision-first).
    First-wins within a single ``(statute, label)`` scope. Legacy enactment sections indexed.
    """
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError:
        return {}
    out: dict[tuple[str, str], str] = {}
    for el in root.iter():
        if el.attrib.get("name") != _PAYLOAD_WRAPPER_NAME:
            continue
        sid = _wrapper_statute_id(el)
        if not sid:
            continue
        for sec in el:
            tag = sec.tag
            lname = tag.rsplit("}", 1)[-1] if isinstance(tag, str) and "}" in tag else tag
            if lname != "section":
                continue
            text = _element_text(sec)
            hm = _PDF_SECTION_HEADER_RE.match(text)
            if hm is None:
                continue
            label = _normalize_section_label(hm.group(1))
            key = (sid, label)
            if label and key not in out:
                out[key] = _LEADING_SECTION_HEADER_RE.sub("", text, count=1).strip()
    return out


def _statute_id_of_cite(cite_text: str) -> str:
    """Reduce a parenthesised statute citation ("(609/1986)") to its id ("609/1986").

    The id string is the SAME shape as :func:`_statute_id_of`'s output and the parser's
    ``target_statute_id`` (num/year), so a body keyed on a clause's governing citation and
    an op keyed on its ``target_provision_ref`` land in the same bill scope. ``str.strip``
    (no regex) keeps the semantic-plane regex census flat.
    """
    return cite_text.strip("()")


def _enacting_clause_regions(flat: str) -> list[tuple[int, int]]:
    """Absolute [head-start, terminator-end] spans of every GENUINE enacting clause.

    A genuine clause carries the amendment-verb head + statute citation "(N/YEAR)" + "§"
    before its "... seuraavasti:" terminator (the same anchors extract_enacting_clause_spans
    uses); a detailed-perustelut "... seuraavasti:" that merely discusses a provision does
    not qualify. These regions are the bills' provision LISTS ("muutetaan … 35 §, 36 §:n 3
    momentti seuraavasti:") — the "N §" refs INSIDE them must NOT be read as section-body
    headers, or the first bill's §35 body is stolen by a LATER bill's clause list.
    """
    regions: list[tuple[int, int]] = []
    for term in _TERMINATOR_RE.finditer(flat):
        w0 = max(0, term.start() - _MAX_CLAUSE_CHARS)
        window = flat[w0:term.start()]
        for h in _HE_HEAD_VERB_RE.finditer(window):
            cite = _CITE_RE.search(window, h.end(), min(len(window), h.end() + _HEAD_TO_CITE))
            if cite is not None and _PROVISION_MARK_RE.search(window, cite.end()) is not None:
                regions.append((w0 + h.start(), term.end()))
                break
    return regions


def _bill_head_scopes(flat: str) -> list[tuple[int, str]]:
    """Sorted (head-start, governing-statute-id) of every GENUINE johtolause head in ``flat``.

    A body's BILL scope is the amended act of the enacting clause that most recently PRECEDES
    it (:func:`_governing_body_statute_id`). This is derived from the HEAD positions — NOT the
    exclusion regions (:func:`_enacting_clause_regions`) — so it is robust to a region whose
    terminator-anchored span reaches back across an intervening clause: each head carries its
    OWN "(N/YEAR)" citation (the amended act the parser resolves that clause's ops against). A
    multi-verb johtolause ("kumotaan (A) 1 §, muutetaan (B) 2 § seuraavasti:") yields both heads,
    so the "greatest head-start ≤ body-pos" rule scopes the "2 §" body to B (the later amend
    head whose §-body follows), never to A. Same head+cite+"§" gate as the region recognizer.
    """
    scopes: list[tuple[int, str]] = []
    for h in _HE_HEAD_VERB_RE.finditer(flat):
        cite = _CITE_RE.search(flat, h.end(), min(len(flat), h.end() + _HEAD_TO_CITE))
        if cite is None:
            continue
        if _PROVISION_MARK_RE.search(flat, cite.end(), min(len(flat), cite.end() + _MAX_CLAUSE_CHARS)) is None:
            continue
        scopes.append((h.start(), _statute_id_of_cite(cite.group())))
    return scopes


def _governing_body_statute_id(scopes: list[tuple[int, str]], pos: int) -> str:
    """Statute id of the johtolause head that most recently precedes body offset ``pos``, else "".

    Of the genuine johtolause heads (:func:`_bill_head_scopes`) starting at/before ``pos``, the
    one with the GREATEST head-start governs — the bill whose enacting clause the body follows.
    Greatest head-start (not nearest terminator) is what makes an omnibus HE's cross-bill "N §"
    reuse resolve to the right bill, and a multi-verb johtolause's body resolve to its amend head.
    """
    best_start, best_sid = -1, ""
    for start, sid in scopes:
        if start <= pos and start > best_start:
            best_start, best_sid = start, sid
    return best_sid


def _pdf_proposed_bodies(reading_text: str, *, aggressive: bool = False) -> dict[tuple[str, str], str]:
    """Segment the bill body into (statute-id, section label) → body text, clause-region aware.

    Section-body headers are searched only OUTSIDE the enacting-clause regions
    (:func:`_enacting_clause_regions`) and after the first such clause (skipping
    detailed-perustelut prose), bounded before the rinnakkaistekstit appendix. This keeps
    a later bill's provision-list "N §" refs from being first-wins-captured as the earlier
    bill's section body.  A section body also STOPS at the next clause region (it must not
    run into the next bill's enacting clause).

    Each body is keyed by ``(governing-statute-id, section label)`` — the statute id of the
    enacting clause that most recently PRECEDES the header (its bill scope).  An omnibus HE
    routinely REUSES a section number across bills (bill A "17 §" and bill B "17 §"); a bare
    ``label`` key first-wins-collapsed the two into one body, so an op correctly matched to
    bill A's ``.../17`` was payload-compared against bill B's ``17 §`` body — a spurious
    payload_mismatch. Scoping the body to its bill keeps them distinct. First-wins within a
    single ``(statute, label)`` scope (a rinnakkaistekstit dupe of the same bill's section).
    """
    flat = _lakiehdotus_region(
        _flatten_reading_text(_strip_page_number_lines(reading_text), aggressive=aggressive),
        aggressive=aggressive,
    )
    regions = _enacting_clause_regions(flat)
    if not regions:
        # WRONG-START guard. No GENUINE enacting clause (johtolause) was found, so there is no
        # lakiehdotus provision region and thus no section body to read. The prior fallback
        # opened the scan at the first "seuraavasti:" (or, when none, at position 0) — deep in
        # the PERUSTELUT, whose detailed justifications carry their own "N §." references. That
        # is a wrong-START over-capture: the first body begins at a perustelut mention and runs
        # forward across justification prose (HE 59/1997 §1: 13.8k perustelut chars vs a 558-char
        # XML body; HE 100/2003 §3: ~1084 chars vs 71). Precision-first: emit NO bodies (the
        # payload stage then DEFERS the op, never a spurious payload_mismatch) rather than a
        # garbage perustelut body. Whenever a bill genuinely exists a region IS present (the same
        # head + "(N/YEAR)" + "§" + "seuraavasti:" signature extract_enacting_clause_spans anchors
        # on), so this drops only the no-real-clause case — it never starts a body at a LATER,
        # wrong provision (which could silently drop genuine leading body text).
        return {}
    body_start = regions[0][1]
    scopes = _bill_head_scopes(flat)

    def _in_region(pos: int) -> bool:
        return any(a <= pos < b for a, b in regions)

    def _next_region_start(pos: int) -> int:
        after = [a for a, _ in regions if a >= pos]
        return min(after) if after else len(flat)

    headers = [
        hm
        for hm in _PDF_SECTION_HEADER_RE.finditer(flat, body_start)
        if not _in_region(hm.start())
    ]
    out: dict[tuple[str, str], str] = {}
    for i, hm in enumerate(headers):
        label = _normalize_section_label(hm.group(1))
        if not label:
            continue
        sid = _governing_body_statute_id(scopes, hm.start())
        if not sid:  # precision-first: an unresolved bill scope is deferred, never guessed
            continue
        start = hm.end()
        raw_end = headers[i + 1].start() if i + 1 < len(headers) else len(flat)
        # do not spill into the next bill's enacting clause / the next section header
        end_cap = min(raw_end, _next_region_start(start))
        trailer = _PDF_BODY_TRAILER_RE.search(flat, start, end_cap)
        if trailer is not None:
            end_cap = trailer.start()
        # The commencement clause is trimmed only when it follows the substantive body's own
        # sentence-ending period (see _PDF_BODY_VOIMAANTULO_RE); a genuine voimaantulo §-body
        # (which STARTS with it, no preceding in-body period) is left whole.
        voim = _PDF_BODY_VOIMAANTULO_RE.search(flat, start, end_cap)
        if voim is not None:
            end_cap = voim.start()
        # Next-provision over-capture via a NUMBER-LESS "§" head: geom dropped the following
        # section's "N" ("5 § Vakuutuksenantaja" → a bare "§ Vakuutuksenantaja …"), so the
        # numbered-header boundary never fired and this body ran on into the whole next
        # provision. Bound it at the bare-"§" head (a sentence period + "§" + a Capitalized
        # otsikko — never an in-body "N §:ssä" cross-reference; see _PDF_BARE_SECTION_HEAD_RE).
        # lawvm-regex: witness_only PDF-witness structural body boundary (bare-"§" head); never reads XML.
        bare = _PDF_BARE_SECTION_HEAD_RE.search(flat, start, end_cap)
        if bare is not None:
            end_cap = bare.start()
        # Walk the dash-run dividers left-to-right within [start, end_cap].  ELIDE each MID-body
        # OMISSION divider (drop the run, keep the retained text on BOTH sides, keep scanning) and
        # STOP at the first END divider.  This replaces the old first-dash-wins truncation, which
        # lost a role-(a) omission body's retained tail (the dominant payload_mismatch sub-cause).
        pos = start
        segments: list[str] = []
        end = end_cap
        elided = False
        while True:
            dm = _PDF_BODY_DIVIDER_RE.search(flat, pos, end_cap)
            if dm is None:
                segments.append(flat[pos:end_cap])
                break
            segments.append(flat[pos : dm.start()])
            if _pdf_divider_is_omission(flat[dm.end() : end_cap]):
                pos = dm.end()
                elided = True
            else:  # END divider -> the section body stops here
                end = dm.start()
                break
        key = (sid, label)
        if key not in out:
            body = " ".join(segments)
            # An ELIDED capture that SPANS a page break (sentinel present from
            # _strip_page_number_lines) stitched text across page furniture whose text layer may
            # carry an unresolved hyphen seam / scattered header — a low-confidence cross-furniture
            # capture, so DEFER it (never force a payload_mismatch on a segmentation artifact).
            if elided and _PDF_PAGE_BREAK_SENTINEL in body:
                continue
            body = _WS_RUN_RE.sub(" ", body.replace(_PDF_PAGE_BREAK_SENTINEL, " ")).strip()
            # Next-heading over-capture: a section otsikko (or a "N [a] luku <Title>" chapter
            # heading) sits in reading order just BEFORE the following "N §" number (see
            # _looks_like_section_title / _looks_like_chapter_heading), so a body that ran all the
            # way up to that next header (no furniture / voimaantulo / END divider fired first, i.e.
            # end is still the next-header boundary raw_end) swallowed the next section's title or
            # the intervening chapter heading. Trim it off the body's tail — the last sentence-
            # ending period splits the body's own final sentence from the trailing heading, so keep
            # everything through that period and drop only a short Capitalized title / chapter head
            # after it. Precision-first: a genuine trailing SENTENCE ends in a period, so nothing
            # follows the last period to trim — this never truncates real body prose; ``p > 0``
            # keeps the body non-empty.
            if i + 1 < len(headers) and end == raw_end:
                p = body.rfind(".")
                if p > 0:
                    tail = body[p + 1 :].strip().strip('"“”')
                    if _looks_like_section_title(tail) or _looks_like_chapter_heading(tail):
                        body = body[: p + 1]
            body = _PDF_BODY_TRAILING_PAGENUM_RE.sub("", body)
            out[key] = body
    return out


#: Minimum fraction of the XML proposed body's words that must be present in the PDF
#: segment for the two to be the SAME provision body and thus payload-comparable.  Below
#: this the PDF segment did not capture this provision (geom scrambles the HE bill body /
#: two-column rinnakkaistekstit), so the comparison is TYPE-DEFERRED — the op-structure
#: stage already proved the provision target matches, so a near-zero-overlap body is a
#: segmentation miss, NOT a genuine "the HE proposes different text" mismatch.  Deferring
#: it avoids a spurious payload_mismatch (AGENTS.md: never force a diff).
_PAYLOAD_OVERLAP_MIN = 0.5

_WORD_RE = compile_classifier_regex(
    r"\w+",
    re.UNICODE,
    classifier_id="fi.he_proposed_effect_reading.word",
    enable_prefilter=False,
)


def _pdfium_text_layer(data: bytes, max_pages: int) -> str:
    """Native pdfium text-layer extraction (the PDF's own text order), newline-joined.

    For a BORN-DIGITAL HE the embedded text layer already reads in the correct order.
    The geom bbox RECONSTRUCTION, by contrast, re-derives reading order from glyph
    geometry and SCATTERS two-column bill layouts — it interleaves bill-body prose and
    page furniture INTO the enacting clause's provision list, splitting "uusi 11 kohta"
    and dropping the trailing provisions (op_missing) or inventing cross-statute ones
    (op_extra). Using the native text order recovers those (measured: op_missing −71%,
    op_extra −63% on the diagnosed HEs). pdfium is not thread-safe → hold the systemic lock.
    """
    # A missing backend must NOT be swallowed as an empty/clean read: catch the specific
    # import failure (ModuleNotFoundError, and the None-in-sys.modules ImportError) and
    # re-raise it as the distinct HEReaderUnavailableError so it propagates past the per-HE
    # ``error`` typing rather than masquerading as "0 residual". Narrow catch, never bare.
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise HEReaderUnavailableError(
            "fi-he-ir-compare: PDF text backend pypdfium2 is unavailable — the PDF witness "
            "cannot be read; a missing backend must never be reported as a clean empty "
            "result (install with `uv sync --extra pdf`)"
        ) from exc

    from lawvm.ingest.visual import PDFIUM_LOCK

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(data)
        try:
            n = min(len(pdf), max_pages)
            return "\n".join(pdf[i].get_textpage().get_text_range() for i in range(n))
        finally:
            pdf.close()
