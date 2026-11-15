"""``he_independent_lowering`` — a SECOND, INDEPENDENT lowering of the XML HE reference (T3.2).

WHY THIS EXISTS (the verified-reading weakness it closes)
---------------------------------------------------------
A unit is ``REFERENCE_EXACT`` only when ``source→IR ≡ reference→IR`` under a declared
non-lossy equivalence, with source and reference parsed through GENUINELY INDEPENDENT paths.
Today the HE payload family reaches only ``reference_equivalent_under_parser``: BOTH the PDF
source and the XML reference are lowered through the SAME shared clause parser
(:func:`lawvm.finland.he_branch_parser._parse_one_clause`), so an agreement cannot convict a
bug in that one parser. This module adds a genuinely INDEPENDENT lowering of the XML/AKN
reference and — with the sentinel dual-applier :mod:`lawvm.core.op_dual_apply` — lets a
``REFERENCE_EXACT`` promotion REQUIRE two independent paths to agree.

INDEPENDENCE DISCIPLINE (hard rules)
------------------------------------
This lowerer parses the AKN/XML enactment STRUCTURE directly. It MUST NOT import or call
``he_branch_parser``, ``_parse_one_clause``, their recognizers, or the shared action/target
normalization helpers in ``fi_he_ir_compare`` — that would collapse the two paths back into
one. It derives each op from the STRUCTURED bill (the ``statuteProvisionsWrapper`` sections
carry the section label + the proposed body; the ``enactingClause`` carries the single
governing verb + the governing statute citation), using its OWN small regexes and bounded target
recognizer. An unsupported / ambiguous construction returns a TYPED residual — it NEVER falls
back to the shared parser.

SCOPE (a deliberate clean vertical slice — there is NO requirement that all 578 promote)
----------------------------------------------------------------------------------------
The owner-qualified proof lane remains frozen at behavior b3. A separately identified b4
candidate lane expands bounded list/range and chapter target reading for LawVM proposal
construction only. Candidate b4 output cannot enter :func:`independent_promotion`; changing the
proof-qualified behavior and its frozen census is a separate authority decision.

The unambiguous ``replace`` / ``insert`` / ``repeal`` slice is lowered, INCLUDING coordinated
multi-verb enacting clauses :

  * an ``enactingClause`` is segmented into VERB-GOVERNED SPANS — each span is one governing verb
    (``muutetaan`` → replace, ``lisätään`` → insert, ``kumotaan`` → repeal) plus the target-list
    text between that verb and the next verb (or the "… seuraavasti:" terminator). Finnish
    coordination ("ja" / ",") between the verbs and inside a target list is respected purely by
    verb POSITION; a clause "muutetaan A:n 5 § … ja lisätään A:han uusi 6 § …" yields BOTH an
    independent ``replace §5`` and an independent ``insert §6``. A verbless clause → typed residual.
  * replace / insert ops are lowered ONE PER ``statuteProvisionsWrapper`` section. Each section's
    header gives its label and its body the payload; the section is associated to the ACTION that
    governs it. When every replace/insert span shares ONE action (a lone ``muutetaan``, or several
    same-action clauses) that action governs every wrapper section unconditionally (the target list
    may abbreviate — this is exactly the pre-#40 single-verb behaviour); when the spans carry BOTH
    replace AND insert the section is governed by the action whose span's own ``N §`` target list
    names that label. A section named by ZERO spans (``unclaimed_section``), by spans of BOTH
    actions (``ambiguous_span_segmentation``), or a span target that no wrapper section satisfies
    (``span_target_unresolved``) → a typed residual, NEVER a silent drop and NEVER a shared-parser
    fallback.
  * repeal ops come from each ``kumotaan`` span's own ``N §`` provision list (no body).
  * a duplicate target within a bill → both dropped as a typed residual.

The promotion itself (:func:`independent_promotion`) reuses the EXISTING inert-fold quotient
(``text_equivalence`` / ``FOLD_SET_FINGERPRINT``) for payload equality — it does not invent a
comparator — and rests the claim on the two independent lowerings agreeing on the OPERATION
TUPLE ``(action, target, payload)``. The pure sentinel dual-applier
(:mod:`lawvm.core.op_dual_apply`) is retained as a DERIVED projection-consistency check over
that operation equality (``DERIVED_OPERATION_PROJECTION_CONSISTENT``), NOT as independent
state evidence — review B1a proved the sentinel state/receipt match vacuous once the operation
tuple is equal (determinism makes the projection agree by construction).
"""
import hashlib
import re
from dataclasses import dataclass, replace

from lxml import etree

from lawvm.core.ir import LegalAddress
from lawvm.core.lowering_lineage import (
    LineageComponent,
    LineageComponentKind,
    LineageDependent,
    LoweringLineage,
    lineage_independent,
)
from lawvm.core.op_dual_apply import (
    DERIVED_OPERATION_PROJECTION_CONSISTENT,
    dual_apply_equivalent,
)
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.source_document.disposition import (
    Disposition,
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
    compose_equivalence,
    independent_operation_equality_equivalence,
    prose_inert_equivalence,
)
from lawvm.finland.op_equivalence import (
    EncodingFold,
    non_masking_fold_set_fingerprint,
    masking_risk_folds_fired,
    text_equivalence,
)

__all__ = [
    "CANDIDATE_LOWERING_ID",
    "LOWERING_ID",
    "DUAL_APPLY_ROLE",
    "INDEPENDENT_AKN_LINEAGE",
    "SOURCE_SHARED_PARSER_LINEAGE",
    "ExecutableHEOp",
    "LoweringResidual",
    "LoweringResult",
    "legal_address_for",
    "lower_xml_reference_for_proposals",
    "lower_xml_reference_independently",
    "independent_equivalence_id",
    "independent_promotion",
]

#: The epistemic ROLE the pure sentinel dual-apply plays in :func:`independent_promotion`
#: (review B1a): a DERIVED projection-consistency check over already-established operation-tuple
#: equality — NOT an independent sentinel-state proof. Re-exported (its value is the shared
#: :data:`lawvm.core.op_dual_apply.DERIVED_OPERATION_PROJECTION_CONSISTENT` label) so the role is
#: an auditable, pinnable fact rather than only prose.
DUAL_APPLY_ROLE = DERIVED_OPERATION_PROJECTION_CONSISTENT

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"

#: The DECLARED implementation id of THIS independent lowerer. Fully-qualified name + a
#: hand-bumped behaviour version, so a genuine behaviour change re-keys the independence claim
#: (the same discipline as the shared parser's ``PARSER_ID``). It is DISTINCT from the shared
#: ``PARSER_ID`` by construction — that distinctness is what makes the two paths independent.
# b2 : the enacting clause is segmented into VERB-GOVERNED SPANS and each span lowered
# independently, so a coordinated multi-verb clause yields one op per verb-governed target instead
# of a whole-bill residual.
# b3: wrapper sections nested beneath AKN chapters are enumerated and receive chapter-qualified
# LegalAddresses. Mixed-action clauses refuse repeated section labels until the clause grammar can
# bind their chapter scope; they are never associated by a bare label across chapters.
# b4 expanded bounded shared-sign lists/ranges and chapter targets for NONAUTHORIZING proposal
# construction.
# b5 closes the candidate grammar over whole-section target surfaces and wrapper accounting:
# finer/structural targets, omissions, commencement material, and unowned wrapper text remain
# typed residuals. It is deliberately not proof-qualified: the owner-ratified ReferenceExact
# lane remains frozen on b3 until the measured authority expansion receives a separate ruling.
LOWERING_ID = "lawvm.finland.he_independent_lowering.akn_structural@b3"
CANDIDATE_LOWERING_ID = "lawvm.finland.he_independent_lowering.akn_structural@b5"

# --------------------------------------------------------------------------- #
# The TYPED, PROVEN engine lineages of the two HE paths (Sol §4.2).             #
#                                                                              #
# These DECLARE — truthfully, with code cites — the real acquisition + lowering #
# components each path depends on. The typed disjointness of these two lineages #
# (:func:`lawvm.core.lowering_lineage.lineage_independent`) is the PROOF that    #
# replaces the old ``lowering_id`` string inequality. They are provably disjoint #
# (no shared component), so the two-independent-paths ReferenceExact is honestly  #
# earned; a shared component would collapse them to ONE path and refuse.          #
# --------------------------------------------------------------------------- #

