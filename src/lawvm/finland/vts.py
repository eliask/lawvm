"""Voimaantulosäännös (transitional-provision) repeal extraction.

These functions extract REPEAL AmendmentOps from the transitional-provision
section of an amendment statute.  They depend on lxml (read-only) and
AmendmentOp, but not on XMLStatute or any replay state.
"""

import re
from dataclasses import dataclass, replace as dc_replace
from functools import lru_cache
from collections.abc import Callable
from typing import Literal, TYPE_CHECKING, final

import lxml.etree as etree

from lawvm.contracts import WireValue
from lawvm.core.filter_result import FilterResult
from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import PartitionResult, Residual
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
)
from lawvm.finland.address_parse import ParsedLegalAddress
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_section_target,
)
from lawvm.finland.references.freetext_addresses import scan_legal_addresses
from lawvm.finland.citation_routing import _head_genitive_title
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.source_formula import (
    FINLEX_REPEAL_FORM_RE,
    FINLEX_REPEAL_FORMS,
    finlex_repeal_has_operative_cue,
)

if TYPE_CHECKING:
    from lawvm.core.compile_result import StrictProfile

VtsSkippedTargetReason = Literal[
    "unsupported_special_target",
    "unsupported_subitem_target",
    "standalone_target_without_section",
    "unsafe_kohta_only_bare_section_parse",
]
VtsSourceDiagnosticReason = Literal[
    "invalid_parent_id",
    "xml_syntax_error",
    "no_candidate_containers",
    "paragraphized_repeal_fragment_unparsed",
    "operative_repeal_clause_unaccounted",
    "whole_law_repeal_complement_unresolved",
    "saving_exception_unparsed",
]

VTS_SKIPPED_TARGET_RULE_ID = "FI.COMMENCEMENT_PROVISION_SKIPPED_TARGET_UNSUPPORTED"
VTS_SOURCE_DIAGNOSTIC_RULE_ID = "FI.COMMENCEMENT_PROVISION_SOURCE_UNREADABLE_OR_EMPTY"
VTS_PARAGRAPHIZED_FRAGMENT_UNPARSED_RULE_ID = "FI.COMMENCEMENT_PROVISION_PARAGRAPHIZED_REPEAL_FRAGMENT_UNPARSED"
VTS_CLAUSE_UNACCOUNTED_RULE_ID = "FI.COMMENCEMENT_PROVISION_OPERATIVE_CLAUSE_UNACCOUNTED"
VTS_COMPLEMENT_UNRESOLVED_RULE_ID = "FI.COMMENCEMENT_PROVISION_WHOLE_LAW_COMPLEMENT_UNRESOLVED"
VTS_SAVING_EXCEPTION_UNPARSED_RULE_ID = "FI.COMMENCEMENT_PROVISION_SAVING_EXCEPTION_UNPARSED"

_VTS_SCOPE_WITNESS_TAG = "target_scope_from_vts_citation"

# Parse-witness provenance (diagnostic only — zero replay semantics) carried by every
# repeal op minted from a voimaantulosäännös fragment, so the spec-discovery ledger can
# attribute the divergence back to this transitional-provision repeal-extraction lane
# instead of dropping it into the unattributed blind-spot bucket.
FI_VTS_VOIMAANTULO_REPEAL_RULE_ID = "fi.repeal_vts_voimaantulo"

def _vts_target_path(op: AmendmentOp) -> tuple[tuple[str, str], ...]:
    """Project a VTS repeal op's typed selector to its source target path."""
    selector = op.target_selector
    path: list[tuple[str, str]] = []
    for segment in selector.scope.path:
        if segment.kind == "part":
            path.append(
                (
                    "part",
                    canonical_structural_label("part", _norm_num_token(segment.label)),
                )
            )
        elif segment.kind == "chapter":
            path.append(
                (
                    "chapter",
                    canonical_structural_label(
                        "chapter", _norm_num_token(segment.label)
                    ),
                )
            )

    focus = selector.relative_path[0]
    if focus.kind == "chapter":
        if not path:
            path.append(
                (
                    "chapter",
                    canonical_structural_label(
                        "chapter", _norm_num_token(focus.label)
                    ),
                )
            )
    elif focus.kind == "part":
        if not path:
            path.append(
                (
                    "part",
                    canonical_structural_label("part", _norm_num_token(focus.label)),
                )
            )
    else:
        path.append(("section", focus.label))
        for segment in selector.relative_path[1:]:
            if segment.kind == "subsection":
                path.append(("subsection", segment.label))
            elif segment.kind == "item":
                path.append(("item", segment.label))
    return tuple(path)


def _source_may_contain_vts_repeal(xml_bytes: bytes) -> bool:
    """Return True when raw XML contains a VTS repeal trigger family."""
    lowered = xml_bytes.lower()
    return any(form.encode("utf-8") in lowered for form in FINLEX_REPEAL_FORMS) or (
        b"ottamatta" in lowered and b"voimaan" in lowered
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VtsSkippedTarget:
    """Typed visibility record for a VTS target intentionally not lowered.

    VTS extraction must not silently widen unsupported child/facet targets into
    whole-section repeals. This record preserves the parsed target and source
    reason whenever the extractor skips one of those targets.
    """

    rule_id: str
    reason_code: VtsSkippedTargetReason
    source_reason: str
    source_statute: str
    source_excerpt: str
    target_section: str
    target_chapter: str | None = None
    target_paragraph: int | None = None
    target_item: str | None = None
    target_subitem: str | None = None
    target_special: str = ""
    phase: str = "frontend_extraction"
    family: str = "unsupported_target"
    blocking: bool = False
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "reason_code": self.reason_code,
            "source_reason": self.source_reason,
            "source_statute": self.source_statute,
            "source_excerpt": self.source_excerpt,
            "target_section": self.target_section,
            "target_chapter": self.target_chapter,
            "target_paragraph": self.target_paragraph,
            "target_item": self.target_item,
            "target_subitem": self.target_subitem,
            "target_special": self.target_special,
            "phase": self.phase,
            "family": self.family,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class VtsSourceDiagnostic:
    """Typed visibility record for source shapes that prevent VTS inspection."""

    rule_id: str
    reason_code: VtsSourceDiagnosticReason
    source_reason: str
    source_statute: str
    source_excerpt: str
    phase: str = "frontend_extraction"
    family: str = "source_pathology"
    blocking: bool = False
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "reason_code": self.reason_code,
            "source_reason": self.source_reason,
            "source_statute": self.source_statute,
            "source_excerpt": self.source_excerpt,
            "phase": self.phase,
            "family": self.family,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
        }


@dataclass(frozen=True, slots=True)
class VtsRepealPartition(PartitionResult[AmendmentOp]):
    """Conserving carrier for voimaantulosäännös repeal extraction (Filter conservation audit).

    Composes the canonical :class:`PartitionResult` (accepted = minted REPEAL
    ``AmendmentOp`` records + typed core ``residuals``) and ADDS the two rich
    domain channels the production replay ledger consumes:

      * ``skipped_targets`` — :class:`VtsSkippedTarget` records for parsed targets
        the extractor refused to widen into a whole-section repeal (the rejected
        lane).
      * ``source_diagnostics`` — :class:`VtsSourceDiagnostic` records for source
        shapes that prevented inspection (a source-pathology residual lane).

    These are not placed in the wrapped ``FilterResult`` rejected lane because
    their payload is a parsed target / source shape, not an ``AmendmentOp``. The
    core ``residuals`` mirror them so the total-accounting contract holds; the two
    typed fields are the channels the legacy out-params drain from.
    """

    skipped_targets: tuple[VtsSkippedTarget, ...] = ()
    source_diagnostics: tuple[VtsSourceDiagnostic, ...] = ()


