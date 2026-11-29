"""backrefs — the unresolved back-reference / anaphora recognizer family.

The recognizer family for the anaphoric back-reference a Finnish amendment verb
group lists *after* a complete prior target batch, pointing at the
last-mentioned section(s) without re-naming them:

  * ``mainitun pykälän [sub_ref ...]`` / ``mainittu pykälä`` — singular
    (``mainitun`` / ``mainittu``).
  * ``mainittujen pykälien [sub_ref ...]`` / ``mainitut pykälät`` — plural.

It emits one frozen ``SurfaceBackRef`` byte-identically to the old
the retired surface parser driver's BACKREF continuation arm (the node-emitting site, NOT
the inline ``§:n numero N:ksi ja mainitun pykälän …`` renumber-tail site, which
the section family already reproduces as a ``renumber_backref_clause``
``SurfaceTargetRef``).  A ``SurfaceBackRef`` records the anaphor's arity and its
sub-references; it does NOT resolve which preceding section it refers to — that
is deferred to a post-parse pass.

Two enforced layers (per the rewrite contract):

  * a LOUD recognizer — a pure function over a ``_Scan`` cursor returning a
    structured intermediate (``ParsedBackRef``) carrying the span, the arity, and
    the raw sub-references.  Built on the same scanner substrate as the section
    family (it reuses ``_sub_ref`` / ``_sep`` verbatim); no frozen-node
    construction.
  * a thin emitter (``emit_backref_nodes``) turning the intermediate into the
    single frozen ``SurfaceBackRef`` node with its witness.

This is an ENTANGLED tail family.  ``SurfaceBackRef`` is only ever emitted as a
CONTINUATION arm inside a verb group's target list, never standalone: the old
parser does not read a leading bare ``mainitun pykälän …`` as a target (such a
clause parses to an empty verb group).  The recognizer entry is therefore the
``BACKREF`` token AFTER the driver has consumed the preceding list separator; the
witness span START (which the old parser anchors at the loop-iteration position,
i.e. BEFORE that separator) is owned by the driver, exactly as the heading
``VALIOTSIKKO`` backref's span is — see ``recognize_valiotsikko_ref`` and the
validation driver, which records ``saved`` before the separator and rewrites the
span.  Full-clause parity is thus a driver-integration concern; here the family
is validated at the recognizer/helper level against the old parser's helpers.

Determiner-anaphor INSERT arms (``sanottuun/mainittuun pykälään uusi …``) and
provenance anaphora (``mainitussa … asetuksessa``) are NOT this family — they
emit insertions / are skipped as provenance spans, respectively, and are out of
scope here.
"""

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.finland.johtolause.grammar.containers import ParsedContainer

from lawvm.core.recognizer import Span
from lawvm.finland.johtolause.lexicon import cat
from lawvm.finland.johtolause.grammar.sections import (
    ParsedSection,
    SubRef,
    _Scan,
    _read,
    _sep,
    _sub_ref,
    _to_surface_sub_refs,
    emit_section_nodes,
    recognize_section_ref,
)
from lawvm.finland.johtolause.surface_model import (
    BackRefArity,
    SurfaceBackRef,
    SurfaceNode,
    SurfaceWitness,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionObservationContext,
)

# ---------------------------------------------------------------------------
# Atomic token matchers.
# ---------------------------------------------------------------------------
_BACKREF = cat("BACKREF")
_PYKALA = cat("PYKALA")
_LUKU = cat("LUKU")
_OSA = cat("OSA")

# The singular anaphoric determiners (faithful to the old driver's
# ``t2.text.lower() in ("mainitun", "mainittu")`` arity test).  Every other
# BACKREF determiner (``mainittujen`` / ``mainitut``) is plural.
_SINGULAR_DETERMINERS = frozenset({"mainitun", "mainittu"})

# ---------------------------------------------------------------------------
# Recognized back-reference (the intermediate the emitter consumes).
# ---------------------------------------------------------------------------


class BackRefForm(Enum):
    """Which back-reference production matched."""

    SINGULAR = "singular"  # mainitun pykälän … / mainittu pykälä
    PLURAL = "plural"  # mainittujen pykälien … / mainitut pykälät