#: The REFERENCE (XML/AKN) path's real engine lineage.
#:
#: * ACQUISITION — the libxml2/lxml XML parse: :func:`lower_xml_reference_independently`
#:   decodes ``xml_bytes`` via :func:`lawvm.core.xml_parse.parse_corpus_xml` (imported above,
#:   called at the top of the lowering).
#: * LOWERING — THIS module's OWN AKN structural grammar (the ``_VERB_*_RE`` / ``_SECTION_*``
#:   regexes and :func:`lower_xml_reference_independently`), which the module docstring's
#:   INDEPENDENCE DISCIPLINE forbids from importing or calling ``he_branch_parser`` /
#:   ``_parse_one_clause``.
INDEPENDENT_AKN_LINEAGE = LoweringLineage(
    path_label="fi_he_reference_akn_structural",
    components=frozenset(
        {
            LineageComponent(
                LineageComponentKind.ACQUISITION_ENGINE, "engine:lxml_libxml2_xml_parse"
            ),
            LineageComponent(
                LineageComponentKind.LOWERING_ENGINE,
                "lowerer:lawvm.finland.he_independent_lowering.akn_structural",
            ),
        }
    ),
)

#: The SOURCE (PDF) path's real engine lineage — the path
#: :func:`lawvm.tools.fi_he_ir_compare` reads the source op from (it passes
#: ``source_lowering_id=PARSER_ID`` to :func:`independent_promotion`).
#:
#: * ACQUISITION — the pdfium PDF text layer: ``fi_he_ir_compare`` extracts ``reading_text`` via
#:   ``pypdfium2`` (``pdfium.PdfDocument(...)``), and the PDF bodies (``pdf_bodies``) are derived
#:   from that text.
#: * LOWERING — the SHARED ``he_branch_parser._parse_one_clause`` clause grammar (its content
#:   address is ``fi_he_ir_compare.PARSER_ID``), which lowers the PDF reading into the source ops.
#:
#: It shares NO component with :data:`INDEPENDENT_AKN_LINEAGE` (a different acquisition engine AND
#: a different lowering grammar), so the two paths are PROVABLY disjoint by lineage.
SOURCE_SHARED_PARSER_LINEAGE = LoweringLineage(
    path_label="fi_he_source_pdf_shared_parser",
    components=frozenset(
        {
            LineageComponent(
                LineageComponentKind.ACQUISITION_ENGINE, "engine:pdfium_text_layer"
            ),
            LineageComponent(
                LineageComponentKind.LOWERING_ENGINE,
                "lowerer:lawvm.finland.he_branch_parser._parse_one_clause",
            ),
        }
    ),
)


# --------------------------------------------------------------------------- #
# Typed carriers.                                                              #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ExecutableHEOp:
    """One amendment op INDEPENDENTLY lowered from the AKN reference (or from the source side).

    ``target`` is the explicit :class:`~lawvm.core.ir.LegalAddress` (statute act + optional
    chapter + section) the op acts on; ``payload`` the proposed body for replace/insert
    (``None`` for repeal);
    ``source_span`` the AKN eId / bill span it was derived from; ``lowering_id`` the declared
    implementation that produced it (this module's :data:`LOWERING_ID` on the reference side).
    """

    action: str  # "replace | insert" | "repeal"
    target: LegalAddress
    payload: str | None
    source_span: str
    lowering_id: str = LOWERING_ID


@dataclass(frozen=True, slots=True)
class LoweringResidual:
    """A construction the independent lowerer would NOT lower — typed, never a fallback.

    ``code`` is the machine reason (``no_governing_verb`` / ``no_governing_cite`` /
    ``unparsable_section_header`` / ``no_repeal_targets`` / ``duplicate_target`` /
    ``unclaimed_section`` / ``ambiguous_span_segmentation`` / ``span_target_unresolved`` /
    ``unsupported_target_granularity`` / ``chapter_scope_required`` /
    ``unparsable_chapter_header`` / ``ambiguous_wrapper_boundary`` /
    ``no_wrapper_sections`` / ``no_modern_enacting_clause`` / ``xml_parse_error``);
    ``source_span`` the AKN span; ``detail`` a human note.
    """

    code: str
    source_span: str
    detail: str


@dataclass(frozen=True, slots=True)
class LoweringResult:
    """The INDEPENDENT lowering of one HE's XML reference: the ops + the typed residuals."""

    ops: tuple[ExecutableHEOp, ...]
    residuals: tuple[LoweringResidual, ...]
    lowering_id: str = LOWERING_ID

    def op_for(self, address: LegalAddress) -> ExecutableHEOp | None:
        """The independently-lowered op at ``address``, or ``None`` (first-wins; dups dropped)."""
        for op in self.ops:
            if op.target == address:
                return op
        return None


# --------------------------------------------------------------------------- #
# The independent AKN grammar (this module's OWN regexes — no shared helper).   #
# --------------------------------------------------------------------------- #

#: Governing verbs (present tense, enacting form). Each maps to one action. A coordinated clause
#: ("muutetaan … ja lisätään …") is segmented into ONE VERB-GOVERNED SPAN per verb occurrence and
#: each span lowered independently  — no longer a whole-bill residual.
_VERB_REPLACE_RE = compile_classifier_regex(
    r"\bmuutetaan\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.verb_replace",
    enable_prefilter=False,
)
_VERB_INSERT_RE = compile_classifier_regex(
    r"\blis[aä]t[aä]{1,2}n\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.verb_insert",
    enable_prefilter=False,
)
_VERB_REPEAL_RE = compile_classifier_regex(
    r"\bkumotaan\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.verb_repeal",
    enable_prefilter=False,
)

#: The "… seuraavasti:" terminator that closes an amend/insert directive's provision list.
_TERMINATOR_RE = compile_classifier_regex(
    r"seuraavasti\s*:",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.terminator",
    enable_prefilter=True,
)

#: A parenthesised governing statute citation "(NUM/YEAR)" (4-digit modern year).
_CITE_RE = compile_classifier_regex(
    r"\((\d{1,5})/(\d{4})\)",
    classifier_id="fi.he_independent_lowering.cite",
    enable_prefilter=True,
)

#: The amendment-HISTORY marker ("sellaisena/sellaisina kuin …"): the governing act is cited
#: BEFORE it; ids after it are prior amending acts, never the target.
_HISTORY_MARKER_RE = compile_classifier_regex(
    r"sellais(?:ena|ina)\s+kuin",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.history_marker",
    enable_prefilter=True,
)

#: A section header opening a wrapper section body ("5 § …", "69 a § …"). Anchored at start.
#: Every quantifier is bounded (AGENTS.md §1.11 — no unbounded whitespace runs).
_SECTION_HEADER_RE = compile_classifier_regex(
    r"^\s{0,8}(\d{1,4})\s{0,4}([a-zä]?)\s{0,4}§",
    classifier_id="fi.he_independent_lowering.section_header",
    enable_prefilter=True,
)

#: A chapter ``<num>`` opening ("5 luku", "2 a luku"). Anchored and bounded.
_CHAPTER_HEADER_RE = compile_classifier_regex(
    r"^\s{0,8}(\d{1,4})\s{0,4}([a-zä]?)\s{0,4}luku\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.chapter_header",
    enable_prefilter=True,
)

#: Frozen b3 whole-section reader. Kept only for the proof-qualified lane.
_PROVISION_LABEL_RE = compile_classifier_regex(
    r"(\d{1,4})\s{0,4}([a-zä]?)\s{0,4}§",
    classifier_id="fi.he_independent_lowering.provision_label",
    enable_prefilter=True,
)

#: A bounded Finnish section/chapter target-list expression. The unit marker is outside the
#: expression: ``4–9, 11–15 §`` and ``2 ja 3 luku`` share this closed lexical grammar.
_TARGET_LABEL_TOKEN = r"\d{1,4}(?:\s{0,3}[a-zä])?"
_TARGET_RANGE_TOKEN = (
    rf"{_TARGET_LABEL_TOKEN}"
    rf"(?:\s{{0,3}}[-–—−]\s{{0,3}}(?:{_TARGET_LABEL_TOKEN}|[a-zä]))?"
)
_TARGET_LIST_SEPARATOR = (
    r"(?:\s{0,3},\s{0,3}(?:(?:ja|sekä)\s{1,3})?"
    r"|\s{1,3}(?:ja|sekä)\s{1,3})"
)
_SECTION_TARGET_LIST_RE = re.compile(
    rf"(?<![\w/–—−-])(?P<items>{_TARGET_RANGE_TOKEN}"
    rf"(?:{_TARGET_LIST_SEPARATOR}{_TARGET_RANGE_TOKEN})*)\s{{0,4}}§"
    r"(?!\s{0,3}:)",
    re.IGNORECASE,
)
_SECTION_HOST_RE = re.compile(
    rf"(?<![\w/–—−-])(?P<label>{_TARGET_LABEL_TOKEN})\s{{0,4}}§\s{{0,3}}:",
    re.IGNORECASE,
)
_WHOLE_CHAPTER_TARGET_LIST_RE = re.compile(
    rf"(?<![\w/–—−-])(?P<items>{_TARGET_RANGE_TOKEN}"
    rf"(?:{_TARGET_LIST_SEPARATOR}{_TARGET_RANGE_TOKEN})*)\s{{1,4}}luku\b",
    re.IGNORECASE,
)
_CHAPTER_QUALIFIER_RE = re.compile(
    rf"(?<![\w/])(?P<chapter>{_TARGET_LABEL_TOKEN})\s{{1,4}}(?:luvun|lukuun)\b",
    re.IGNORECASE,
)
_CHAPTER_IMPLICIT_SECTIONS_RE = re.compile(
    rf"(?<![\w/])(?P<chapter>{_TARGET_LABEL_TOKEN})\s{{1,4}}lukuun"
    rf"\s{{1,4}}uusi\s{{1,4}}(?P<items>{_TARGET_RANGE_TOKEN}"
    rf"(?:{_TARGET_LIST_SEPARATOR}{_TARGET_RANGE_TOKEN})*)"
    rf"(?=\s{{1,4}}(?:ja|sekä)\s{{1,4}}{_TARGET_LABEL_TOKEN}\s{{1,4}}luvun"
    r"|\s{1,4}seuraavasti|[,.:]|\s{0,4}$)",
    re.IGNORECASE,
)