# op-keyword set — used to gate VTS fallback (must contain operative verbs
# so we don't collide with real johtolause ops)
_VTS_OP_KEYWORDS = {
    "muutetaan",
    "muutettu",
    "muuttaa",
    "muuttanut",
    "kumotaan",
    "kumottu",
    "kumoaa",
    "kumonnut",
    "lisätään",
    "lisätty",
    "lisännyt",
    "siirretään",
    "siirretty",
    "siirtää",
    "siirtänyt",
}


def _parent_title_variants(parent_title: str) -> list[str]:
    """Return normalized title forms that may appear in repeal prose.

    Finnish legal prose may refer to a statute either by its canonical title
    (e.g. "laki sosiaalihuollon asiakkaan asemasta ja oikeuksista") or by its
    genitive/partitive form used in cross-statute repeal clauses
    (e.g. "sosiaalihuollon asiakkaan asemasta ja oikeuksista annetun lain").
    When the title starts with "laki " the genitive form drops the leading
    "laki " and appends " annetun lain".
    """
    norm = re.sub(r"\s+", " ", (parent_title or "").strip().lower())
    norm = norm.rstrip(" .:;")
    if not norm:
        return []
    base_titles = [norm]
    title_without_citation = re.sub(r"\s*\(\s*\d+\s*/\s*\d{2,4}\s*\)\s*$", "", norm).strip()
    if title_without_citation and title_without_citation != norm:
        base_titles.append(title_without_citation)
    variants = []
    # Genitive form via real M1 head inflection (split off the closed-class
    # head, inflect via the morphology engine, re-attach the invariant
    # modifier), with a legacy string-slice fallback when M1 declines to
    # inflect a head so coverage never regresses below the old behavior.
    for title in base_titles:
        variants.append(title)
        genitive = _head_genitive_title(title)
        if genitive is not None:
            variants.append(genitive)
        # Titles that start with "laki " also appear in cross-statute prose as
        # "<rest> annetun lain" (genitive form without the leading "laki").
        if title.startswith("laki "):
            variants.append(title[5:] + " annetun lain")
    return list(dict.fromkeys(v for v in variants if v))


@lru_cache(maxsize=1024)
def _vts_parent_citation_re(parent_id: str) -> "re.Pattern[str] | None":
    if not parent_id:
        return None
    try:
        parent_year, parent_num_str = parent_id.split("/")
    except (ValueError, AttributeError):
        return None
    parent_num_head = parent_num_str.split("-", 1)[0]
    try:
        parent_num = int(parent_num_head)
    except ValueError:
        return None
    if not parent_year:
        return None
    parent_year_short = parent_year[-2:]
    return re.compile(
        r"\(\s*"
        + re.escape(str(parent_num))
        + r"\s*/\s*(?:"
        + re.escape(parent_year)
        + r"|"
        + re.escape(parent_year_short)
        + r")\s*\)",
        re.IGNORECASE,
    )


def _find_parent_title_span(text: str, title_variants: list[str]) -> tuple[int, int]:
    """Return the earliest matching bare-title span in *text*.

    Supports both exact normalized title mentions and dated enactment phrases
    like ``avioliittolain voimaanpanosta 13 päivänä kesäkuuta 1929 annetun
    lain``.
    """
    norm_text = re.sub(r"\s+", " ", text).strip()
    lower = norm_text.lower()
    best_start = -1
    best_end = -1

    for variant in title_variants:
        idx = lower.find(variant)
        if idx >= 0 and (best_start == -1 or idx < best_start):
            best_start = idx
            best_end = idx + len(variant)

        if variant.endswith(" annetun lain"):
            stem = variant[: -len(" annetun lain")]
            match = re.search(
                re.escape(stem)
                + r"(?:\s+\d{1,2}\s+päivänä\s+[a-zäöå]+(?:\s*\d{2,4})?)?\s+annetun\s+lain",
                lower,
                re.IGNORECASE,
            )
            if match and (best_start == -1 or match.start() < best_start):
                best_start = match.start()
                best_end = match.end()

    return best_start, best_end


def _vts_candidate_containers(tree: etree._Element) -> list[etree._Element]:
    """Return trailing XML containers that may carry VTS repeal prose.

    Most amendments encode voimaantulo repeal clauses in a trailing section or
    ``entryIntoForce`` hcontainer, but older Finlex XML also places the clause
    directly under ``<conclusions>`` as plain prose. Keep these containers on
    the same owned extraction rail instead of requiring statute-local lore.
    """
    return (
        tree.findall(".//{*}section")
        + tree.findall('.//{*}hcontainer[@eId="entryIntoForce"]')
        + tree.findall('.//{*}hcontainer[@name="conclusions"]')
        + tree.findall(".//{*}conclusions")
    )


def _record_vts_skipped_target(
    skipped_targets_out: list[VtsSkippedTarget] | None,
    *,
    reason_code: VtsSkippedTargetReason,
    source_reason: str,
    source_statute: str,
    source_excerpt: str,
    addr: ParsedLegalAddress,
) -> None:
    if skipped_targets_out is None:
        return
    skipped_targets_out.append(
        VtsSkippedTarget(
            rule_id=VTS_SKIPPED_TARGET_RULE_ID,
            reason_code=reason_code,
            source_reason=source_reason,
            source_statute=source_statute,
            source_excerpt=re.sub(r"\s+", " ", source_excerpt).strip()[:240],
            target_section=addr.section,
            target_chapter=addr.chapter,
            target_paragraph=addr.subsection,
            target_item=addr.item,
            target_subitem=addr.subitem,
            target_special=addr.special,
        )
    )


def _vts_source_excerpt(xml_bytes: bytes) -> str:
    return re.sub(r"\s+", " ", xml_bytes.decode("utf-8", errors="replace")).strip()[:160]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _VtsParsedSource:
    """One hardened parse of the amendment bytes already held by a VTS call."""

    tree: etree._Element | None
    syntax_error: etree.XMLSyntaxError | None

    @classmethod
    def from_bytes(cls, xml_bytes: bytes) -> _VtsParsedSource:
        try:
            return cls(tree=parse_corpus_xml(xml_bytes), syntax_error=None)
        except etree.XMLSyntaxError as exc:
            return cls(tree=None, syntax_error=exc)

    @classmethod
    def from_tree(cls, tree: etree._Element) -> _VtsParsedSource:
        return cls(tree=tree, syntax_error=None)


def _resolve_vts_parsed_source(
    xml_bytes: bytes,
    parsed_source: Callable[[], _VtsParsedSource] | None,
) -> _VtsParsedSource:
    if parsed_source is not None:
        return parsed_source()
    return _VtsParsedSource.from_bytes(xml_bytes)


def _xml_syntax_diagnostic(
    xml_bytes: bytes,
    parent_id: str,
    exc: etree.XMLSyntaxError,
) -> VtsSourceDiagnostic:
    return VtsSourceDiagnostic(
        rule_id=VTS_SOURCE_DIAGNOSTIC_RULE_ID,
        reason_code="xml_syntax_error",
        source_reason=f"VTS source XML could not be parsed: {exc.__class__.__name__}",
        source_statute=parent_id,
        source_excerpt=_vts_source_excerpt(xml_bytes),
    )