_FORM_RULE_ID: dict[BackRefForm, str] = {
    BackRefForm.SINGULAR: "fi.backref_singular",
    BackRefForm.PLURAL: "fi.backref_plural",
}

_FORM_ARITY: dict[BackRefForm, BackRefArity] = {
    BackRefForm.SINGULAR: BackRefArity.SINGULAR,
    BackRefForm.PLURAL: BackRefArity.PLURAL,
}


@dataclass(frozen=True, slots=True)
class ParsedBackRef:
    """A recognized back-reference: form + span + raw sub-references.

    Architecture-neutral: carries only what the recognizer saw — the matched
    span, the arity (from the BACKREF determiner), and the sub-reference list
    (empty-singleton ``SubRef()`` meaning whole section).  The emitter turns this
    into the single frozen ``SurfaceBackRef`` node.
    """

    form: BackRefForm
    span: Span
    subs: tuple[SubRef, ...] = ()


def backref_rule_id(parsed: ParsedBackRef) -> str:
    """The witness ``rule_id`` the emitter attaches for a recognized backref."""
    return _FORM_RULE_ID[parsed.form]


# ---------------------------------------------------------------------------
# Recognizer (pure function over the cursor; None rewinds).
# ---------------------------------------------------------------------------


def recognize_backref(scan: _Scan, chapter: str = "", part: str = "") -> ParsedBackRef | None:
    """Recognize ``BACKREF PYKALA [sub_ref ...]`` — an anaphoric back-reference.

    Faithful to the retired surface parser's ``_parse_backref_continuation`` plus the driver's
    arity test: the BACKREF determiner fixes the arity (``mainitun`` /
    ``mainittu`` = singular, else plural), ``pykälän``/``pykälä``/``pykälien``/
    ``pykälät`` is consumed, then the trailing sub-references (with the same
    kohta-level trailing-facet distribution the section path applies).  An absent
    sub-reference becomes a single whole-section ``SubRef()``.

    The recognizer entry is the ``BACKREF`` token; any preceding list separator
    is the driver's to consume (and to fold into the witness span START), exactly
    as the heading ``VALIOTSIKKO`` backref — see the validation driver, which
    records ``saved`` before the separator and rewrites the span.  Returns
    ``None`` (rewinding ``scan``) on no match.
    """
    start = scan.pos
    det = _read(scan, _BACKREF)
    if det is None:
        return None
    is_singular = (det.text or "").lower() in _SINGULAR_DETERMINERS
    if _read(scan, _PYKALA) is None:
        scan.goto(start)
        return None

    subs = _sub_ref(scan)
    # Additional sub-refs joined by separators (faithful to the old
    # continuation's separator-joined sub-ref loop).
    if subs:
        while True:
            saved2 = scan.pos
            if _sep(scan) is None:
                break
            more = _sub_ref(scan)
            if more:
                subs.extend(more)
            else:
                scan.goto(saved2)
                break
    if not subs:
        subs = [SubRef()]  # whole section ("mainittu pykälä")

    subs = _distribute_trailing_kohta_facet(subs)

    form = BackRefForm.SINGULAR if is_singular else BackRefForm.PLURAL
    return ParsedBackRef(form=form, span=Span(start, scan.pos), subs=tuple(subs))


def _distribute_trailing_kohta_facet(subs: list[SubRef]) -> list[SubRef]:
    """Distribute a trailing kohta-level facet over preceding same-depth arms.

    Faithful to the tail of ``_parse_backref_continuation`` (the same logic the
    section path applies): when the last sub-ref carries both a facet and an
    item, that facet is copied onto every preceding facet-less item-bearing arm.
    """
    if len(subs) > 1 and subs[-1].facet is not None and subs[-1].item:
        trailing_facet = subs[-1].facet
        return [
            SubRef(momentti=sr.momentti, item=sr.item, facet=trailing_facet)
            if i < len(subs) - 1 and sr.facet is None and sr.item
            else sr
            for i, sr in enumerate(subs)
        ]
    return subs