#: A chapter-qualified target signal. The current independent repeal grammar cannot yet bind
#: chapter scope to each enumerated section, so this routes to a typed residual rather than
#: erasing the chapter and emitting an ambiguous act/section address.
_CHAPTER_SCOPE_SIGNAL_RE = compile_classifier_regex(
    r"\b\d{1,4}\s{0,4}[a-zä]?\s{0,4}luvun\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.chapter_scope_signal",
)

#: Candidate-only structural target signals which the whole-section carrier cannot own.
#: These classifiers can only emit a typed residual; they never authorize an operation.
_TITLE_TARGET_RE = compile_classifier_regex(
    r"\bnimike\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_title_target",
)
_APPENDIX_TARGET_RE = compile_classifier_regex(
    r"\bliit(?:e|teen|että|teeseen)\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_appendix_target",
)
_CHAPTER_HEADING_TARGET_RE = compile_classifier_regex(
    r"\b\d{1,4}\s{1,4}[a-zä]?\s{0,4}luvun\s{1,4}(?:otsikko|nimike)\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_chapter_heading_target",
)
_NEW_CHAPTER_TARGET_RE = compile_classifier_regex(
    r"\buusi\s{1,4}\d{1,4}\s{1,4}[a-zä]?\s{0,4}luku\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_new_chapter_target",
)
_PART_TARGET_RE = compile_classifier_regex(
    r"\b(?:[ivxlcdm]{1,8}|\d{1,4})\s{1,4}"
    r"(?:osa|osan|osaan|osassa|osasta)\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_part_target",
)
_OTHER_HEADING_TARGET_RE = compile_classifier_regex(
    r"\b(?:väliotsikko|johtolause)\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.unsupported_other_heading_target",
)
_COMMENCEMENT_PLACEHOLDER_RE = compile_classifier_regex(
    r"\btulee\s{1,4}voimaan\s{1,4}päivänä\s{1,4}kuuta\s{1,4}20\b",
    re.IGNORECASE,
    classifier_id="fi.he_independent_lowering.commencement_placeholder",
)
_UNTYPED_OMISSION_RE = compile_classifier_regex(
    r"[-–—−―]\s{0,4}[-–—−―]\s{0,4}[-–—−―]"
    r"|\.\s{0,4}\.\s{0,4}\."
    r"|…\s{0,4}…",
    classifier_id="fi.he_independent_lowering.untyped_omission",
)

#: A clean source ``target_provision_ref`` in the promotable slice: STATUTE(num/year) + a
#: whole-SECTION label, and nothing finer (no chapter ``luku_`` / momentti / ``kohta_``).
_CLEAN_SOURCE_REF_RE = compile_classifier_regex(
    r"^(\d{1,5})/(\d{4})/(\d{1,4}[a-zä]?)$",
    classifier_id="fi.he_independent_lowering.clean_source_ref",
    enable_prefilter=True,
)


def _localname(node: etree._Element) -> str:
    tag = node.tag
    if isinstance(tag, str) and "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return str(tag) if isinstance(tag, str) else ""


def _norm_text(node: etree._Element) -> str:
    """Whitespace-normalized full text of ``node`` (this module's OWN extractor)."""
    raw = "".join(str(t) for t in node.itertext())
    return re.sub(r"\s+", " ", raw).strip()


def _canon_section_label(number: str, letter: str) -> str:
    """Canonical section label: digits + optional lowercased letter ("69","a" → "69a")."""
    return f"{number}{letter.lower()}"


def legal_address_for(
    statute_id: str,
    section_label: str,
    *,
    chapter_label: str | None = None,
) -> LegalAddress:
    """The explicit :class:`LegalAddress` for a whole-section target.

    Shared by the reference lowering AND the source-side adapter so the two independent ops
    address the SAME slot identically — the addressing FORMAT is trivial and neutral; the
    INDEPENDENCE lives in how each side derived (action + which sections + payload), which the
    dual-applier checks. Not a ``he_branch_parser`` helper.

    A section nested under a source ``chapter`` receives ``act/chapter/section``. A direct
    wrapper section retains the historical ``act/section`` address. A bare section label must
    never erase an observed chapter scope.
    """
    path = [("act", statute_id)]
    if chapter_label is not None:
        path.append(("chapter", chapter_label))
    path.append(("section", section_label))
    return LegalAddress(path=tuple(path))


def _governing_statute_id(clause_text: str) -> str:
    """First "(NUM/YEAR)" citation BEFORE any amendment-history marker, or "" (independent)."""
    hist = _HISTORY_MARKER_RE.search(clause_text)
    limit = hist.start() if hist is not None else len(clause_text)
    m = _CITE_RE.search(clause_text, 0, limit)
    return f"{m.group(1)}/{m.group(2)}" if m is not None else ""


@dataclass(frozen=True, slots=True)
class _VerbSpan:
    """One VERB-GOVERNED SPAN of a coordinated enacting clause .

    ``action`` is the span's verb (replace / insert / repeal); ``section_targets`` and
    ``chapter_targets`` are the ordered, de-duplicated targets read by this module's OWN bounded
    grammar (never a shared recognizer); ``text`` is the raw target-list text.
    """

    action: str
    section_targets: tuple["_SectionTarget", ...]
    chapter_targets: tuple[str, ...]
    finer_section_hosts: tuple[str, ...]
    text: str


def _unsupported_structural_target_kinds(text: str) -> tuple[str, ...]:
    """Classify target kinds not representable by the whole-section proposal carrier."""
    patterns = (
        ("statute_title", _TITLE_TARGET_RE),
        ("appendix", _APPENDIX_TARGET_RE),
        ("chapter_heading", _CHAPTER_HEADING_TARGET_RE),
        ("new_chapter", _NEW_CHAPTER_TARGET_RE),
        ("part", _PART_TARGET_RE),
        ("other_heading", _OTHER_HEADING_TARGET_RE),
    )
    return tuple(kind for kind, pattern in patterns if pattern.search(text) is not None)


def _candidate_target_surface_is_closed(action: str, text: str) -> bool:
    """Admit only a fully accounted whole-section target surface.

    The positive grammar starts after the governing statute citation. It removes only
    recognized whole-section/qualified-section target spans, then requires every remaining
    token to be a closed connector. Unsupported target numbers therefore cannot be consumed
    accidentally as part of a later ``§`` list.
    """
    target_text = text
    if action in {"replace", "repeal"}:
        history = _HISTORY_MARKER_RE.search(target_text)
        if history is not None:
            target_text = target_text[: history.start()]
    citation = _CITE_RE.search(target_text)
    if citation is not None:
        target_text = target_text[citation.end() :]
    accepted_ranges = [
        match.span() for match in _SECTION_TARGET_LIST_RE.finditer(target_text)
    ]
    accepted_ranges.extend(
        match.span() for match in _CHAPTER_IMPLICIT_SECTIONS_RE.finditer(target_text)
    )
    if not accepted_ranges:
        return False
    accepted_ranges.extend(
        match.span() for match in _CHAPTER_QUALIFIER_RE.finditer(target_text)
    )
    remaining = list(target_text)
    for start, end in accepted_ranges:
        remaining[start:end] = " " * (end - start)
    tokens = (
        "".join(remaining)
        .translate(str.maketrans({char: " " for char in ",.;:()[]"}))
        .split()
    )
    allowed_connectors = {"ja", "sekä"}
    if action == "insert":
        allowed_connectors.add("uusi")
    return all(token.lower() in allowed_connectors for token in tokens)


@dataclass(frozen=True, slots=True)
class _SectionTarget:
    """One explicit whole-section target, optionally bound to a clause-stated chapter."""

    section_label: str
    chapter_label: str | None


@dataclass(frozen=True, slots=True)
class _ParsedTargetAtom:
    """One atom in the independent bounded section-target grammar.

    This is a syntax carrier only.  The candidate lowerer decides whether the closed atom can be
    expanded; neither this carrier nor its parser grants replay authority.
    """

    start_number: int
    start_letter: str
    end_number: int | None
    end_letter: str
    has_range: bool