def _classify_vts_source_diagnostic(
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str = "",
    *,
    parsed_source: Callable[[], _VtsParsedSource] | None = None,
) -> VtsSourceDiagnostic | None:
    try:
        parent_year, parent_num_str = parent_id.split("/")
        int(parent_num_str.split("-", 1)[0])
    except (ValueError, AttributeError):
        return VtsSourceDiagnostic(
            rule_id=VTS_SOURCE_DIAGNOSTIC_RULE_ID,
            reason_code="invalid_parent_id",
            source_reason="VTS extraction could not build a parent citation from the parent id",
            source_statute=parent_id,
            source_excerpt=_vts_source_excerpt(xml_bytes),
        )
    if not parent_year:
        return VtsSourceDiagnostic(
            rule_id=VTS_SOURCE_DIAGNOSTIC_RULE_ID,
            reason_code="invalid_parent_id",
            source_reason="VTS extraction parent id had an empty year component",
            source_statute=parent_id,
            source_excerpt=_vts_source_excerpt(xml_bytes),
        )
    source = _resolve_vts_parsed_source(xml_bytes, parsed_source)
    if source.syntax_error is not None or source.tree is None:
        if source.syntax_error is None:
            raise RuntimeError("VTS parsed source has neither a tree nor a syntax error")
        return _xml_syntax_diagnostic(xml_bytes, parent_id, source.syntax_error)
    tree = source.tree
    candidate_containers = _vts_candidate_containers(tree)
    if not candidate_containers:
        return VtsSourceDiagnostic(
            rule_id=VTS_SOURCE_DIAGNOSTIC_RULE_ID,
            reason_code="no_candidate_containers",
            source_reason="VTS source XML contained no trailing section, entryIntoForce, or conclusion containers",
            source_statute=parent_id,
            source_excerpt=_vts_source_excerpt(xml_bytes),
        )
    if not any(form.encode("utf-8") in xml_bytes.lower() for form in FINLEX_REPEAL_FORMS):
        return None
    citation_re = _vts_parent_citation_re(parent_id)
    title_variants = _parent_title_variants(parent_title)
    for container in reversed(candidate_containers):
        paragraphs = container.findall(".//{*}paragraph")
        if not paragraphs:
            continue
        full_text = etree.tostring(container, method="text", encoding="unicode")
        if not finlex_repeal_has_operative_cue(full_text):
            continue
        has_citation = bool(citation_re.search(full_text)) if citation_re is not None else False
        title_start, _title_end = _find_parent_title_span(full_text, title_variants)
        if not has_citation and title_start < 0:
            continue
        return VtsSourceDiagnostic(
            rule_id=VTS_PARAGRAPHIZED_FRAGMENT_UNPARSED_RULE_ID,
            reason_code="paragraphized_repeal_fragment_unparsed",
            source_reason=(
                "VTS paragraphized repeal-like source mentioned the parent statute but no "
                "single paragraph yielded a lowerable repeal fragment; whole-container fallback was suppressed."
            ),
            source_statute=parent_id,
            source_excerpt=re.sub(r"\s+", " ", full_text).strip()[:240],
        )
    return None


# ---------------------------------------------------------------------------
# Fragment extraction helpers
# ---------------------------------------------------------------------------


# Enacting verbs of a transitional repeal clause. Genuine clauses use both
# passive ``kumotaan`` and active ``kumoaa`` (especially in older body
# provisions). Either form governs the parent reference that follows it. The
# same words can also occur as an ordinary subordinate-clause verb (for
# example ``... sovelletaan ..., jos tuomioistuin kumoaa ...``), where the
# parent reference comes first and must not be treated as a repeal.
_VTS_REPEAL_ENACT_RE = FINLEX_REPEAL_FORM_RE
_VTS_REPEAL_LIST_MARKER_RE = re.compile(
    r"(?:tämä\s+laki|tällä\s+lailla|sillä)\s+(?:kumotaan|kumoaa)\s*:\s*",
    re.IGNORECASE,
)
_CHAPTER_MARKER_RE = re.compile(r'(\d{1,4}\s{1,4}[a-z]|\d{1,4})\s{1,8}luvun\b', re.IGNORECASE)
# ``lukuun ottamatta`` / ``lukuunottamatta`` ("except") marks a saving exception.
_VTS_SAVING_EXCEPTION_MARK_RE = compile_classifier_regex(
    r"\blukuun\s*ottamatta\b", re.IGNORECASE,
    classifier_id="fi.vts.saving_exception_marker",
)
# Qualifiers that save, defer or condition part of a repeal sentence:
# ``kuitenkin siten, että …``, ``paitsi``, ``mikäli``, ``siltä osin``,
# ``edelleen``, ``… jää voimaan``, ``pysyy voimassa``, ``on voimassa``,
# ``… kumoaminen tulee voimaan``. These are prefilters: a qualifier that no
# production consumed withholds the clause; it never mints a target.
_VTS_SAVING_QUALIFIER_RE = compile_classifier_regex(
    r"\blukuun\s*ottamatta\b|\bkuitenkin\b|\bkuitenkaan\b|\bpaitsi\b|\bmikäli\b"
    r"|\bsiltä\s+osin\b|\bedelleen\b|\bjää(?:vät)?\b|\bpysy(?:y|vät)\b|\bvoimassa\b"
    r"|\bkumoaminen\b",
    re.IGNORECASE,
    classifier_id="fi.vts.saving_qualifier",
    enable_prefilter=False,  # Stream bounded sentence matches without copying a match population.
)
# A following sentence that keeps a named provision in force.
_VTS_RETENTION_RE = compile_classifier_regex(
    r"\bjää(?:vät)?\b[^.]{0,200}?\bvoimaan\b|\bpysy(?:y|vät)\s+voimassa\b|\b(?:on|ovat)\b[^.]{0,80}?\bvoimassa\b",
    re.IGNORECASE,
    classifier_id="fi.vts.retention",
)
_VTS_PROVISION_ADDRESS_RE = compile_classifier_regex(
    r"\d{1,4}\s?[a-z]?\s?(?:§|luku|luvun)", re.IGNORECASE,
    classifier_id="fi.vts.provision_address",
)
# A period that ends a sentence: not one inside a date or number such as ``1.1.2005``.
_VTS_SENTENCE_END_RE = compile_classifier_regex(
    r"\.(?=\s|$)",
    classifier_id="fi.vts.sentence_end",
    enable_prefilter=False,  # The caller streams all preceding punctuation in a bounded window.
)
_VTS_RETAIN_EXCEPT_RE = re.compile(
    r"\bjää(?:vät)?\s+(?:sen|niiden|lain|asetuksen|päätöksen)?\s*(.+?)\s+lukuun\s+ottamatta\s+voimaan\b",
    re.IGNORECASE,
)