# ---------------------------------------------------------------------------
# Chapter-backref resumption: "mainitun luvun <section_ref>".
#
# Unlike the section backref (which emits a SurfaceBackRef anaphor), the chapter
# backref RESUMES a previously-named chapter and names section target(s) under
# it: it consumes "BACKREF LUKU" and then a normal section reference, which is
# emitted as ordinary section target(s) scoped to the resumed chapter — exactly
# as the old parser's _parse_chapter_backref_target delegates to _section_ref
# with the inherited chapter context.  The witness is therefore the section
# family's own (fi.section_ref), not a backref id; the BACKREF + LUKU prefix is
# consumed but never carries its own node.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedChapterBackref:
    """A recognized ``mainitun luvun <section_ref>`` chapter resumption.

    Carries the consumed prefix span (BACKREF + LUKU) and the inner
    ``ParsedSection`` for the section reference that follows; the emitter scopes
    that section to the resumed chapter (supplied by the driver from the
    last-named chapter context) via the section family's own emitter.
    """

    prefix_span: Span
    inner_section: ParsedSection


def recognize_chapter_backref(scan: _Scan) -> ParsedChapterBackref | None:
    """Recognize ``BACKREF LUKU <section_ref>`` — a chapter-backref resumption.

    Faithful to the retired surface parser's ``_parse_chapter_backref_target``: consume the
    anaphoric determiner (``mainitun``) and ``luvun``, then a section reference.
    The recognized chapter is the inherited (last-named) chapter, which the
    driver supplies at EMIT time (not stored here — the recognizer is pure over
    the cursor).  Returns ``None`` (rewinding ``scan``) if the prefix or the
    trailing section reference does not match.

    NB: the driver must already hold a non-empty resumed chapter context for this
    arm to be legal (the old parser declines ``mainitun luvun`` when no prior
    chapter was named); that gating is the driver's, mirroring the old
    ``if not chapter: return None`` guard.
    """
    start = scan.pos
    if _read(scan, _BACKREF) is None:
        return None
    if _read(scan, _LUKU) is None:
        scan.goto(start)
        return None
    prefix_end = scan.pos
    inner = recognize_section_ref(scan)
    if inner is None:
        scan.goto(start)
        return None
    return ParsedChapterBackref(
        prefix_span=Span(start, prefix_end),
        inner_section=inner,
    )


def emit_chapter_backref_nodes(
    parsed: ParsedChapterBackref,
    chapter: str = "",
    part: str = "",
    *,
    observation: SourceExpressionObservationContext | None = None,
) -> list[SurfaceNode]:
    """Emit the resumed section target(s) scoped to the named chapter.

    ``chapter`` is the resumed (last-named) chapter the driver carries forward;
    ``part`` the inherited part.  The section family's emitter applies them as
    inherited context, so the nodes carry ``fi.section_ref`` witnesses scoped to
    the resumed chapter — byte-identical to the old parser's delegation to
    ``_section_ref(s, verb, chapter, part=part)``.
    """
    active_observation = (
        observation
        if observation is not None
        else SourceExpressionObservationContext(
            observer=None,
            action=None,
            forward_sections_to_population=False,
        )
    )
    return emit_section_nodes(
        parsed.inner_section,
        chapter=chapter,
        part=part,
        observation=active_observation,
    )


# ---------------------------------------------------------------------------
# Part-backref resumption: "mainitun osan <section_ref | chapter_ref>".
#
# After a whole-part target, a ``mainitun osan 1 luvun 1 §:n numero 136:ksi``
# clause introduces new scoped section (or part-scoped chapter) targets under the
# same source part — faithful to the old ``_parse_part_backref_target``, which
# delegates to ``_section_ref(s, verb, chapter, part=part)`` and, on no section,
# ``_chapter_ref(s, verb, part=part)``. The BACKREF + OSA prefix is consumed but
# carries no node; the inner reference's own witness id stands.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedPartBackref:
    """A recognized ``mainitun osan <section_ref | chapter_ref>`` resumption.

    Carries the consumed prefix span (BACKREF + OSA) and the inner reference —
    either a ``ParsedSection`` (the section form) or a ``ParsedContainer`` (the
    part-scoped chapter form); the emitter scopes it to the resumed part.
    """

    prefix_span: Span
    inner_section: ParsedSection | None
    inner_chapter: "ParsedContainer | None"