#: The governing verbs paired with their action, scanned to SEGMENT an operative part into spans.
_VERB_ACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_VERB_REPLACE_RE, "replace"),
    (_VERB_INSERT_RE, "insert"),
    (_VERB_REPEAL_RE, "repeal"),
)


def _canonical_target_token(token: str) -> str:
    match = re.fullmatch(r"\s{0,3}(\d{1,4})\s{0,3}([a-zä]?)\s{0,3}", token, re.I)
    if match is None:
        return ""
    return _canon_section_label(match.group(1), match.group(2))


_TARGET_DASHES = frozenset("-–—−")
_TARGET_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzä")
_TARGET_CONJUNCTIONS = ("ja", "sekä")


def _consume_target_spaces(text: str, offset: int) -> int:
    """Consume at most three source whitespace characters for the bounded target grammar."""
    end = offset
    while end < len(text) and end - offset < 3 and text[end].isspace():
        end += 1
    return end


def _target_letter(text: str, offset: int) -> str:
    """Return a canonical target suffix at ``offset`` or the empty string."""
    if offset >= len(text):
        return ""
    letter = text[offset].lower()
    return letter if letter in _TARGET_LETTERS else ""


def _parse_target_atom(atom: str) -> _ParsedTargetAtom | None:
    """Parse one bounded label/range atom without regex backtracking.

    The cursor follows the former closed lexical grammar exactly: one to four decimal digits,
    optional one-letter suffix, and an optional dash range.  Every whitespace run is capped at
    three characters.  The parser is candidate-only; malformed or open ranges remain residuals in
    the caller rather than being repaired into an operation.
    """
    offset = _consume_target_spaces(atom, 0)
    start = offset
    while offset < len(atom) and atom[offset].isdecimal():
        offset += 1
    digit_count = offset - start
    if not 1 <= digit_count <= 4:
        return None
    start_number = int(atom[start:offset])

    offset = _consume_target_spaces(atom, offset)
    start_letter = _target_letter(atom, offset)
    if start_letter:
        offset += 1
    offset = _consume_target_spaces(atom, offset)
    if offset == len(atom):
        return _ParsedTargetAtom(
            start_number=start_number,
            start_letter=start_letter,
            end_number=None,
            end_letter="",
            has_range=False,
        )
    if atom[offset] not in _TARGET_DASHES:
        return None

    offset = _consume_target_spaces(atom, offset + 1)
    end_number: int | None = None
    end_start = offset
    while offset < len(atom) and atom[offset].isdecimal():
        offset += 1
    end_digit_count = offset - end_start
    if end_digit_count:
        if end_digit_count > 4:
            return None
        end_number = int(atom[end_start:offset])
    offset = _consume_target_spaces(atom, offset)
    end_letter = _target_letter(atom, offset)
    if end_letter:
        offset += 1
    offset = _consume_target_spaces(atom, offset)
    if offset != len(atom):
        return None
    return _ParsedTargetAtom(
        start_number=start_number,
        start_letter=start_letter,
        end_number=end_number,
        end_letter=end_letter,
        has_range=True,
    )


def _separator_start(text: str, token_start: int, lower_bound: int) -> int:
    """Return the start of a bounded separator, preserving excess whitespace in the atom."""
    whitespace_start = token_start
    while whitespace_start > lower_bound and text[whitespace_start - 1].isspace():
        whitespace_start -= 1
    return token_start - min(3, token_start - whitespace_start)


def _comma_separator_end(text: str, comma: int) -> int:
    """Consume one comma separator and its optional bounded conjunction."""
    offset = _consume_target_spaces(text, comma + 1)
    for conjunction in _TARGET_CONJUNCTIONS:
        if text[offset : offset + len(conjunction)].casefold() != conjunction:
            continue
        after_word = offset + len(conjunction)
        if after_word >= len(text) or not text[after_word].isspace():
            continue
        return _consume_target_spaces(text, after_word)
    return offset


def _next_target_separator(text: str, lower_bound: int) -> tuple[int, int] | None:
    """Find the next comma/conjunction separator in one left-to-right pass."""
    offset = lower_bound
    while offset < len(text):
        if text[offset] == ",":
            start = _separator_start(text, offset, lower_bound)
            return start, _comma_separator_end(text, offset)
        for conjunction in _TARGET_CONJUNCTIONS:
            if text[offset : offset + len(conjunction)].casefold() != conjunction:
                continue
            after_word = offset + len(conjunction)
            before_start = offset
            while before_start > lower_bound and text[before_start - 1].isspace():
                before_start -= 1
            after_end = after_word
            while after_end < len(text) and text[after_end].isspace():
                after_end += 1
            if before_start == offset or after_end == after_word:
                continue
            start = _separator_start(text, offset, lower_bound)
            return start, after_word + min(3, after_end - after_word)
        offset += 1
    return None


def _split_target_list(expression: str) -> tuple[str, ...]:
    """Split the bounded target list with the former regex's separator ownership."""
    atoms: list[str] = []
    cursor = 0
    while True:
        separator = _next_target_separator(expression, cursor)
        if separator is None:
            atoms.append(expression[cursor:])
            return tuple(atoms)
        start, end = separator
        atoms.append(expression[cursor:start])
        cursor = end


def _expand_target_atom(atom: str, *, max_members: int = 128) -> tuple[str, ...]:
    """Expand one closed label or range; malformed/open/descending/huge ranges return empty."""
    parsed = _parse_target_atom(atom)
    if parsed is None:
        return ()
    start_number = parsed.start_number
    start_letter = parsed.start_letter
    end_number = parsed.end_number
    end_letter = parsed.end_letter
    has_range = parsed.has_range
    if not has_range:
        return (_canon_section_label(str(start_number), start_letter),)

    if end_number is None:
        if not start_letter or not end_letter:
            return ()
        end_number = start_number

    if start_letter or end_letter:
        if end_number != start_number or not start_letter or not end_letter:
            return ()
        if not ("a" <= start_letter <= end_letter <= "z"):
            return ()
        size = ord(end_letter) - ord(start_letter) + 1
        if size > max_members:
            return ()
        return tuple(
            f"{start_number}{chr(code)}"
            for code in range(ord(start_letter), ord(end_letter) + 1)
        )

    if end_number < start_number:
        return ()
    size = end_number - start_number + 1
    if size > max_members:
        return ()
    return tuple(str(number) for number in range(start_number, end_number + 1))


def _expand_target_list(expression: str) -> tuple[str, ...]:
    """Expand a bounded comma/conjunction list of section-like labels and closed ranges."""
    seen: set[str] = set()
    labels: list[str] = []
    for atom in _split_target_list(expression):
        expanded = _expand_target_atom(atom)
        if not expanded:
            return ()
        for label in expanded:
            if label not in seen:
                seen.add(label)
                labels.append(label)
    return tuple(labels)


def _chapter_scope_at(text: str, offset: int) -> str | None:
    """Last explicit non-title chapter qualifier before ``offset``, reset by ``lakiin``."""
    active: str | None = None
    active_end = 0
    for match in _CHAPTER_QUALIFIER_RE.finditer(text, 0, offset):
        suffix = text[match.end() : match.end() + 12].lstrip().lower()
        if suffix.startswith("otsik"):
            continue
        active = _canonical_target_token(match.group("chapter"))
        active_end = match.end()
    if active is not None and re.search(r"\blakiin\b", text[active_end:offset], re.I):
        return None
    return active or None


def _section_targets(text: str) -> tuple[_SectionTarget, ...]:
    """Read explicit bounded whole-section lists with any clause-stated chapter scope."""
    seen: set[_SectionTarget] = set()
    targets: list[_SectionTarget] = []
    for match in _SECTION_TARGET_LIST_RE.finditer(text):
        chapter = _chapter_scope_at(text, match.start())
        for label in _expand_target_list(match.group("items")):
            target = _SectionTarget(label, chapter)
            if target not in seen:
                seen.add(target)
                targets.append(target)
    for match in _CHAPTER_IMPLICIT_SECTIONS_RE.finditer(text):
        chapter = _canonical_target_token(match.group("chapter"))
        for label in _expand_target_list(match.group("items")):
            target = _SectionTarget(label, chapter)
            if target not in seen:
                seen.add(target)
                targets.append(target)
    return tuple(targets)


def _b3_section_targets(text: str) -> tuple[_SectionTarget, ...]:
    """Frozen b3 ``N §`` enumeration, without list/range or chapter interpretation."""
    seen: set[str] = set()
    targets: list[_SectionTarget] = []
    for match in _PROVISION_LABEL_RE.finditer(text):
        label = _canon_section_label(match.group(1), match.group(2))
        if label not in seen:
            seen.add(label)
            targets.append(_SectionTarget(label, None))
    return tuple(targets)