def _vts_repeal_list_parents(section: etree._Element) -> set[etree._Element]:
    """Return structural parents that own a repeal paragraph list.

    Finlex has two equivalent list encodings.  Newer XML places a repeal
    marker in an ``intro`` beside its ``paragraph`` children; older XML (for
    example 1958/170) puts ``Tämä laki kumoaa:`` in one subsection and the
    numbered paragraphs in the immediately following subsection.  Both are
    source structure, not a cross-paragraph text guess: only an explicit
    marker and its structural list parent are admitted.
    """

    parents: set[etree._Element] = set()
    for intro in section.findall(".//{*}intro"):
        intro_text = etree.tostring(intro, method="text", encoding="unicode") or ""
        if finlex_repeal_has_operative_cue(intro_text):
            parent = intro.getparent()
            if parent is not None:
                parents.add(parent)

    for subsection in section.findall(".//{*}subsection"):
        marker_text = re.sub(
            r"\s+", " ", etree.tostring(subsection, method="text", encoding="unicode") or ""
        ).strip()
        if not _VTS_REPEAL_LIST_MARKER_RE.fullmatch(marker_text):
            continue
        # A marker subsection may itself contain the paragraphs, or the
        # numbered list may be the next sibling (the historical Finlex shape).
        if subsection.findall(".//{*}paragraph"):
            parents.add(subsection)
        sibling = subsection.getnext()
        if sibling is not None and sibling.findall(".//{*}paragraph"):
            parents.add(sibling)
    return parents


def _has_repeal_enactment_before(text: str, ref_start: int) -> bool:
    """Return True if an enacting repeal verb governs the parent reference.

    A genuine voimaantulo repeal reads ``… kumotaan/kumoaa … <parent ref> …``:
    the enacting verb precedes the parent citation/title within the same
    sentence.
    The false-positive shape is ``<parent ref> … sovelletaan …, jos … kumotaan
    …`` (an application/conditional clause) where the parent reference comes
    first and the repeal verb only appears later as a subordinate-clause verb.

    *ref_start* is the offset of the parent reference (citation or title) inside
    *text*. We accept the span only if a repeal verb occurs before
    *ref_start* with no sentence boundary (``.``) separating it from the
    reference.
    """
    if ref_start <= 0:
        return False
    before = text[:ref_start]
    last = None
    for m in _VTS_REPEAL_ENACT_RE.finditer(before):
        last = m
    if last is None:
        return False
    # No sentence boundary between the enacting verb and the parent reference.
    between = before[last.end() : ref_start]
    return "." not in between


@final
@dataclass(frozen=True, slots=True)
class _VtsFragmentAccount:
    """Every governed repeal clause for one parent, still unparsed.

    ``fragments`` are positive repeal targets. ``exception_clauses`` name a
    whole-law repeal whose excluded units cannot yet be complemented.
    ``unaccounted`` are governed clauses that produced no fragment.
    ``unparsed_savings`` are governed clauses whose targets were withheld
    because a ``lukuun ottamatta`` exception in them was not parsed.
    """

    fragments: tuple[str, ...] = ()
    exception_clauses: tuple[str, ...] = ()
    unaccounted: tuple[str, ...] = ()
    unparsed_savings: tuple[str, ...] = ()


def _vts_take_fragment(fragment: str, positive: list[str], exceptions: list[str]) -> None:
    """Keep a governed fragment, or withhold it when it is only an exception."""
    cleaned = fragment.strip()
    if not cleaned:
        return
    if _VTS_SAVING_EXCEPTION_MARK_RE.search(cleaned):
        exceptions.append(cleaned)
        return
    positive.append(cleaned)


def _xml_local_name(element: etree._Element) -> str:
    tag = element.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _vts_clause_regions(section: etree._Element) -> list[tuple[str, bool, bool]]:
    """List locally owned clauses before list-versus-inline dispatch.

    Each structural ``paragraph`` is its own clause. Its repeal-list authority
    is only the list parent that owns that paragraph. Text outside those
    paragraphs stays a separate clause, including another subsection of the
    same section. A list therefore cannot consume the rest of the section.
    """

    list_parents = _vts_repeal_list_parents(section)
    regions: list[tuple[str, bool, bool]] = []

    def add(text: str, under_list: bool, is_paragraph: bool) -> None:
        if text and text.strip():
            regions.append((text, under_list, is_paragraph))

    def walk(element: etree._Element) -> None:
        if not isinstance(element.tag, str):
            return
        if _xml_local_name(element) == "paragraph":
            parent = element.getparent()
            add(
                etree.tostring(element, method="text", encoding="unicode"),
                parent in list_parents,
                True,
            )
            return
        if element.find(".//{*}paragraph") is not None:
            if element.text:
                add(element.text, False, False)
            for child in element:
                walk(child)
                if child.tail:
                    add(child.tail, False, False)
            return
        add(etree.tostring(element, method="text", encoding="unicode"), False, False)

    walk(section)
    return regions


def _fragment_is_force_except(fragment: str) -> bool:
    """True when *fragment* is the retain-except family, not a whole-law exception."""
    lowered = fragment.lower()
    return (
        "lukuun ottamatta" in lowered
        and "voimaan" in lowered
        and re.search(r"\bjää", lowered) is not None
    )


@final
@dataclass(frozen=True, slots=True)
class _RetainExceptReading:
    """Excluded targets of ``jää ... lukuun ottamatta voimaan`` clauses.

    ``consumed_spans`` are the clause offsets these readings parsed, so a
    ``lukuun ottamatta`` mark outside them is known to be unparsed.
    """

    fragments: tuple[str, ...] = ()
    consumed_spans: tuple[tuple[int, int], ...] = ()


def _force_except_fragments_from_clause(
    text: str,
    citation_re: "re.Pattern[str]",
    title_variants: list[str],
) -> _RetainExceptReading:
    """Return excluded-target fragments from one ``jää ... lukuun ottamatta voimaan`` clause.

    The clause keeps its own citation or title. An ordinary repeal elsewhere
    in the same statute does not decide whether this clause is extracted.
    """
    empty = _RetainExceptReading()
    if "lukuun ottamatta" not in text.lower() or "voimaan" not in text.lower():
        return empty
    has_citation = bool(citation_re.search(text))
    title_start, title_end = _find_parent_title_span(text, title_variants)
    if not has_citation and title_start < 0:
        return empty

    offset = 0
    if has_citation:
        match = citation_re.search(text)
        if match is None:
            return empty
        offset = match.end()
    elif title_start >= 0:
        offset = title_end
    after = text[offset:]

    fragments: list[str] = []
    spans: list[tuple[int, int]] = []
    for match in _VTS_RETAIN_EXCEPT_RE.finditer(after):
        fragment = match.group(1).strip(" ,;")
        fragment = re.sub(r"\bmomenttia\b", "momentti", fragment, flags=re.IGNORECASE)
        fragment = re.sub(r"§:ää\b", "§", fragment)
        cleaned = re.sub(r"\s+", " ", fragment).strip()
        if cleaned:
            fragments.append(cleaned)
            spans.append((offset + match.start(), offset + match.end()))
    return _RetainExceptReading(fragments=tuple(fragments), consumed_spans=tuple(spans))


def _vts_sentence_window(plain: str, start: int, end: int) -> tuple[int, int]:
    """Return the sentence of *plain* that contains the span ``start:end``."""
    window_start = 0
    for match in _VTS_SENTENCE_END_RE.finditer(plain, 0, start):
        window_start = match.end()
    following = _VTS_SENTENCE_END_RE.search(plain, end)
    return window_start, following.end() if following is not None else len(plain)