def recognize_part_backref(scan: _Scan, part: str = "") -> ParsedPartBackref | None:
    """Recognize ``BACKREF OSA <section_ref | chapter_ref>`` — a part resumption.

    Faithful to the retired surface parser's ``_parse_part_backref_target``: consume the
    anaphoric determiner (``mainitun``) and ``osan``, then a section reference; on
    no section, a chapter reference. The resumed ``part`` is the inherited
    (last-named) part the driver supplies. It is applied to the *section* form at
    EMIT time (the section emitter accepts inherited part); the *chapter* fallback
    captures it during recognition (``_chapter_ref(... part=part)``), so it is
    threaded here for that arm. The old parser declines ``mainitun osan`` when no
    prior part was named (``if not part``), so the driver only dispatches this arm
    with a non-empty part context. Returns ``None`` (rewinding ``scan``) if the
    prefix or both inner forms fail.
    """
    from lawvm.finland.johtolause.grammar.containers import (
        ContainerForm,
        recognize_chapter_ref,
    )

    start = scan.pos
    if _read(scan, _BACKREF) is None:
        return None
    if _read(scan, _OSA) is None:
        scan.goto(start)
        return None
    prefix_end = scan.pos
    inner_section = recognize_section_ref(scan)
    if inner_section is not None:
        return ParsedPartBackref(
            prefix_span=Span(start, prefix_end),
            inner_section=inner_section,
            inner_chapter=None,
        )
    inner_chapter = recognize_chapter_ref(scan, part=part)
    if inner_chapter is not None and inner_chapter.form is ContainerForm.CHAPTER:
        return ParsedPartBackref(
            prefix_span=Span(start, prefix_end),
            inner_section=None,
            inner_chapter=inner_chapter,
        )
    scan.goto(start)
    return None


def emit_part_backref_nodes(
    parsed: ParsedPartBackref,
    chapter: str = "",
    part: str = "",
    *,
    observation: SourceExpressionObservationContext | None = None,
) -> list[SurfaceNode]:
    """Emit the resumed target(s) scoped to the named part.

    ``part`` is the resumed (last-named) part the driver carries forward; the
    section / chapter family emitter applies it as inherited context, byte-
    identically to the old parser's ``_section_ref(... part=part)`` /
    ``_chapter_ref(... part=part)`` delegation.
    """
    if parsed.inner_section is not None:
        active_observation = (
            observation
            if observation is not None
            else SourceExpressionObservationContext(
                observer=None,
                action=None,
                forward_sections_to_population=False,
            )
        )
        return emit_section_nodes(
            parsed.inner_section,
            chapter=chapter,
            part=part,
            observation=active_observation,
        )
    from lawvm.finland.johtolause.grammar.containers import emit_containers_nodes

    if parsed.inner_chapter is None:
        raise AssertionError("invariant violated: parsed.inner_chapter is not None")
    return emit_containers_nodes(parsed.inner_chapter, part=part)


# ---------------------------------------------------------------------------
# Emitter — ParsedBackRef -> the frozen SurfaceBackRef node.
# ---------------------------------------------------------------------------


def emit_backref_nodes(
    parsed: ParsedBackRef, chapter: str = "", part: str = ""
) -> list[SurfaceNode]:
    """Turn a recognized ``ParsedBackRef`` into the frozen ``SurfaceBackRef``.

    ``chapter`` / ``part`` are accepted for emitter-signature uniformity with the
    other families; a ``SurfaceBackRef`` carries no scope context (resolution is
    deferred), so they are unused here.
    """
    return [
        SurfaceBackRef(
            referent_type=_FORM_ARITY[parsed.form],
            sub_refs=_to_surface_sub_refs(list(parsed.subs)),
            witness=SurfaceWitness(
                rule_id=backref_rule_id(parsed),
                source_span=(parsed.span.start, parsed.span.end),
            ),
        )
    ]


__all__ = [
    "BackRefForm",
    "ParsedBackRef",
    "ParsedChapterBackref",
    "ParsedPartBackref",
    "backref_rule_id",
    "emit_backref_nodes",
    "emit_chapter_backref_nodes",
    "emit_part_backref_nodes",
    "recognize_backref",
    "recognize_chapter_backref",
    "recognize_part_backref",
]