def _whole_chapter_targets(text: str) -> tuple[str, ...]:
    """Read explicit whole-chapter lists; ``N luvun otsikko`` is intentionally outside grammar."""
    seen: set[str] = set()
    targets: list[str] = []
    for match in _WHOLE_CHAPTER_TARGET_LIST_RE.finditer(text):
        for label in _expand_target_list(match.group("items")):
            if label not in seen:
                seen.add(label)
                targets.append(label)
    return tuple(targets)


def _finer_section_targets(text: str) -> tuple[_SectionTarget, ...]:
    """Section hosts for a finer target (moment/point/title/etc.), with explicit chapter scope."""
    seen: set[_SectionTarget] = set()
    targets: list[_SectionTarget] = []
    for match in _SECTION_HOST_RE.finditer(text):
        label = _canonical_target_token(match.group("label"))
        target = _SectionTarget(label, _chapter_scope_at(text, match.start()))
        if label and target not in seen:
            seen.add(target)
            targets.append(target)
    return tuple(targets)


def _segment_verb_spans(
    clause_text: str, *, candidate_grammar: bool = False
) -> list[_VerbSpan]:
    """Segment the OPERATIVE part of ``clause_text`` into one span per governing-verb occurrence.

    The operative part is the text before the "… seuraavasti:" terminator. Each governing verb
    (present-tense enacting form; scanned over the WHOLE operative part in textual ORDER, so Finnish
    coordination "ja" / "," between verbs is honoured purely by verb POSITION) opens a span whose
    target-list text runs to the next verb (or the end of the operative part). A verbless operative
    part → an EMPTY list (a typed ``no_governing_verb`` residual upstream).

    The verb scan is NOT truncated at an amendment-history marker: a second coordinated verb can and
    does follow the first span's provenance clause (e.g. "muutetaan A:n 5 §, sellaisina kuin … , ja
    lisätään uusi 6 §"), and truncating would swallow the ``lisätään`` span. A prior-amending-act
    reference inside a "sellaisena/sellaisina kuin …" clause is written "laissa N/Y" (a statute id,
    no ``§``) so it contributes NO section label to :func:`_section_targets`; the section numbers a
    history clause does repeat are the span's OWN targets, so including them never mis-claims.
    """
    term = _TERMINATOR_RE.search(clause_text)
    operative = clause_text[: term.start()] if term is not None else clause_text

    hits: list[tuple[int, int, str]] = []
    for pattern, action in _VERB_ACTIONS:
        for m in pattern.finditer(operative):
            hits.append((m.start(), m.end(), action))
    hits.sort()
    spans: list[_VerbSpan] = []
    for i, (_start, end, action) in enumerate(hits):
        nxt = hits[i + 1][0] if i + 1 < len(hits) else len(operative)
        text = operative[end:nxt]
        target_text = text
        if candidate_grammar and action in ("replace", "repeal"):
            history = _HISTORY_MARKER_RE.search(target_text)
            if history is not None:
                target_text = target_text[: history.start()]
        section_targets = (
            _section_targets(target_text)
            if candidate_grammar
            else _b3_section_targets(text)
        )
        finer_targets = (
            _finer_section_targets(target_text) if candidate_grammar else ()
        )
        spans.append(
            _VerbSpan(
                action,
                section_targets,
                _whole_chapter_targets(text) if candidate_grammar else (),
                (
                    tuple(target.section_label for target in finer_targets)
                    if candidate_grammar
                    else ()
                ),
                text.strip(),
            )
        )
    return spans


def _wrappers_of(bill: etree._Element) -> tuple[etree._Element, ...]:
    """Enumerate every provisions wrapper; callers must prove uniqueness before lowering."""
    return tuple(
        node
        for node in bill.iter()
        if node.attrib.get("name") == "statuteProvisionsWrapper"
    )


def _wrapper_of(bill: etree._Element) -> etree._Element | None:
    """Frozen b3 behavior: return the first provisions wrapper."""
    return next(iter(_wrappers_of(bill)), None)


@dataclass(frozen=True, slots=True)
class _WrapperSection:
    """One structurally owned wrapper section and its optional chapter scope."""

    section_label: str
    chapter_label: str | None
    payload: str
    source_span: str
    residual_code: str | None = None
    residual_detail: str = ""


def _direct_child(node: etree._Element, local_name: str) -> etree._Element | None:
    for child in node:
        if _localname(child) == local_name:
            return child
    return None


def _chapter_ancestor(
    section: etree._Element, wrapper: etree._Element
) -> etree._Element | None:
    parent = section.getparent()
    while parent is not None and parent is not wrapper:
        if _localname(parent) == "chapter":
            return parent
        parent = parent.getparent()
    return None


def _chapter_label(chapter: etree._Element) -> str | None:
    number = _direct_child(chapter, "num")
    if number is None:
        return None
    match = _CHAPTER_HEADER_RE.match(_norm_text(number))
    if match is None:
        return None
    return _canon_section_label(match.group(1), match.group(2))


def _wrapper_sections(
    wrapper: etree._Element | None,
    *,
    candidate_grammar: bool,
) -> list[_WrapperSection]:
    """Parse every wrapper-owned section, including sections nested beneath AKN chapters.

    Source structure owns chapter scope. A chapter that cannot be read from its direct ``<num>``
    becomes an ``unparsable_chapter_header`` row; it never falls back to an eId or bare section.
    An unparsable section header likewise remains a typed residual.
    """
    rows: list[_WrapperSection] = []
    if wrapper is None:
        return rows

    def residual_row(node: etree._Element, code: str, detail: str) -> None:
        rows.append(
            _WrapperSection(
                section_label="",
                chapter_label=None,
                payload="",
                source_span=node.attrib.get("eId", "") or "",
                residual_code=code,
                residual_detail=detail,
            )
        )

    if candidate_grammar:
        # Element-only traversal is not a census of XML mixed content: text immediately inside
        # the wrapper and tails after its direct children are owned source units too.
        containers = [wrapper]
        containers.extend(
            child for child in wrapper if _localname(child) == "chapter"
        )
        for container in containers:
            if container.text is not None and container.text.strip():
                residual_row(
                    container,
                    "unsupported_target_granularity",
                    f"unowned wrapper text: {container.text.strip()[:160]}",
                )
            for child in container:
                if child.tail is not None and child.tail.strip():
                    residual_row(
                        child,
                        "unsupported_target_granularity",
                        f"unowned wrapper tail: {child.tail.strip()[:160]}",
                    )

        for node in wrapper.iter():
            if node is wrapper:
                continue
            name = node.attrib.get("name")
            section_ancestor = next(
                (
                    ancestor
                    for ancestor in node.iterancestors()
                    if ancestor is not wrapper and _localname(ancestor) == "section"
                ),
                None,
            )
            if name in {"entryIntoForce", "entryIntoForceStart"}:
                residual_row(
                    node,
                    "ambiguous_wrapper_boundary",
                    f"misplaced {name}: {_norm_text(node)[:160]}",
                )
            elif name == "omission" and section_ancestor is None:
                residual_row(
                    node,
                    "unsupported_target_granularity",
                    f"wrapper-level omission: {_norm_text(node)[:160]}",
                )

        for child in wrapper:
            if _localname(child) not in {"section", "chapter"}:
                if child.attrib.get("name") not in {
                    "omission",
                    "entryIntoForce",
                    "entryIntoForceStart",
                }:
                    residual_row(
                        child,
                        "unsupported_target_granularity",
                        f"unsupported wrapper unit {_localname(child)}: "
                        f"{_norm_text(child)[:160]}",
                    )
                continue
            if _localname(child) == "chapter":
                for chapter_child in child:
                    if _localname(chapter_child) not in {"num", "heading", "section"}:
                        residual_row(
                            chapter_child,
                            "unsupported_target_granularity",
                            "unsupported chapter wrapper unit "
                            f"{_localname(chapter_child)}: "
                            f"{_norm_text(chapter_child)[:160]}",
                        )

    for section in wrapper.iter():
        if section is wrapper or _localname(section) != "section":
            continue
        text = _norm_text(section)
        span = section.attrib.get("eId", "") or ""
        hm = _SECTION_HEADER_RE.match(text)
        if hm is None:
            rows.append(
                _WrapperSection(
                    section_label="",
                    chapter_label=None,
                    payload="",
                    source_span=span,
                    residual_code="unparsable_section_header",
                    residual_detail=text[:80],
                )
            )
            continue
        chapter = _chapter_ancestor(section, wrapper)
        chapter_label = _chapter_label(chapter) if chapter is not None else None
        if chapter is not None and chapter_label is None:
            rows.append(
                _WrapperSection(
                    section_label=_canon_section_label(hm.group(1), hm.group(2)),
                    chapter_label=None,
                    payload="",
                    source_span=span,
                    residual_code="unparsable_chapter_header",
                    residual_detail=chapter.attrib.get("eId", "") or _norm_text(chapter)[:80],
                )
            )
            continue
        if candidate_grammar and any(
            descendant.attrib.get("name") == "omission"
            for descendant in section.iter()
        ):
            rows.append(
                _WrapperSection(
                    section_label=_canon_section_label(hm.group(1), hm.group(2)),
                    chapter_label=chapter_label,
                    payload="",
                    source_span=span,
                    residual_code="unsupported_target_granularity",
                    residual_detail=(
                        "wrapper section contains an explicit omission marker: "
                        f"{text[:160]}"
                    ),
                )
            )
            continue
        if candidate_grammar and _UNTYPED_OMISSION_RE.search(text) is not None:
            rows.append(
                _WrapperSection(
                    section_label=_canon_section_label(hm.group(1), hm.group(2)),
                    chapter_label=chapter_label,
                    payload="",
                    source_span=span,
                    residual_code="unsupported_target_granularity",
                    residual_detail=f"wrapper section contains an untyped omission: {text[:160]}",
                )
            )
            continue
        if candidate_grammar and _COMMENCEMENT_PLACEHOLDER_RE.search(text) is not None:
            rows.append(
                _WrapperSection(
                    section_label=_canon_section_label(hm.group(1), hm.group(2)),
                    chapter_label=chapter_label,
                    payload="",
                    source_span=span,
                    residual_code="ambiguous_wrapper_boundary",
                    residual_detail=(
                        "wrapper section contains an unresolved commencement placeholder: "
                        f"{text[:160]}"
                    ),
                )
            )
            continue
        rows.append(
            _WrapperSection(
                section_label=_canon_section_label(hm.group(1), hm.group(2)),
                chapter_label=chapter_label,
                payload=text[hm.end():].strip(),
                source_span=span,
            )
        )
    return rows