def _unparsed_saving_exception_sentence(
    plain: str,
    anchors: list[tuple[int, int]],
    consumed_spans: tuple[tuple[int, int], ...],
) -> str:
    """Return the governing text whose saving or exception qualifier no production parsed.

    *anchors* are the parent citations, titles and retain-except readings that
    governed this clause. A qualifier in the governing sentence withholds the
    clause unless a retain-except reading consumed it. The following sentence
    withholds it only when it keeps a named provision in force (``Sen 7 § jää
    kuitenkin voimaan``); application rules, commencement of this act, and
    retention of decisions issued under the repealed act do not.
    """
    for anchor_start, anchor_end in anchors:
        window_start, window_end = _vts_sentence_window(plain, anchor_start, anchor_end)
        for mark in _VTS_SAVING_QUALIFIER_RE.finditer(plain, window_start, window_end):
            if not any(start <= mark.start() and mark.end() <= end for start, end in consumed_spans):
                return plain[window_start:window_end].strip()[:400]
        if window_end < len(plain):
            next_start, next_end = _vts_sentence_window(plain, window_end, window_end)
            following = plain[next_start:next_end]
            if _VTS_RETENTION_RE.search(following) and _VTS_PROVISION_ADDRESS_RE.search(following):
                return plain[window_start:next_end].strip()[:400]
    return ""


def _account_vts_clause(
    text: str,
    *,
    under_repeal_list: bool,
    is_paragraph: bool,
    citation_re: "re.Pattern[str]",
    title_variants: list[str],
    positive: list[str],
    exceptions: list[str],
    unaccounted: list[str],
    unparsed_savings: list[str],
) -> None:
    """Account one clause: targets, a whole-law exception, or an explicit miss.

    When a governing sentence of the clause carries a ``lukuun ottamatta``
    exception that no production parsed, the clause keeps none of its
    targets: repealing them could repeal the saved units too. That sentence
    is recorded in ``unparsed_savings``.
    """
    plain = re.sub(r"\s+", " ", text).strip()
    if is_paragraph:
        plain = re.sub(r"^\d+\)\s*", "", plain)
    if not plain:
        return

    positive_before = len(positive)
    before = len(positive) + len(exceptions)
    governed = False
    retain = _force_except_fragments_from_clause(plain, citation_re, title_variants)
    retain_fragments = retain.fragments
    anchors: list[tuple[int, int]] = list(retain.consumed_spans)
    if retain_fragments:
        governed = True
        positive.extend(retain_fragments)

    cite_matches = list(citation_re.finditer(plain))
    if is_paragraph:
        cite_matches = cite_matches[:1]
    citation_governed = False
    for cite_match in cite_matches:
        if not (under_repeal_list or _has_repeal_enactment_before(plain, cite_match.start())):
            continue
        citation_governed = True
        governed = True
        anchors.append(cite_match.span())
        fragment = _vts_extract_after_offset(plain, cite_match.end())
        if retain_fragments and _fragment_is_force_except(fragment):
            continue
        _vts_take_fragment(fragment, positive, exceptions)

    if not citation_governed:
        title_pos, title_end = _find_parent_title_span(plain, title_variants)
        if title_pos >= 0 and (under_repeal_list or _has_repeal_enactment_before(plain, title_pos)):
            governed = True
            anchors.append((title_pos, title_end))
            fragment = _vts_extract_after_parent_title(plain, title_variants)
            if not (retain_fragments and _fragment_is_force_except(fragment)):
                _vts_take_fragment(fragment, positive, exceptions)

    if governed and len(positive) + len(exceptions) == before:
        excerpt = plain[:240]
        if excerpt:
            unaccounted.append(excerpt)

    clause_targets = positive[positive_before:]
    if not any(scan_legal_addresses(fragment) for fragment in clause_targets):
        return
    saving_sentence = _unparsed_saving_exception_sentence(plain, anchors, retain.consumed_spans)
    if saving_sentence:
        del positive[positive_before:]
        unparsed_savings.append(saving_sentence)


def _voimaantulo_repeal_fragment_for_parent(
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str = "",
    *,
    parsed_source: Callable[[], _VtsParsedSource] | None = None,
) -> _VtsFragmentAccount:
    """Return every repeal clause fragment that targets *parent_id*.

    The governed clause population is fixed before list or inline dispatch.
    Each numbered item keeps its own list parent. Inline prose in another
    subsection of the same section keeps its own verb and citation. A
    retain-except clause is part of that population, not a fallback that runs
    only when every other clause missed. A governed clause that yields no
    fragment is returned in ``unaccounted`` instead of being dropped.
    """
    empty = _VtsFragmentAccount()
    if not parent_id:
        return empty
    citation_re = _vts_parent_citation_re(parent_id)
    if citation_re is None:
        return empty

    title_variants = _parent_title_variants(parent_title)

    tree = _resolve_vts_parsed_source(xml_bytes, parsed_source).tree
    if tree is None:
        return empty

    all_sections = _vts_candidate_containers(tree)
    if not all_sections:
        return empty

    positive: list[str] = []
    exceptions: list[str] = []
    unaccounted: list[str] = []
    unparsed_savings: list[str] = []

    for sec in all_sections:
        full_text = etree.tostring(sec, method="text", encoding="unicode")
        lowered = full_text.lower()
        has_repeal_cue = finlex_repeal_has_operative_cue(full_text)
        has_retain_except = "lukuun ottamatta" in lowered and "voimaan" in lowered
        if not has_repeal_cue and not has_retain_except:
            continue
        has_citation = bool(citation_re.search(full_text))
        title_start, _title_end = _find_parent_title_span(full_text, title_variants)
        if not has_citation and title_start < 0:
            continue
        for clause_text, under_list, is_paragraph in _vts_clause_regions(sec):
            _account_vts_clause(
                clause_text,
                under_repeal_list=under_list,
                is_paragraph=is_paragraph,
                citation_re=citation_re,
                title_variants=title_variants,
                positive=positive,
                exceptions=exceptions,
                unaccounted=unaccounted,
                unparsed_savings=unparsed_savings,
            )

    return _VtsFragmentAccount(
        fragments=tuple(positive),
        exception_clauses=tuple(exceptions),
        unaccounted=tuple(unaccounted),
        unparsed_savings=tuple(unparsed_savings),
    )


def _vts_extract_after_citation(text: str, citation_re: "re.Pattern[str]") -> str:
    """Extract the repeal-target fragment from *text* that follows the citation."""
    m = citation_re.search(text)
    if not m:
        return ""
    return _vts_extract_after_offset(text, m.end())


def _vts_extract_after_offset(text: str, offset: int) -> str:
    """Extract the repeal-target fragment that begins at *offset*.

    Truncates at the earliest of:
    - ``sellaisena kuin`` / ``sellaisina kuin`` (prior-amendment back-references)
    - semicolon ``;`` (item boundary in numbered lists)
    - another statute citation ``(NUM/YY)`` (inline prose format)
    - end of text

    Returns the cleaned fragment, or empty string if there is nothing useful.
    """
    if offset < 0 or offset > len(text):
        return ""
    after = text[offset:]
    # Collect all truncation points; take the earliest.
    cut_pos = len(after)

    # "sellaisena/sellaisina kuin"
    c1 = re.search(r"\bsellais(?:ena|ina)\s+kuin\b", after, re.IGNORECASE)
    if c1:
        cut_pos = min(cut_pos, c1.start())

    # Semicolon (item boundary)
    sc = after.find(";")
    if sc >= 0:
        cut_pos = min(cut_pos, sc)

    # Sentence boundary. Transitional repeal lists are sentence-bounded; if
    # we bleed into the following sentence, ordinary cross-references like
    # "4 §:n 2 momentissa" become false repeal targets.
    period = after.find(".")
    if period >= 0:
        cut_pos = min(cut_pos, period + 1)

    # Next explicit statute citation (NUM/YY or NUM/YYYY) — marks boundary
    # between inline-prose statute entries.
    next_cit = re.search(r"\(\s*\d+\s*/\s*\d{2,4}\s*\)", after)
    if next_cit:
        cut_pos = min(cut_pos, next_cit.start())

    # Statute name transition: "... annetun lain|asetuksen|päätöksen N ..."
    # In inline prose the target clause ends at a comma followed by a new
    # statute-name phrase like "ikääntyneen väestön ... annetun lain".
    # Detect by a comma followed by a genitive statute reference that has no
    # explicit citation — i.e., comma + text + "annetun lain/asetuksen".
    statute_name_transition = re.search(
        r",\s+[A-ZÄÖÅ][^,;(]*\bannetun\s+(?:[a-zäöå]+(?:lain|asetuksen|päätöksen|päätös)|lain|asetuksen|päätöksen|päätös)\b",
        after,
        re.IGNORECASE,
    )
    if statute_name_transition:
        cut_pos = min(cut_pos, statute_name_transition.start())

    # Same transition but joined by "ja" instead of comma:
    # "11 § ja sosiaalihuollon ... annetun lain 24 §"
    # The "ja" must follow a § reference (not mid-word) to avoid false matches
    # on "ja" inside statute titles.
    # IMPORTANT: first char after "ja " must be a letter (not a digit) so that
    # numeric-list continuations like "43 ja 45–47 kohta sekä X annetun asetuksen"
    # are not mistaken for a statute-name transition.
    ja_statute_transition = re.search(
        r"\s+ja\s+[a-zäöå][^,;(]*\bannetun\s+(?:[a-zäöå]+(?:lain|asetuksen|päätöksen|päätös)|lain|asetuksen|päätöksen|päätös)\b",
        after,
        re.IGNORECASE,
    )
    if ja_statute_transition:
        cut_pos = min(cut_pos, ja_statute_transition.start())

    return after[:cut_pos].strip()


def _vts_extract_after_parent_title(text: str, title_variants: list[str]) -> str:
    """Extract repeal-target fragment that follows a bare parent-title mention."""
    norm_text = re.sub(r"\s+", " ", text).strip()
    start, end = _find_parent_title_span(norm_text, title_variants)
    if start < 0:
        return ""
    after = norm_text[end:]
    # Do not treat references to an amendment act of the parent statute as a
    # repeal of the parent itself, e.g. "X- lain 6 §:n muuttamisesta annettu laki".
    if re.match(
        r"\s+\d+\s*[a-z]?\s*§(?::n|\b)[^.;]{0,80}\bmuuttamisesta\s+annettu\s+(?:laki|asetus|päätöksen|päätös)\b",
        after,
        re.IGNORECASE,
    ):
        return ""
    # The matched parent title can be embedded inside the *name of an amending
    # law* that the clause repeals, e.g.
    #   "kumotaan laki <parent title> annetun lain 13 §:n muuttamisesta (679/2022)".
    # Here the matched title is in genitive ("<parent> annetun lain") and the
    # "N §:n muuttamisesta" belongs to the amending law's own title, terminated
    # by that amending law's separate citation "(XXXX/YYYY)" (or by the literal
    # "annettu laki" form). The "§" is part of the repealed law's name, not a
    # master section, so this is NOT a repeal of the master statute's section N.
    if re.match(
        r"\s+(?:annetun\s+lain\s+)?\d+\s*[a-z]?\s*§(?::n|\b)"
        r"[^.;]{0,80}\bmuuttamisesta\s+(?:\(\s*\d+\s*/\s*\d{2,4}\s*\)|annettu\s+laki)",
        after,
        re.IGNORECASE,
    ):
        return ""
    cut_pos = len(after)

    c1 = re.search(r"\bsellais(?:ena|ina)\s+kuin\b", after, re.IGNORECASE)
    if c1:
        cut_pos = min(cut_pos, c1.start())
    sc = after.find(";")
    if sc >= 0:
        cut_pos = min(cut_pos, sc)
    period = after.find(".")
    if period >= 0:
        cut_pos = min(cut_pos, period + 1)
    next_cit = re.search(r"\(\s*\d+\s*/\s*\d{2,4}\s*\)", after)
    if next_cit:
        cut_pos = min(cut_pos, next_cit.start())
    statute_name_transition = re.search(
        r",\s+[A-ZÄÖÅa-zäöå][^,;(]*\bannetun\s+(?:[a-zäöå]+(?:lain|asetuksen|päätöksen|päätös)|lain|asetuksen|päätöksen|päätös)\b",
        after,
        re.IGNORECASE,
    )
    if statute_name_transition:
        cut_pos = min(cut_pos, statute_name_transition.start())
    ja_statute_transition = re.search(
        r"\s+ja\s+[a-zäöå0-9][^,;(]*\bannetun\s+(?:[a-zäöå]+(?:lain|asetuksen|päätöksen|päätös)|lain|asetuksen|päätöksen|päätös)\b",
        after,
        re.IGNORECASE,
    )
    if ja_statute_transition:
        cut_pos = min(cut_pos, ja_statute_transition.start())
    return after[:cut_pos].strip()


def _expand_section_range_vts(start: str, end: str) -> list[str]:
    """Expand a section range for voimaantulo repeal extraction.

    Handles both numeric ranges (``"12"`` – ``"14"`` → ``["12","13","14"]``)
    and same-base letter-suffix ranges (``"33a"`` – ``"33c"`` → ``["33a","33b","33c"]``).
    Returns ``[start]`` unchanged for ranges that don't match either pattern.
    """
    # Pure numeric range
    if start.isdigit() and end.isdigit():
        s, e = int(start), int(end)
        if s <= e:
            return [str(i) for i in range(s, e + 1)]
        return [start]
    # Letter-suffix range: same numeric base, single letters differ (e.g. "33a"–"33c")
    m_start = re.fullmatch(r"(\d+)([a-z])", start, re.IGNORECASE)
    m_end = re.fullmatch(r"(\d+)([a-z])", end, re.IGNORECASE)
    if m_start and m_end and m_start.group(1) == m_end.group(1):
        base = m_start.group(1)
        s_chr = m_start.group(2).lower()
        e_chr = m_end.group(2).lower()
        if ord(s_chr) <= ord(e_chr):
            return [f"{base}{chr(c)}" for c in range(ord(s_chr), ord(e_chr) + 1)]
    return [start]


# ---------------------------------------------------------------------------
# Main extraction function
# ---------------------------------------------------------------------------