def _lower_wrapper_spans(
    ris_spans: list[_VerbSpan],
    statute_id: str,
    wrapper: etree._Element | None,
    span: str,
    *,
    candidate_grammar: bool = False,
) -> tuple[list[ExecutableHEOp], list[LoweringResidual]]:
    """Associate each ``statuteProvisionsWrapper`` section body to the replace/insert ACTION that
    governs it, and lower it under that action .

    The op tuple needs only ``(action, target, payload)``, so a section's association turns purely on
    WHICH ACTION (replace vs insert) governs it — the span object beyond its action is irrelevant.

      * When every replace/insert span shares ONE action (a lone ``muutetaan``, or several
        coordinated ``muutetaan`` clauses, etc.), that action governs EVERY wrapper section
        unconditionally — the operative target list may abbreviate. This preserves the pre-#40
        single-verb behaviour EXACTLY (the section labels are not consulted; there is no ambiguity).
      * When the replace/insert spans carry BOTH actions (a "muutetaan … ja lisätään …" clause), a
        section is governed by the action whose span's own ``N §`` target list names its label. A
        section named by ZERO spans → ``unclaimed_section``; named by spans of BOTH actions →
        ``ambiguous_span_segmentation``; and a span target label no wrapper section satisfies →
        ``span_target_unresolved``. Every ambiguity is a typed residual, never a silent drop.
    """
    ops: list[ExecutableHEOp] = []
    residuals: list[LoweringResidual] = []
    if not ris_spans:
        return ops, residuals
    if candidate_grammar:
        for verb_span in ris_spans:
            for label in verb_span.finer_section_hosts:
                residuals.append(
                    LoweringResidual(
                        "unsupported_target_granularity",
                        span,
                        f"{verb_span.action} {label} § host: {verb_span.text[:160]}",
                    )
                )
            for chapter_label in verb_span.chapter_targets:
                residuals.append(
                    LoweringResidual(
                        "unsupported_target_granularity",
                        span,
                        f"{verb_span.action} chapter {chapter_label}: "
                        f"{verb_span.text[:160]}",
                    )
                )
    if wrapper is None:
        residuals.append(
            LoweringResidual("no_wrapper_sections", span, "replace/insert: no bodies")
        )
        return ops, residuals

    distinct_actions = {sp.action for sp in ris_spans}
    sole_action = next(iter(distinct_actions)) if len(distinct_actions) == 1 else None
    wrapper_sections = _wrapper_sections(
        wrapper, candidate_grammar=candidate_grammar
    )
    label_counts: dict[str, int] = {}
    wrapper_keys: set[tuple[str | None, str]] = set()
    wrapper_chapters: set[str] = set()
    for row in wrapper_sections:
        if row.section_label:
            label_counts[row.section_label] = label_counts.get(row.section_label, 0) + 1
            wrapper_keys.add((row.chapter_label, row.section_label))
        if row.chapter_label is not None:
            wrapper_chapters.add(row.chapter_label)

    ambiguous_bare_labels = (
        {
            target.section_label
            for verb_span in ris_spans
            for target in verb_span.section_targets
            if target.chapter_label is None and label_counts.get(target.section_label, 0) > 1
        }
        if candidate_grammar
        else {label for label, count in label_counts.items() if count > 1}
    )

    def span_claims_row(verb_span: _VerbSpan, row: _WrapperSection) -> bool:
        if not candidate_grammar:
            return any(
                target.section_label == row.section_label
                for target in verb_span.section_targets
            )
        for target in verb_span.section_targets:
            if target.section_label != row.section_label:
                continue
            if target.chapter_label is not None:
                if target.chapter_label == row.chapter_label:
                    return True
            elif label_counts.get(row.section_label, 0) == 1:
                return True
        return False

    for row in wrapper_sections:
        if row.residual_code is not None:
            residuals.append(
                LoweringResidual(
                    row.residual_code,
                    row.source_span or span,
                    row.residual_detail,
                )
            )
            continue
        if sole_action is not None and not candidate_grammar:
            action = sole_action
        else:
            if row.section_label in ambiguous_bare_labels:
                residuals.append(
                    LoweringResidual(
                        "chapter_scope_required",
                        row.source_span or span,
                        f"{row.section_label} repeats across wrapper chapters",
                    )
                )
                continue
            claiming = {
                verb_span.action
                for verb_span in ris_spans
                if span_claims_row(verb_span, row)
            }
            if not claiming:
                residuals.append(
                    LoweringResidual(
                        "unclaimed_section",
                        row.source_span or span,
                        row.section_label,
                    )
                )
                continue
            if len(claiming) > 1:
                residuals.append(
                    LoweringResidual(
                        "ambiguous_span_segmentation",
                        row.source_span or span,
                        f"{row.section_label} claimed by "
                        f"{{{', '.join(sorted(claiming))}}}",
                    )
                )
                continue
            action = next(iter(claiming))
        ops.append(
            ExecutableHEOp(
                action=action,
                target=legal_address_for(
                    statute_id,
                    row.section_label,
                    chapter_label=row.chapter_label,
                ),
                payload=row.payload,
                source_span=row.source_span or span,
            )
        )

    # A span target no wrapper section satisfies is a structural incompleteness — typed, not
    # dropped. Only checked when the actions are genuinely mixed; a single-action verb list governs
    # the whole wrapper regardless of what its target list happened to enumerate (pre-#40 behaviour).
    if sole_action is None or candidate_grammar:
        for verb_span in ris_spans:
            for target in verb_span.section_targets:
                if not candidate_grammar:
                    resolved = target.section_label in label_counts
                elif target.chapter_label is not None:
                    resolved = (target.chapter_label, target.section_label) in wrapper_keys
                else:
                    resolved = label_counts.get(target.section_label, 0) == 1
                if not resolved and target.section_label not in ambiguous_bare_labels:
                    residuals.append(
                        LoweringResidual(
                            "span_target_unresolved",
                            span,
                            f"{verb_span.action} "
                            f"{target.chapter_label + '/' if target.chapter_label else ''}"
                            f"{target.section_label}: no body",
                        )
                    )
            for chapter_label in verb_span.chapter_targets if candidate_grammar else ():
                if chapter_label not in wrapper_chapters:
                    residuals.append(
                        LoweringResidual(
                            "span_target_unresolved",
                            span,
                            f"{verb_span.action} chapter {chapter_label}: no body",
                        )
                    )
    return ops, residuals


def _lower_repeal_span(
    sp: _VerbSpan,
    statute_id: str,
    span: str,
    *,
    candidate_grammar: bool = False,
) -> tuple[list[ExecutableHEOp], list[LoweringResidual]]:
    """Lower one ``kumotaan`` span into a repeal op per whole-section target (no body).

    Repeal targets are read DIRECTLY from the span text (no body wrapper), so — mirroring the pre-#40
    repeal discipline — the span text is trimmed at any amendment-history marker first, lest a prior
    amending act's ``N §`` be mistaken for a repeal target.
    """
    hist = _HISTORY_MARKER_RE.search(sp.text)
    target_text = sp.text[: hist.start()] if hist is not None else sp.text
    if _CHAPTER_SCOPE_SIGNAL_RE.search(target_text) is not None:
        return [], [
            LoweringResidual(
                "chapter_scope_required",
                span,
                target_text[:120],
            )
        ]
    targets = (
        _section_targets(target_text)
        if candidate_grammar
        else _b3_section_targets(target_text)
    )
    if any(target.chapter_label is not None for target in targets):
        return [], [
            LoweringResidual(
                "chapter_scope_required",
                span,
                target_text[:120],
            )
        ]
    ops: list[ExecutableHEOp] = [
        ExecutableHEOp(
            action="repeal",
            target=legal_address_for(statute_id, target.section_label),
            payload=None,
            source_span=span,
        )
        for target in targets
    ]
    residuals = [
        LoweringResidual(
            "unsupported_target_granularity",
            span,
            f"repeal {label} § host: {sp.text[:160]}",
        )
        for label in sp.finer_section_hosts
    ]
    if not ops and not residuals:
        residuals.append(LoweringResidual("no_repeal_targets", span, sp.text[:80]))
    return ops, residuals


def _lower_xml_reference(
    xml_bytes: bytes, *, candidate_grammar: bool
) -> LoweringResult:
    """Lower an HE's XML/AKN reference into executable ops INDEPENDENTLY (see the module docstring).

    Parses the modern bills / bill / enactingClause + statuteProvisionsWrapper structure with
    this module's own grammar — never ``he_branch_parser``. A coordinated multi-verb clause is
    segmented into verb-governed spans and each span lowered independently . Unsupported
    or ambiguous constructions are typed residuals, never a shared-parser fallback.
    """
    try:
        root = parse_corpus_xml(xml_bytes)
    except etree.XMLSyntaxError as exc:
        return LoweringResult((), (LoweringResidual("xml_parse_error", "", str(exc)[:120]),))
    main_body = root.find(f".//{{{_AKN_NS}}}mainBody")
    if main_body is None:
        return LoweringResult((), (LoweringResidual("no_main_body", "", "no mainBody"),))

    all_ops: list[ExecutableHEOp] = []
    residuals: list[LoweringResidual] = []
    enacting_clauses = [
        el for el in main_body.iter() if el.attrib.get("name") == "enactingClause"
    ]
    if not enacting_clauses:
        return LoweringResult(
            (),
            (LoweringResidual("no_modern_enacting_clause", "", "legacy / non-bill structure"),),
        )

    for ec in enacting_clauses:
        bill = ec.getparent()
        span = (bill.attrib.get("eId", "") if bill is not None else "") or "enactingClause"
        clause_text = _norm_text(ec)
        spans = _segment_verb_spans(
            clause_text, candidate_grammar=candidate_grammar
        )
        if not spans:
            residuals.append(
                LoweringResidual("no_governing_verb", span, clause_text[:120])
            )
            continue
        if candidate_grammar:
            for verb_span in spans:
                if not _candidate_target_surface_is_closed(
                    verb_span.action, verb_span.text
                ):
                    residuals.append(
                        LoweringResidual(
                            "unsupported_target_granularity",
                            span,
                            f"{verb_span.action} unclosed target surface: "
                            f"{verb_span.text[:160]}",
                        )
                    )
                for kind in _unsupported_structural_target_kinds(verb_span.text):
                    residuals.append(
                        LoweringResidual(
                            "unsupported_target_granularity",
                            span,
                            f"{verb_span.action} target kind {kind}: "
                            f"{verb_span.text[:160]}",
                        )
                    )
        statute_id = _governing_statute_id(clause_text)
        if not statute_id:
            residuals.append(
                LoweringResidual("no_governing_cite", span, clause_text[:120])
            )
            continue
        if candidate_grammar:
            wrappers = _wrappers_of(bill) if bill is not None else ()
            if len(wrappers) > 1:
                residuals.extend(
                    LoweringResidual(
                        "ambiguous_wrapper_boundary",
                        wrapper.attrib.get("eId", "") or span,
                        f"duplicate statuteProvisionsWrapper {index}: "
                        f"{_norm_text(wrapper)[:160]}",
                    )
                    for index, wrapper in enumerate(wrappers, start=1)
                )
                continue
            wrapper = wrappers[0] if wrappers else None
        else:
            wrapper = _wrapper_of(bill) if bill is not None else None
        ris_spans = [sp for sp in spans if sp.action in ("replace", "insert")]
        ops, res = _lower_wrapper_spans(
            ris_spans,
            statute_id,
            wrapper,
            span,
            candidate_grammar=candidate_grammar,
        )
        all_ops.extend(ops)
        residuals.extend(res)
        for sp in spans:
            if sp.action == "repeal":
                r_ops, r_res = _lower_repeal_span(
                    sp,
                    statute_id,
                    span,
                    candidate_grammar=candidate_grammar,
                )
                all_ops.extend(r_ops)
                residuals.extend(r_res)

    # Duplicate targets within the document are ambiguous — drop ALL colliding ops (a typed
    # residual each), never silently first-wins a duplicate into a promotion.
    counts: dict[LegalAddress, int] = {}
    for op in all_ops:
        counts[op.target] = counts.get(op.target, 0) + 1
    kept: list[ExecutableHEOp] = []
    for op in all_ops:
        if counts[op.target] > 1:
            residuals.append(
                LoweringResidual("duplicate_target", op.source_span, str(op.target))
            )
        else:
            kept.append(op)
    return LoweringResult(tuple(kept), tuple(residuals))


def lower_xml_reference_independently(xml_bytes: bytes) -> LoweringResult:
    """Run the frozen b3 proof-qualified independent AKN lowering."""
    return _lower_xml_reference(xml_bytes, candidate_grammar=False)


def lower_xml_reference_for_proposals(xml_bytes: bytes) -> LoweringResult:
    """Run b4 for nonauthorizing LawVM proposal construction.

    This lane may reduce typed proposal residuals, but it is deliberately not an accepted
    ``ReferenceExact`` proof basis. Its distinct ID prevents proposal progress from silently
    widening the frozen b3 reliance census.
    """
    result = _lower_xml_reference(xml_bytes, candidate_grammar=True)
    return LoweringResult(
        tuple(replace(operation, lowering_id=CANDIDATE_LOWERING_ID) for operation in result.ops),
        result.residuals,
        CANDIDATE_LOWERING_ID,
    )


# --------------------------------------------------------------------------- #
# The two-independent-paths promotion.                                         #
# --------------------------------------------------------------------------- #


def _fold_set_fingerprint() -> str:
    """Fingerprint of the inert-encoding fold set the payload equality quotients over.

    Computed the SAME way as ``fi_he_ir_compare.FOLD_SET_FINGERPRINT`` (a hash of the
    ``EncodingFold`` member values); recomputed here (not imported) to avoid a circular import
    with ``fi_he_ir_compare`` — a drift is caught by a dedicated equality test.
    """
    joined = "|".join(sorted(f.value for f in EncodingFold))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


FOLD_SET_FINGERPRINT = _fold_set_fingerprint()

#: Fingerprint of the CERTIFYING (non-masking) fold set — the STRICT subset a two-independent-
#: paths ReferenceExact is actually proven under (Sol ruling §4.4 / §4.5 audit). Now the EMPTY set:
#: the audit found the entire fold set masking-risk, so only a byte-identical payload certifies.
#: Distinct from the full-set ``FOLD_SET_FINGERPRINT`` above, so the certifying equivalence id has
#: its OWN content-address: an equality that leaned on ANY fold is escalated to
#: ``EQUIVALENCE_MASKING_RISK`` in :func:`independent_promotion`, never certified.
NON_MASKING_FOLD_SET_FINGERPRINT = non_masking_fold_set_fingerprint()


def independent_equivalence_id(source_lowering_id: str, reference_lowering_id: str) -> str:
    """The composed ``equivalence_id`` a two-independent-paths ReferenceExact is proven under.

    ``independent_operation_equality:<pair-fingerprint>`` (naming the specific pair of lowering
    implementations that produced the two OPERATION TUPLES found equal) composed with the
    CERTIFYING (non-masking) prose-fold quotient — DISTINCT from the shared
    ``reference_equivalent_under_parser`` id (it does not read both witnesses through one parser)
    AND re-keyed off the STRICT ``NON_MASKING_FOLD_SET_FINGERPRINT`` (not the full diagnostic fold
    set), so the equivalence a ReferenceExact is minted under is exactly the non-masking one that
    :func:`independent_promotion` gates on. The derived sentinel projection-consistency check
    (:data:`DERIVED_OPERATION_PROJECTION_CONSISTENT`) is reported alongside but is NOT the
    equivalence basis (review B1a).
    """
    relation = hashlib.sha256(
        (source_lowering_id + "\x00" + reference_lowering_id).encode("utf-8")
    ).hexdigest()[:16]
    return compose_equivalence(
        independent_operation_equality_equivalence(relation),
        prose_inert_equivalence(NON_MASKING_FOLD_SET_FINGERPRINT),
    )