def _append_vts_fragment_ops(
    fragment: str,
    *,
    parent_id: str,
    ops: list[AmendmentOp],
    op_sources: list[str],
    seen_labels: set[tuple[str, int | None, str | None, str | None] | str],
    skipped_targets_out: list[VtsSkippedTarget],
    chapter_scoped_address_blocks: Callable[
        [str], list[tuple[str | None, list[ParsedLegalAddress]]]
    ],
) -> None:
    """Lower one clause fragment. Unsupported targets stay on the skipped lane."""
    for addr in scan_legal_addresses(fragment):
        if addr.chapter is None:
            continue
        norm = addr.chapter
        if norm and norm not in seen_labels:
            seen_labels.add(norm)
            ops.append(
                AmendmentOp(
                    op_id=f"vts_repeal_L_{norm}",
                    op_type=OpType.REPEAL,
                    **fi_chapter_target(norm),
                    scope_confidence=ScopeConfidence(
                        tag=_VTS_SCOPE_WITNESS_TAG,
                        source=ScopeResolutionSource.EXPLICIT_CHUNK,
                        confidence=ScopeResolutionConfidence.EXPLICIT,
                        resolved_chapter=norm,
                    ),
                    voimaantulo_repeal=True,
                    witness_rule_id=FI_VTS_VOIMAANTULO_REPEAL_RULE_ID,
                )
            )
            op_sources.append(fragment)

    fragment_has_kohta_only = bool(
        re.search(r"\bkohta\b", fragment, re.IGNORECASE)
        and not re.search(r"\bmomentin?\b", fragment, re.IGNORECASE)
    )
    for _block_chapter, addresses in chapter_scoped_address_blocks(fragment):
        for addr in addresses:
            if addr.chapter is not None and not addr.section:
                continue
            if addr.special:
                _record_vts_skipped_target(
                    skipped_targets_out,
                    reason_code="unsupported_special_target",
                    source_reason="VTS repeal target names a facet; the extractor will not widen it into a whole-section repeal.",
                    source_statute=parent_id,
                    source_excerpt=fragment,
                    addr=addr,
                )
                continue
            if addr.subitem is not None:
                _record_vts_skipped_target(
                    skipped_targets_out,
                    reason_code="unsupported_subitem_target",
                    source_reason="VTS repeal target reaches alakohta depth; AmendmentOp has no subitem carrier, so no broader repeal was emitted.",
                    source_statute=parent_id,
                    source_excerpt=fragment,
                    addr=addr,
                )
                continue
            if not addr.section:
                _record_vts_skipped_target(
                    skipped_targets_out,
                    reason_code="standalone_target_without_section",
                    source_reason="VTS repeal target lacks section context; the extractor will not infer a host section.",
                    source_statute=parent_id,
                    source_excerpt=fragment,
                    addr=addr,
                )
                continue
            if fragment_has_kohta_only and addr.subsection is None and addr.item is None:
                _record_vts_skipped_target(
                    skipped_targets_out,
                    reason_code="unsafe_kohta_only_bare_section_parse",
                    source_reason="VTS fragment mentions kohta without momentti but parsed as a bare section; whole-section repeal suppressed.",
                    source_statute=parent_id,
                    source_excerpt=fragment,
                    addr=addr,
                )
                continue
            dedup_key = (
                addr.section,
                addr.subsection,
                addr.item,
                addr.chapter,
            )
            if dedup_key not in seen_labels:
                seen_labels.add(dedup_key)
                ops.append(
                    AmendmentOp(
                        op_id=(
                            f"vts_repeal_P_{addr.section}"
                            + (f"_L{addr.chapter}" if addr.chapter is not None else "")
                            + (f"_m{addr.subsection}" if addr.subsection is not None else "")
                            + (f"_k{addr.item}" if addr.item is not None else "")
                        ),
                        op_type=OpType.REPEAL,
                        **fi_section_target(
                            addr.section,
                            chapter=addr.chapter,
                            subsection=addr.subsection,
                            item=addr.item,
                        ),
                        scope_confidence=ScopeConfidence(
                            tag=_VTS_SCOPE_WITNESS_TAG,
                            source=ScopeResolutionSource.EXPLICIT_CHUNK,
                            confidence=ScopeResolutionConfidence.EXPLICIT,
                            resolved_chapter=addr.chapter,
                        ),
                        voimaantulo_repeal=True,
                        witness_rule_id=FI_VTS_VOIMAANTULO_REPEAL_RULE_ID,
                    )
                )
                op_sources.append(fragment)


def extract_voimaantulo_repeals(
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str = "",
    skipped_targets_out: list[VtsSkippedTarget] | None = None,
    source_diagnostics_out: list[VtsSourceDiagnostic] | None = None,
    *,
    parsed_tree: etree._Element | None = None,
) -> list[AmendmentOp]:
    """Extract repeal operations from voimaantulosäännös (transitional provisions).

    Back-compat shim over :func:`extract_voimaantulo_repeals_partition`. The
    partition is the canonical conserving carrier; this shim drains its
    ``skipped_targets`` / ``source_diagnostics`` lanes into the legacy out-params
    (the production replay ledger reads them) and returns the accepted ops. The
    drain is the single emission path — the typed records are forwarded from the
    partition, never re-derived, so no double-emit occurs.

    Returns a (possibly empty) list of ``AmendmentOp`` objects. All returned ops
    carry ``op_type='REPEAL'`` and typed ``voimaantulo_repeal=True`` provenance.
    """
    partition = extract_voimaantulo_repeals_partition(
        xml_bytes,
        parent_id,
        parent_title=parent_title,
        parsed_tree=parsed_tree,
    )
    if skipped_targets_out is not None:
        skipped_targets_out.extend(partition.skipped_targets)
    if source_diagnostics_out is not None:
        source_diagnostics_out.extend(partition.source_diagnostics)
    return list(partition.accepted())