def _parse_clean_source_ref(target_ref: str) -> tuple[str, str] | None:
    """(statute_id, section_label) for a clean whole-section source ref, else ``None``.

    The independent lowering addresses whole sections; a source op finer than a section
    (chapter / momentti / kohta) has no independently-lowered counterpart, so it is out of the
    promotable slice — an honest ``INDEPENDENT_PATH_UNAVAILABLE``, not a forced match.
    """
    m = _CLEAN_SOURCE_REF_RE.match(target_ref)
    if m is None:
        return None
    return f"{m.group(1)}/{m.group(2)}", m.group(3).lower()


def independent_promotion(
    xml_bytes: bytes,
    source_action: str,
    source_target_ref: str,
    source_payload: str | None,
    *,
    source_lowering_id: str,
    source_lineage: LoweringLineage = SOURCE_SHARED_PARSER_LINEAGE,
    lowering_result: LoweringResult | None = None,
) -> Disposition:
    """Promote ONE matched op to independent ``ReferenceExact`` — or a typed Unresolved.

    THE PROMOTION BASIS (review B1a): two independent paths (the source op read through the shared
    clause parser off the PDF, the reference op re-derived through the independent AKN grammar off
    the XML) agreeing on the OPERATION TUPLE ``(action, target, payload)`` under the declared inert
    quotient. Promotes iff ALL hold: (1) the source and independent-reference paths are PROVABLY
    INDEPENDENT BY LINEAGE — their DECLARED engine-lineage component-class sets are DISJOINT (Sol
    §4.2; ``source_lineage`` vs :data:`INDEPENDENT_AKN_LINEAGE`), which REPLACES the old
    ``lowering_id`` string inequality (two different id strings over a shared component no longer
    suffice); (2) both produce executable ops; (3) the two operation tuples are EQUAL — same target
    (the whole-section ``address``), same action, and payload equality under the EXISTING inert-fold
    quotient (``text_equivalence`` — reused, not reinvented).

    ``source_lineage`` DECLARES the real acquisition + lowering components the source op was
    produced by; it defaults to :data:`SOURCE_SHARED_PARSER_LINEAGE` (the pdfium-text + shared
    ``he_branch_parser`` path the production caller uses). A caller whose source op came from a
    DIFFERENT path passes its own lineage; a source lineage that SHARES a component with the AKN
    reference lineage fails closed to ``INDEPENDENT_PATH_UNAVAILABLE``.

    The pure sentinel dual-apply is then run as a DERIVED consistency check
    (``DERIVED_OPERATION_PROJECTION_CONSISTENT``): it RE-EXPRESSES the operation-tuple equality
    as a state+receipt projection and, by determinism, agrees BY CONSTRUCTION — it is NOT a
    second, independent proof (a matching sentinel state adds no information once the tuples are
    equal). It is retained as a cheap guard; a (should-be-unreachable) inconsistency is surfaced,
    never masked. Otherwise: ``INDEPENDENT_PATH_UNAVAILABLE`` (could not independently lower / out
    of the clean slice) or ``INDEPENDENT_APPLY_DISAGREEMENT`` (lowered, but the operation tuples
    differ on action or payload).

    ``source_*`` describe the op as read from the SOURCE (PDF) through the shared parser
    (``source_lowering_id`` = its ``PARSER_ID``); ``xml_bytes`` is the trusted reference the
    independent lowering re-derives from.
    """
    unavailable = Unresolved(
        reason=UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE,
        required_action="independent_lower",
    )
    parsed = _parse_clean_source_ref(source_target_ref)
    if parsed is None:
        return unavailable
    statute_id, section_label = parsed
    address = legal_address_for(statute_id, section_label)

    lr = (
        lowering_result
        if lowering_result is not None
        else lower_xml_reference_independently(xml_bytes)
    )
    if lr.lowering_id != LOWERING_ID or any(
        operation.lowering_id != LOWERING_ID for operation in lr.ops
    ):
        return unavailable
    ref_op = lr.op_for(address)
    if ref_op is None:
        return unavailable

    # (4) payload equality through the EXISTING inert-fold quotient (reuse text_equivalence).
    # A PRESENT replace/insert op MUST carry a body. MISSINGNESS is NOT part of the inert
    # text-equivalence quotient, so a ``None`` payload must NEVER be ``or ""``-coerced into a
    # fold-equality — that would let a source reading with NO body fold-equal an empty (or any)
    # reference body, minting a FALSE promotion. Only two GENUINELY-PRESENT payloads are ever
    # compared; a missing body on either witness is never a promotion.
    if source_action in ("replace", "insert"):
        if source_payload is None or ref_op.payload is None:
            return unavailable
        # Canonicalize BOTH payloads to their fold-canonical forms so the pure byte-exact
        # dual-applier treats an inert-only difference as equal (condition 3 stays consistent
        # with condition 4). A residual the quotient could NOT close is an apply disagreement.
        eq = text_equivalence(source_payload, ref_op.payload)
        if not eq.equal:
            return Unresolved(
                reason=UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT,
                required_action="adjudicate_payload",
            )
        # NON-MASKING GATE (Sol ruling §4.4 / §4.5 audit): the two bodies may compare EQUAL only
        # because a fold NOT proven non-masking had to FIRE. The audit found the ENTIRE fold set
        # masking-risk (WHITESPACE_MIDWORD collapsing ``työn antaja`` vs ``työnantaja``; CONTROL_STRIP
        # deleting U+0085 NEL; CF_FORMAT deleting U+200B ZWSP; the hyphen-join guard hole; ``5, 7`` →
        # ``5,7``; whitespace-structure collapse). Any equality that required a fold to fire rests on
        # a masking-risk quotient and MUST NOT certify — it escalates to a first-class
        # EQUIVALENCE_MASKING_RISK, never a ReferenceExact. The full fold set remains for diagnostics;
        # only a BYTE-IDENTICAL payload (empty fired set, the now-empty certifying subset) promotes.
        masking = masking_risk_folds_fired(eq)
        if masking:
            return Unresolved(
                reason=UnresolvedReason.EQUIVALENCE_MASKING_RISK,
                required_action="adjudicate_word_boundary",
            )
        src_payload: str | None = eq.left_canon
        ref_payload: str | None = eq.right_canon
    else:
        src_payload = ref_payload = None

    # (1) TYPED, PROVEN lineage disjointness (Sol §4.2) — REPLACES the old
    # ``source_lowering_id == ref_op.lowering_id`` string inequality. The source path and the
    # independent AKN reference path are independent IFF their DECLARED engine-lineage
    # component-class sets are DISJOINT; a shared acquisition/lowering component (or the SAME
    # lineage under two different id strings) is a typed LineageDependent verdict → the pair is
    # ONE path, not two → fail closed to INDEPENDENT_PATH_UNAVAILABLE. Two different lowering_id
    # STRINGS no longer suffice to claim independence.
    if isinstance(lineage_independent(source_lineage, INDEPENDENT_AKN_LINEAGE), LineageDependent):
        return unavailable

    # (3) OPERATION-TUPLE equality is the promotion BASIS (review B1a). The target is the SAME
    # `address` on both sides and payload equality was established above through the inert
    # quotient; only the ACTION remains. Unequal actions ⇒ the two independent lowerings read a
    # DIFFERENT operation for this target (insert-vs-replace, repeal-vs-replace): a first-class
    # disagreement, never masked toward the shared reading.
    if source_action != ref_op.action:
        return Unresolved(
            reason=UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT,
            required_action="adjudicate_op",
        )

    # DERIVED consistency check (NOT independent evidence): re-express the now-established
    # operation-tuple equality as a sentinel state+receipt projection. Given the tuple equality
    # above, determinism makes this pass BY CONSTRUCTION; it is retained as a cheap deterministic
    # guard (DERIVED_OPERATION_PROJECTION_CONSISTENT), and a should-be-unreachable inconsistency
    # is surfaced rather than promoted.
    source_op = ExecutableHEOp(
        action=source_action,
        target=address,
        payload=src_payload,
        source_span=f"shared:{source_target_ref}",
        lowering_id=source_lowering_id,
    )
    reference_op = ExecutableHEOp(
        action=ref_op.action,
        target=address,
        payload=ref_payload,
        source_span=ref_op.source_span,
        lowering_id=ref_op.lowering_id,
    )
    dual = dual_apply_equivalent(
        source_op,
        reference_op,
        source_lineage=source_lineage,
        reference_lineage=INDEPENDENT_AKN_LINEAGE,
    )
    if not dual.independently_lowered:  # typed lineage disjointness (re-checked; same verdict)
        return unavailable
    if not dual.equivalent:  # determinism ⇒ unreachable once the operation tuple is equal
        return Unresolved(
            reason=UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT,
            required_action="adjudicate_op",
        )
    return ReferenceExact(
        reference_id=f"{statute_id}/{section_label}",
        equivalence_id=independent_equivalence_id(
            source_lowering_id, ref_op.lowering_id
        ),
    )