def extract_voimaantulo_repeals_partition(
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str = "",
    *,
    parsed_tree: etree._Element | None = None,
) -> VtsRepealPartition:
    """Extract voimaantulosäännös repeals as a conserving partition.

    When a new law repeals provisions of another statute via a transitional
    provision section (``Tällä lailla kumotaan …``), the johtolause just says
    ``säädetään:`` with no op keywords.  This function searches the last
    sections of the amendment XML for such repeal clauses, filters by the
    parent statute citation, and returns the corresponding ``AmendmentOp``
    objects in the partition's accepted lane.

    Whole-section (``N §``), chapter (``N luku``), and subsection/item targets
    parsed by the shared Finnish address parser are extracted. Sub-item
    (alakohta) depth is still skipped here until the shared late-waist target
    model grows a dedicated carrier for it.

    This is a QUIRKS-mode feature: the caller should gate it behind
    ``strict_profile is None``.

    Conservation (Filter conservation audit): unsupported or unsafe parsed targets are routed to
    the partition's ``skipped_targets`` lane (typed ``VtsSkippedTarget``), and
    unreadable / structurally empty source shapes to ``source_diagnostics``
    (typed ``VtsSourceDiagnostic``), instead of disappearing silently. The
    accepted op set is byte-identical to the previous return value.
    """
    skipped_targets: list[VtsSkippedTarget] = []
    source_diagnostics: list[VtsSourceDiagnostic] = []
    skipped_targets_out = skipped_targets
    source_diagnostics_out = source_diagnostics
    # Fragment search and the miss diagnostic read the same bytes. Parse once.
    # A caller that already holds ``parse_corpus_xml(xml_bytes)`` passes that
    # tree; a different pin or newer bytes must not be substituted here.
    parsed = _VtsParsedSource.from_tree(parsed_tree) if parsed_tree is not None else None

    def _parsed_source() -> _VtsParsedSource:
        nonlocal parsed
        if parsed is None:
            parsed = _VtsParsedSource.from_bytes(xml_bytes)
        return parsed

    if not _source_may_contain_vts_repeal(xml_bytes):
        diagnostic = _classify_vts_source_diagnostic(
            xml_bytes,
            parent_id,
            parent_title,
            parsed_source=_parsed_source,
        )
        if diagnostic is not None:
            source_diagnostics_out.append(diagnostic)
        return _vts_partition([], skipped_targets, source_diagnostics)

    account = _voimaantulo_repeal_fragment_for_parent(
        xml_bytes,
        parent_id,
        parent_title=parent_title,
        parsed_source=_parsed_source,
    )
    for clause in account.exception_clauses:
        source_diagnostics_out.append(
            VtsSourceDiagnostic(
                rule_id=VTS_COMPLEMENT_UNRESOLVED_RULE_ID,
                reason_code="whole_law_repeal_complement_unresolved",
                source_reason=(
                    "VTS repeal excludes named units from a whole-law repeal. "
                    "The complement cannot be represented, so the excluded units were not repealed."
                ),
                source_statute=parent_id,
                source_excerpt=clause[:240],
            )
        )
    for clause in account.unparsed_savings:
        source_diagnostics_out.append(
            VtsSourceDiagnostic(
                rule_id=VTS_SAVING_EXCEPTION_UNPARSED_RULE_ID,
                reason_code="saving_exception_unparsed",
                source_reason=(
                    "VTS repeal clause carries a saving or exception qualifier that was not parsed. "
                    "Its targets were not repealed, because the repeal could include the saved units."
                ),
                source_statute=parent_id,
                source_excerpt=clause,
                blocking=True,
                strict_disposition="block",
            )
        )
    for clause in account.unaccounted:
        source_diagnostics_out.append(
            VtsSourceDiagnostic(
                rule_id=VTS_CLAUSE_UNACCOUNTED_RULE_ID,
                reason_code="operative_repeal_clause_unaccounted",
                source_reason=(
                    "VTS repeal clause governed this parent statute but produced no target fragment."
                ),
                source_statute=parent_id,
                source_excerpt=clause[:240],
            )
        )
    positive_fragments = list(account.fragments)
    if not positive_fragments and not source_diagnostics:
        diagnostic = _classify_vts_source_diagnostic(
            xml_bytes,
            parent_id,
            parent_title,
            parsed_source=_parsed_source,
        )
        if diagnostic is not None:
            source_diagnostics_out.append(diagnostic)
        return _vts_partition([], skipped_targets, source_diagnostics)

    ops: list[AmendmentOp] = []
    op_sources: list[str] = []
    seen_labels: set[tuple[str, int | None, str | None, str | None] | str] = set()

    def _chapter_scoped_address_blocks(text: str) -> list[tuple[str | None, list[ParsedLegalAddress]]]:
        markers = list(_CHAPTER_MARKER_RE.finditer(text))
        if not markers:
            return [(None, scan_legal_addresses(text))]

        blocks: list[tuple[str | None, str]] = []
        if markers[0].start() > 0:
            preamble = text[:markers[0].start()]
            blocks.append((None, preamble))
        for i, marker in enumerate(markers):
            chapter_label = re.sub(r"\s+", "", marker.group(1).strip()).lower()
            block_start = marker.end()
            block_end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
            blocks.append((chapter_label, text[block_start:block_end]))

        out: list[tuple[str | None, list[ParsedLegalAddress]]] = []
        for chapter_label, block_text in blocks:
            parsed: list[ParsedLegalAddress] = []
            for addr in scan_legal_addresses(block_text):
                if chapter_label is not None and addr.chapter is None and addr.section:
                    parsed.append(dc_replace(addr, chapter=chapter_label))
                else:
                    parsed.append(addr)
            out.append((chapter_label, parsed))
        return out

    for fragment in positive_fragments:
        skipped_before = len(skipped_targets)
        ops_before = len(ops)
        _append_vts_fragment_ops(
            fragment,
            parent_id=parent_id,
            ops=ops,
            op_sources=op_sources,
            seen_labels=seen_labels,
            skipped_targets_out=skipped_targets_out,
            chapter_scoped_address_blocks=_chapter_scoped_address_blocks,
        )
        if len(ops) == ops_before and len(skipped_targets) == skipped_before:
            source_diagnostics_out.append(
                VtsSourceDiagnostic(
                    rule_id=VTS_CLAUSE_UNACCOUNTED_RULE_ID,
                    reason_code="operative_repeal_clause_unaccounted",
                    source_reason=(
                        "VTS repeal clause governed this parent statute but none of its "
                        "targets could be lowered."
                    ),
                    source_statute=parent_id,
                    source_excerpt=fragment[:240],
                )
            )

    for sequence, (op, raw_text) in enumerate(zip(ops, op_sources, strict=True)):
        path = _vts_target_path(op)
        op.lo = LegalOperation(
            op_id=op.op_id,
            sequence=sequence,
            action=StructuralAction.REPEAL,
            target=LegalAddress(path=tuple(path)),
            source=OperationSource(
                statute_id=parent_id,
                title=parent_title,
                raw_text=raw_text,
            ),
            witness_rule_id=FI_VTS_VOIMAANTULO_REPEAL_RULE_ID,
            parse_witness=ParseWitness(
                rule_id=FI_VTS_VOIMAANTULO_REPEAL_RULE_ID,
            ),
            scope_confidence=op.scope_confidence,
        )

    return _vts_partition(ops, skipped_targets, source_diagnostics)


def _vts_partition(
    ops: list[AmendmentOp],
    skipped_targets: list[VtsSkippedTarget],
    source_diagnostics: list[VtsSourceDiagnostic],
) -> VtsRepealPartition:
    """Assemble the conserving VTS partition from the accumulated lanes."""
    residuals = tuple(
        Residual(
            kind="out_of_scope",
            reason=f"{skip.reason_code}: {skip.source_reason}",
            scope=f"{skip.source_statute}:section:{skip.target_section}",
            text=skip.source_excerpt,
            blocking=skip.blocking,
        )
        for skip in skipped_targets
    ) + tuple(
        Residual(
            kind="benign_uninterpreted",
            reason=f"{diag.reason_code}: {diag.source_reason}",
            scope=f"{diag.source_statute}:source",
            source_unit_id=diag.source_statute,
            text=diag.source_excerpt,
            blocking=diag.blocking,
        )
        for diag in source_diagnostics
    )
    return VtsRepealPartition(
        filter_result=FilterResult(accepted_items=tuple(ops)),
        residuals=residuals,
        skipped_targets=tuple(skipped_targets),
        source_diagnostics=tuple(source_diagnostics),
    )


# ---------------------------------------------------------------------------
# Wrapper helpers (gated by strict_profile)
# ---------------------------------------------------------------------------


def extract_vts_cross_statute_repeals(
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str,
    strict_profile: "StrictProfile | None",
    skipped_targets_out: list[VtsSkippedTarget] | None = None,
) -> list[AmendmentOp] | None:
    """Heuristic #38: VTS cross-statute repeal.

    This is source-local repeal recovery, so it is safe in both strict and
    quirks replay modes. ``strict_profile`` is retained for API compatibility.
    """
    if parent_id:
        return extract_voimaantulo_repeals(
            xml_bytes,
            parent_id,
            parent_title=parent_title,
            skipped_targets_out=skipped_targets_out,
        )
    return None


def extract_vts_repeals_fallback(
    johto: str,
    xml_bytes: bytes,
    parent_id: str,
    parent_title: str,
    strict_profile: "StrictProfile | None",
    skipped_targets_out: list[VtsSkippedTarget] | None = None,
) -> list[AmendmentOp] | None:
    """Heuristic #37: voimaantulosäännös repeal extraction.

    This handles section 1 / entry-into-force repeal clauses that do not use a
    normal operative johtolause. The extraction is source-local, so it is
    available in both strict and quirks replay modes.
    """
    if any(kw in johto.lower() for kw in _VTS_OP_KEYWORDS):
        return None
    if parent_id:
        return extract_voimaantulo_repeals(
            xml_bytes,
            parent_id,
            parent_title=parent_title,
            skipped_targets_out=skipped_targets_out,
        )
    return None
