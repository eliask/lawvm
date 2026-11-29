"""moves — the SIIRTAA (move / renumber) recognizer family of the rewrite.

The move family covers the ``siirretään`` verb-group phenomena the old
the retired surface parser recognizes around a move verb:

  * cross-verb move retarget — ``siirretään muutettu 85 b § 9 lukuun`` — a move
    that retargets a section established by a *preceding* verb group. The
    recognizer reads only the local syntax (``[muutettu] N § M lukuun``); the
    actual retargeting of the prior group's node is cross-verb-group resolution
    and is deferred (the resolver scans preceding groups for the source label).
  * direct relabel from context — ``joka siirretään [N luvun] M §:ksi`` — a
    relabel whose *source* section is the preceding context; the recognizer
    reads the destination (``[N luvun] M §:ksi``) only.
  * leading destination part — the ``I osaan,`` prefix that opens a move group
    and supplies the destination part for the targets that follow.
  * inline move tail — the ``, jotka samalla siirretään N lukuun`` / ``I osaan``
    consequence tail that retags an immediately preceding section batch with a
    move destination (realized on the target ref via
    ``move_clause_target_unit_kind``, exactly as the old parser does — there is
    no standalone ``SurfaceMoveTail`` node in the old output).
  * coordinated section move — ``N–M §, joista X ja Y § [samalla] siirretään
    Z lukuun`` — a subordinate SIIRTAA consequence whose named source sections
    must bind exactly to the immediately preceding whole-section batch.  Unlike
    the legacy parser, this production keeps the governing MUUTTAA refs at their
    source addresses and emits separate source-scoped SIIRTAA refs with an
    explicit destination.

Two enforced layers (per the rewrite contract):

  * LOUD recognizers — pure functions over a ``_Scan`` cursor returning a
    structured intermediate (``ParsedMove``) carrying spans + raw fields, NO
    resolution and NO frozen-node construction.
  * thin emitters — turn the intermediate into the frozen ``Surface*`` nodes
    with witnesses, byte-identical to the old parser's construction.

Witness ``rule_id``s emitted here (the closed set for this family):
``fi.cross_verb_move_retarget``, ``fi.direct_section_relabel``,
``fi.coordinated_same_label_section_move``.

Explicitly OUT OF SCOPE here (decline / never emit — these are driver- or
context-level, not a context-free move recognizer's job):

  * the ``jolloin`` renumber-pair consequence form (``jolloin nykyinen N
    momentti siirtyy M momentiksi``) — fed to the driver as
    ``jolloin_renumber_pairs`` and emitted as ``SurfaceRenumberTail`` by the
    driver, never by this recognizer.
  * cross-verb-group *resolution* (binding a retarget / relabel to the actual
    prior section) — the resolver's job.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum

from lawvm.core.target_scope import TargetUnitKind
from lawvm.core.recognizer import Span
from lawvm.finland.johtolause.grammar.sections import (
    NumSuffix,
    _Scan,
    _chapter_ctx,
    _number_list,
    _number_with_suffix,
)
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.surface_model import (
    SurfaceCrossVerbMoveTail,
    SurfaceDescendantCoordination,
    SurfaceNode,
    SurfaceRelabelFromContext,
    SurfaceScopeBlock,
    SurfaceTargetRef,
    SurfaceWitness,
    TargetKind,
)
from lawvm.finland.source_verb import SourceVerb

# ---------------------------------------------------------------------------
# Recognized move intermediates (the structures the emitters consume).
# ---------------------------------------------------------------------------

class MoveForm(Enum):
    """Which move-family production matched."""

    CROSS_VERB = "cross_verb"  # [muutettu] N § M lukuun
    RELABEL = "relabel"  # [N luvun] M §:ksi
    INLINE_TAIL = "inline_tail"  # , jotka samalla siirretään N lukuun / I osaan
    LEADING_PART = "leading_part"  # I osaan, (move-group destination prefix)
    COORDINATED_SECTION = (
        "coordinated_section"
    )  # joista X ja Y § [samalla] siirretään Z lukuun


@dataclass(frozen=True, slots=True)
class ParsedMove:
    """A recognized move-family phrase: spans + raw labels.

    Architecture-neutral: carries only what the recognizer saw, plus the span.
    The emitter turns this into frozen ``Surface*`` nodes (or, for the inline
    tail / leading part, supplies the destination carrier a driver applies to a
    preceding batch — there is no standalone node for those forms in the old
    output).
    """

    form: MoveForm
    span: Span
    source_section_label: str = ""  # CROSS_VERB: the section to retarget
    destination_chapter: str = ""  # CROSS_VERB / INLINE_TAIL chapter destination
    destination_part: str = ""  # INLINE_TAIL / LEADING_PART part destination
    destination_label: str = ""  # RELABEL: the destination section label
    relabel_chapter: str = ""  # RELABEL: explicit destination chapter, if any
    source_section_labels: tuple[str, ...] = ()
    source_subject_span: Span | None = None


class CoordinatedMoveRejection(Enum):
    """Closed reasons a coordinated move candidate cannot gain authority."""

    WRONG_FORM = "wrong_form"
    WRONG_GOVERNING_VERB = "wrong_governing_verb"
    DUPLICATE_SUBJECT = "duplicate_subject"
    SUBJECT_NOT_EXACT_ANTECEDENT = "subject_not_exact_antecedent"
    ANTECEDENT_ALREADY_MOVED = "antecedent_already_moved"


@dataclass(frozen=True, slots=True)
class ValidatedCoordinatedMove:
    """A syntax candidate bound to exact source-section antecedents."""

    parsed: ParsedMove
    source_targets: tuple[SurfaceTargetRef, ...]


@dataclass(frozen=True, slots=True)
class CoordinatedMoveValidation:
    """Typed accept/reject result for the coordinated move proof boundary."""

    accepted: ValidatedCoordinatedMove | None = None
    rejection: CoordinatedMoveRejection | None = None

    def __post_init__(self) -> None:
        if (self.accepted is None) == (self.rejection is None):
            raise ValueError(
                "coordinated move validation requires exactly one of "
                "accepted/rejection"
            )


# ---------------------------------------------------------------------------
# Atomic token reads not already provided by ``sections`` (move-family local).
# ---------------------------------------------------------------------------


def _is_word(scan: _Scan, lemma: str) -> bool:
    t = scan.peek()
    return bool(t and t.cat == "WORD" and t.lemma == lemma)


def _is_siirtaa(token: Token) -> bool:
    """True iff a VERB token is the SIIRTAA (siirretään) amendment verb."""
    return token.verb_code == SourceVerb.SIIRTAA


def _section_label(scan: _Scan) -> str | None:
    """Read ``N [letter]`` and join into a section label (e.g. '85b')."""
    ns: NumSuffix | None = _number_with_suffix(scan)
    if ns is None:
        return None
    return ns[0] + ns[1]


# ---------------------------------------------------------------------------
# Recognizers (faithful ports of the old context-free move helpers).
# ---------------------------------------------------------------------------


def recognize_cross_verb_move_tail(scan: _Scan) -> ParsedMove | None:
    """Recognize ``[muutettu] N § [,] M lukuun`` (cross-verb move retarget).

    Mirrors the retired surface parser's ``_parse_cross_verb_move_tail``. Returns a
    ``ParsedMove`` (the intermediate) or None (rewinding ``scan``). Resolution
    of *which* prior section ``N`` denotes is deferred to the resolver.
    """
    start = scan.pos
    if _is_word(scan, "muutettu"):
        scan.advance()

    source_label = _section_label(scan)
    if source_label is None:
        scan.goto(start)
        return None
    t = scan.peek()
    if not (t and t.cat == "PYKALA" and t.case != "ILL"):
        scan.goto(start)
        return None
    scan.advance()  # consume §

    if (t := scan.peek()) and t.cat == "COMMA":
        scan.advance()

    dest_chapter = _section_label(scan)
    if dest_chapter is None:
        scan.goto(start)
        return None
    t = scan.peek()
    if not (t and t.cat == "LUKU" and t.case == "ILL"):
        scan.goto(start)
        return None
    scan.advance()  # consume LUKU:ILL

    return ParsedMove(
        form=MoveForm.CROSS_VERB,
        span=Span(start, scan.pos),
        source_section_label=source_label,
        destination_chapter=dest_chapter,
    )


def recognize_relabel_from_context(scan: _Scan) -> ParsedMove | None:
    """Recognize ``[N luvun] M §:ksi`` (direct relabel from context).

    Mirrors the retired surface parser's ``_parse_relabel_from_context``. The source section
    is the preceding context and is NOT read here (deferred to the resolver).
    """
    start = scan.pos
    dest_chapter = _chapter_ctx(scan) or ""
    dest_num: NumSuffix | None = _number_with_suffix(scan)
    if dest_num is None:
        scan.goto(start)
        return None
    t = scan.peek()
    if not (t and t.cat == "PYKALA" and ":ksi" in (t.text or "").lower()):
        scan.goto(start)
        return None
    scan.advance()  # consume §:ksi

    return ParsedMove(
        form=MoveForm.RELABEL,
        span=Span(start, scan.pos),
        destination_label=dest_num[0] + dest_num[1],
        relabel_chapter=dest_chapter,
    )


def recognize_leading_move_destination_part(scan: _Scan) -> ParsedMove | None:
    """Recognize a leading ``N osaan [,]`` move-group destination-part prefix.

    Mirrors the retired surface parser's ``_leading_move_destination_part``. Faithful quirk: a
    single number that is NOT followed by ``osaan`` (OSA:ILL) leaves the scanner
    ADVANCED past the number list and returns None (the old helper returns ``""``
    after consuming the list and only rewinds when the OSA test fails); callers
    that need to retry from the original position must save/restore themselves.
    """
    start = scan.pos
    nums = _number_list(scan)
    if not nums or len(nums) != 1:
        # Old helper: no rewind here (returns "" with the list consumed).
        return None
    t = scan.peek()
    if not (t and t.cat == "OSA" and t.case == "ILL"):
        scan.goto(start)
        return None
    scan.advance()  # consume OSA:ILL
    if (t := scan.peek()) and t.cat == "COMMA":
        scan.advance()
    return ParsedMove(
        form=MoveForm.LEADING_PART,
        span=Span(start, scan.pos),
        destination_part=nums[0][0] + nums[0][1],
    )


def recognize_leading_move_destination_chapter(scan: _Scan) -> str:
    """Consume a leading ``[DOC:ILL] uusi N luku, johon samalla siirretään``
    destination-chapter prefix on a move verb group (old sp:3516).

    A same-clause move construction can be preceded by the just-inserted
    destination chapter (``lakiin uusi 3 a luku, johon samalla siirretään
    muutettu 11 §``). The driver's main loop skips leading non-verb tokens, so
    this is probed on a throwaway scan before the real parse advances. Returns
    the destination chapter label (e.g. ``"3a"``) or ``""`` (rewinding).
    """
    saved = scan.pos
    if (t := scan.peek()) and t.cat == "DOC" and t.case == "ILL":
        scan.advance()
    t = scan.peek()
    if not (t and t.cat == "UUSI"):
        scan.goto(saved)
        return ""
    scan.advance()  # consume uusi
    nums = _number_list(scan)
    if not nums or len(nums) != 1:
        scan.goto(saved)
        return ""
    t = scan.peek()
    if not (t and t.cat == "LUKU" and t.case != "ILL"):
        scan.goto(saved)
        return ""
    scan.advance()  # consume LUKU
    if (t := scan.peek()) and t.cat == "COMMA":
        scan.advance()
    saw_johon = False
    saw_samalla = False
    while (t := scan.peek()) and t.cat == "WORD":
        txt = (t.text or "").lower()
        if txt == "johon":
            saw_johon = True
        elif txt == "samalla":
            saw_samalla = True
        scan.advance()
    t = scan.peek()
    if not (saw_johon and saw_samalla and t and t.cat == "VERB" and _is_siirtaa(t)):
        scan.goto(saved)
        return ""
    scan.advance()  # consume siirretään
    return nums[0][0] + nums[0][1]


@dataclass(frozen=True, slots=True)
class RelativeMoveDestinationBridge:
    """A relative ``johon [samalla] siirretään`` verb-group bridge.

    The bridge belongs to the preceding insertion list syntactically, but the
    following ``SIIRTAA`` group is a separate source verb in the legacy model.
    This carrier deliberately stops *before* the verb: the parser driver can
    close the insertion group at its original witness boundary and let the
    normal move recognizer own the target.  It carries no destination or replay
    authority; the relationship is source-syntax evidence only.
    """

    span: Span


def recognize_relative_move_destination_bridge(
    scan: _Scan,
) -> RelativeMoveDestinationBridge | None:
    """Recognize ``johon [samalla] siirretään`` without consuming the verb.

    This is intentionally narrower than the leading-chapter probe above.  A
    bridge is accepted only for the exact relative marker followed immediately
    by the typed ``SIIRTAA`` verb *and a single section target* (optionally
    preceded by one ``muutettu``/``lisätty`` qualifier).  Ranges and unqualified
    lists remain residuals because the current move recognizer cannot prove
    their target ownership without changing the legacy grouping.  On failure
    the cursor is restored.
    """

    start = scan.pos
    # The parser driver probes from the pre-separator cursor so that it can
    # restore the insertion witness boundary.  Accept that one comma here;
    # callers probing after ``_sep`` simply arrive at ``johon`` directly.
    if (t := scan.peek()) is not None and t.cat == "COMMA":
        scan.advance()
    bridge_start = scan.pos
    t = scan.peek()
    if not (
        t
        and t.cat == "WORD"
        and (t.lemma == "johon" or (t.text or "").lower() == "johon")
    ):
        return None
    scan.advance()
    if (
        (t := scan.peek()) is not None
        and t.cat == "WORD"
        and (t.lemma == "samalla" or (t.text or "").lower() == "samalla")
    ):
        scan.advance()
    t = scan.peek()
    if not (t and t.cat == "VERB" and _is_siirtaa(t)):
        scan.goto(start)
        return None

    # Keep the bridge narrow enough that a later SIIRTAA parse is guaranteed to
    # enter an already-owned section production.  In particular, do not split
    # ``muutetut 62–64 §`` or ``9, 9 a ja 10 §``: those are the measured mixed
    # residuals whose legacy grouping remains the authoritative fallback.
    tokens = scan.cur.tokens
    target_pos = scan.pos + 1
    if target_pos < len(tokens) and tokens[target_pos].cat == "STATUTE_NAME_SPAN":
        target_pos += 1
    if (
        target_pos < len(tokens)
        and tokens[target_pos].cat == "WORD"
        and tokens[target_pos].lemma in {"muutettu", "lisätty"}
    ):
        target_pos += 1
    if target_pos >= len(tokens) or tokens[target_pos].cat != "NUM":
        scan.goto(start)
        return None
    target_pos += 1
    if target_pos < len(tokens) and tokens[target_pos].cat == "LETTER":
        target_pos += 1
    if target_pos >= len(tokens) or tokens[target_pos].cat != "PYKALA":
        scan.goto(start)
        return None
    return RelativeMoveDestinationBridge(span=Span(bridge_start, scan.pos))


def apply_leading_move_destination_chapter(
    nodes: list[SurfaceNode], dest_chapter: str
) -> list[SurfaceNode]:
    """Patch every SECTION ref in a leading-destination SIIRTAA group with the
    destination chapter (old): ``chapter`` (when bare),
    ``move_clause_target_unit_kind='chapter'`` and ``renumber_dest_chapter``.
    """
    if not dest_chapter:
        return nodes
    return _map_surface_move_targets(
        nodes,
        lambda node: replace(
            node,
            move_clause_target_unit_kind="chapter",
            renumber_dest_chapter=dest_chapter,
        )
        if node.kind == TargetKind.SECTION
        else node,
    )


def apply_leading_move_destination_part(
    nodes: list[SurfaceNode], dest_part: str
) -> list[SurfaceNode]:
    """Patch every target ref in a leading-destination SIIRTAA group with the
    destination part (old): set ``renumber_dest_part`` on all target
    refs, and for a bare PART target with no existing ``renumber_dest`` also seed
    ``renumber_dest`` with the destination part.
    """
    if not dest_part:
        return nodes
    def apply(node: SurfaceTargetRef) -> SurfaceTargetRef:
        new_rd = node.renumber_dest
        if node.kind == TargetKind.PART and not new_rd:
            new_rd = dest_part
        return replace(
            node,
            renumber_dest=new_rd,
            renumber_dest_part=dest_part,
        )

    return _map_surface_move_targets(nodes, apply)


def recognize_inline_move_tail(scan: _Scan) -> ParsedMove | None:
    """Recognize ``[,] [conj] jotka samalla siirretään [spans] N lukuun / N osaan``.

    Mirrors the retired surface parser's ``_inline_move_clause_tail_destination`` (the
    destination-carrier extraction; the batch retagging it performs is driver /
    emitter work applied to the preceding section batch). Returns a
    ``ParsedMove`` whose ``destination_chapter`` xor ``destination_part`` is set,
    or None (rewinding ``scan``).
    """
    start = scan.pos

    if (t := scan.peek()) and t.cat == "CONJ":
        scan.advance()
    if (t := scan.peek()) and t.cat == "COMMA":
        scan.advance()
    while (t := scan.peek()) and t.cat == "WORD":
        scan.advance()

    t = scan.peek()
    if not (t and t.cat == "VERB" and _is_siirtaa(t)):
        scan.goto(start)
        return None
    scan.advance()  # consume siirretään

    # Anaphoric span / pronoun residue between the verb and the destination.
    while (t := scan.peek()) and (
        t.cat == "STATUTE_NAME_SPAN"
        or (
            t.cat == "WORD"
            and (t.lemma in {"se", "ne"} or (t.text or "").lower() in {"se", "ne"})
        )
    ):
        scan.advance()

    if (t := scan.peek()) and t.cat == "DOC" and t.case == "ILL":
        scan.advance()
        while (t := scan.peek()) and t.cat == "WORD":
            scan.advance()

    nums = _number_list(scan)
    if not nums or len(nums) != 1:
        scan.goto(start)
        return None
    t = scan.peek()
    if t is None:
        scan.goto(start)
        return None
    dest_label = nums[0][0] + nums[0][1]
    if t.cat == "LUKU" and t.case == "ILL":
        scan.advance()
        return ParsedMove(
            form=MoveForm.INLINE_TAIL,
            span=Span(start, scan.pos),
            destination_chapter=dest_label,
        )
    if t.cat == "OSA" and t.case == "ILL":
        scan.advance()
        return ParsedMove(
            form=MoveForm.INLINE_TAIL,
            span=Span(start, scan.pos),
            destination_part=dest_label,
        )
    scan.goto(start)
    return None


def recognize_coordinated_section_move(scan: _Scan) -> ParsedMove | None:
    """Recognize ``joista X ja Y § [samalla] siirretään Z lukuun``.

    This recognizer owns syntax only.  It does not decide what ``joista`` refers
    to: :func:`validate_coordinated_section_move` separately proves that every
    named subject is an exact whole-section member of the immediately preceding
    target batch.  Any mismatch rewinds here or becomes a typed validation
    rejection; no legacy regex or destination-retag fallback is consulted.
    """

    start = scan.pos
    t = scan.peek()
    if not (
        t
        and t.cat == "WORD"
        and ((t.text or "").lower() == "joista" or t.lemma == "joista")
    ):
        return None
    scan.advance()

    subject_start = scan.pos
    subjects = _number_list(scan)
    if not subjects:
        scan.goto(start)
        return None
    t = scan.peek()
    if not (t and t.cat == "PYKALA" and t.case != "ILL"):
        scan.goto(start)
        return None
    scan.advance()
    subject_span = Span(subject_start, scan.pos)

    t = scan.peek()
    if t and t.cat == "WORD" and (t.text or "").lower() == "samalla":
        scan.advance()

    t = scan.peek()
    if not (t and t.cat == "VERB" and _is_siirtaa(t)):
        scan.goto(start)
        return None
    scan.advance()

    destination = _section_label(scan)
    if destination is None:
        scan.goto(start)
        return None
    t = scan.peek()
    if not (t and t.cat == "LUKU" and t.case == "ILL"):
        scan.goto(start)
        return None
    scan.advance()

    return ParsedMove(
        form=MoveForm.COORDINATED_SECTION,
        span=Span(start, scan.pos),
        destination_chapter=destination,
        source_section_labels=tuple(number + suffix for number, suffix in subjects),
        source_subject_span=subject_span,
    )


# ---------------------------------------------------------------------------
# Emitters — ParsedMove -> frozen Surface* nodes (faithful to the old parser).
# ---------------------------------------------------------------------------


def emit_cross_verb_move_nodes(parsed: ParsedMove) -> list[SurfaceNode]:
    """Emit the cross-verb move retarget node.

    Faithful to ``_parse_cross_verb_move_tail``: a single
    ``SurfaceCrossVerbMoveTail`` carrying the source label + destination chapter,
    with ``move_clause_target_unit_kind='chapter'``.
    """
    w = SurfaceWitness(
        rule_id="fi.cross_verb_move_retarget",
        source_span=(parsed.span.start, parsed.span.end),
    )
    return [
        SurfaceCrossVerbMoveTail(
            source_section_label=parsed.source_section_label,
            destination_chapter=parsed.destination_chapter,
            witness=w,
            move_clause_target_unit_kind="chapter",
        )
    ]


def emit_relabel_nodes(parsed: ParsedMove) -> list[SurfaceNode]:
    """Emit the direct relabel node (faithful to ``_parse_relabel_from_context``)."""
    w = SurfaceWitness(
        rule_id="fi.direct_section_relabel",
        source_span=(parsed.span.start, parsed.span.end),
    )
    return [
        SurfaceRelabelFromContext(
            destination_label=parsed.destination_label,
            destination_chapter=parsed.relabel_chapter,
            witness=w,
        )
    ]


def _is_whole_section_target(node: SurfaceTargetRef) -> bool:
    """A whole-section target ref (no sub-ref / facet narrowing).

    Mirrors the retired surface parser's ``_is_whole_target`` for the section case: a section
    target with no sub-refs, or whose sub-refs are all whole-section markers.
    """
    if node.kind != TargetKind.SECTION:
        return False
    if not node.sub_refs:
        return True
    return all(
        sr.momentti == 0 and not sr.item and sr.facet is None for sr in node.sub_refs
    )


def validate_coordinated_section_move(
    parsed: ParsedMove,
    antecedent_nodes: Sequence[SurfaceNode],
    governing_verb: SourceVerb | None,
) -> CoordinatedMoveValidation:
    """Authorize a coordinated move only against exact adjacent antecedents.

    ``joista`` is a bounded anaphor: the subjects must be unique members of the
    immediately preceding whole-section batch.  Matching a same-labelled
    section elsewhere in the clause would be target hijacking, so ambiguity or
    absence is a typed rejection rather than a broader search.
    """

    if parsed.form is not MoveForm.COORDINATED_SECTION:
        return CoordinatedMoveValidation(
            rejection=CoordinatedMoveRejection.WRONG_FORM
        )
    if governing_verb is not SourceVerb.MUUTTAA:
        return CoordinatedMoveValidation(
            rejection=CoordinatedMoveRejection.WRONG_GOVERNING_VERB
        )
    if len(set(parsed.source_section_labels)) != len(
        parsed.source_section_labels
    ):
        return CoordinatedMoveValidation(
            rejection=CoordinatedMoveRejection.DUPLICATE_SUBJECT
        )

    targets: list[SurfaceTargetRef] = []
    for subject_label in parsed.source_section_labels:
        matches = [
            node
            for node in antecedent_nodes
            if isinstance(node, SurfaceTargetRef)
            and node.label == subject_label
            and _is_whole_section_target(node)
        ]
        if len(matches) != 1:
            return CoordinatedMoveValidation(
                rejection=CoordinatedMoveRejection.SUBJECT_NOT_EXACT_ANTECEDENT
            )
        target = matches[0]
        if target.move_clause_target_unit_kind is not None:
            return CoordinatedMoveValidation(
                rejection=CoordinatedMoveRejection.ANTECEDENT_ALREADY_MOVED
            )
        targets.append(target)

    return CoordinatedMoveValidation(
        accepted=ValidatedCoordinatedMove(
            parsed=parsed,
            source_targets=tuple(targets),
        )
    )


def emit_coordinated_section_move_nodes(
    validated: ValidatedCoordinatedMove,
) -> list[SurfaceNode]:
    """Emit source-scoped SIIRTAA refs with an explicit same-label destination."""

    parsed = validated.parsed
    subject_span = parsed.source_subject_span or parsed.span
    witness = SurfaceWitness(
        rule_id="fi.coordinated_same_label_section_move",
        source_span=(subject_span.start, subject_span.end),
    )
    return [
        SurfaceTargetRef(
            kind=TargetKind.SECTION,
            label=source.label,
            chapter=source.chapter,
            part=source.part,
            move_clause_target_unit_kind="chapter",
            renumber_dest=source.label,
            renumber_dest_chapter=parsed.destination_chapter,
            witness=witness,
        )
        for source in validated.source_targets
    ]


def retag_move_target_batch(
    all_nodes: list[SurfaceNode],
    batch_nodes: list[SurfaceNode],
    *,
    dest_chapter: str = "",
    dest_part: str = "",
) -> None:
    """Retag the preceding section batch with an inline move-tail destination.

    Mutates ``all_nodes`` in place, replacing the whole-section
    ``SurfaceTargetRef`` nodes named in ``batch_nodes`` with copies carrying
    the destination chapter/part and ``move_clause_target_unit_kind``. This is
    the form the parser's move-to-chapter/part output actually takes (no
    standalone node).
    """
    if not dest_chapter and not dest_part:
        return

    batch_refs = [
        (node, chapter, part)
        for node, chapter, part in _iter_surface_target_refs(batch_nodes)
        if node.kind == TargetKind.SECTION and _is_whole_section_target(node)
    ]
    moved_labels = {node.label for node, _chapter, _part in batch_refs}
    batch_contexts = {(chapter, part) for _node, chapter, part in batch_refs}
    if not moved_labels:
        return

    def retag(node: SurfaceTargetRef, chapter: str, part: str) -> SurfaceTargetRef:
        if node.kind != TargetKind.SECTION or node.label not in moved_labels:
            return node
        if not _is_whole_section_target(node):
            return node
        if (chapter, part) not in batch_contexts:
            return node
        kind: TargetUnitKind | None = (
            "chapter" if dest_chapter else "part" if dest_part else None
        )
        return replace(
            node,
            move_clause_target_unit_kind=kind,
            renumber_dest_chapter=dest_chapter or node.renumber_dest_chapter,
            renumber_dest_part=dest_part or node.renumber_dest_part,
        )

    def map_with_context(
        nodes: Sequence[SurfaceNode], chapter: str = "", part: str = ""
    ) -> list[SurfaceNode]:
        out: list[SurfaceNode] = []
        for node in nodes:
            if isinstance(node, SurfaceTargetRef):
                out.append(retag(node, node.chapter or chapter, node.part or part))
            elif isinstance(node, SurfaceScopeBlock):
                scoped_chapter = chapter
                scoped_part = part
                if node.scope_kind.value == "chapter":
                    scoped_chapter = node.scope_label
                else:
                    scoped_part = node.scope_label
                out.append(
                    replace(
                        node,
                        targets=tuple(
                            map_with_context(node.targets, scoped_chapter, scoped_part)
                        ),
                    )
                )
            elif isinstance(node, SurfaceDescendantCoordination):
                out.append(
                    replace(
                        node,
                        base=retag(
                            node.base,
                            node.base.chapter or chapter,
                            node.base.part or part,
                        ),
                    )
                )
            else:
                out.append(node)
        return out

    all_nodes[:] = map_with_context(all_nodes)


def retag_moved_targets(
    all_nodes: list[SurfaceNode],
    batch_nodes: list[SurfaceNode],
    parsed: ParsedMove,
) -> None:
    """Retag a batch from one parsed inline move-tail carrier."""
    retag_move_target_batch(
        all_nodes,
        batch_nodes,
        dest_chapter=parsed.destination_chapter,
        dest_part=parsed.destination_part,
    )


def _iter_surface_target_refs(
    nodes: Sequence[SurfaceNode],
    chapter: str = "",
    part: str = "",
) -> list[tuple[SurfaceTargetRef, str, str]]:
    """Return target refs with their explicit enclosing scope.

    Move-tail retagging happens before the resolver applies a scope block.  The
    scope therefore has to be carried as context here; writing a destination
    into ``chapter`` or ``part`` would otherwise erase the source address.
    """
    refs: list[tuple[SurfaceTargetRef, str, str]] = []
    for node in nodes:
        if isinstance(node, SurfaceTargetRef):
            refs.append((node, node.chapter or chapter, node.part or part))
        elif isinstance(node, SurfaceScopeBlock):
            scoped_chapter = chapter
            scoped_part = part
            if node.scope_kind.value == "chapter":
                scoped_chapter = node.scope_label
            else:
                scoped_part = node.scope_label
            refs.extend(_iter_surface_target_refs(node.targets, scoped_chapter, scoped_part))
        elif isinstance(node, SurfaceDescendantCoordination):
            base = node.base
            refs.append((base, base.chapter or chapter, base.part or part))
    return refs


def _map_surface_move_targets(
    nodes: Sequence[SurfaceNode],
    transform: Callable[[SurfaceTargetRef], SurfaceTargetRef],
) -> list[SurfaceNode]:
    """Map target refs through nested scope/coordination nodes."""
    out: list[SurfaceNode] = []
    for node in nodes:
        if isinstance(node, SurfaceTargetRef):
            out.append(transform(node))
        elif isinstance(node, SurfaceScopeBlock):
            out.append(replace(node, targets=tuple(_map_surface_move_targets(node.targets, transform))))
        elif isinstance(node, SurfaceDescendantCoordination):
            out.append(replace(node, base=transform(node.base)))
        else:
            out.append(node)
    return out




def emit_moves_nodes(parsed: ParsedMove) -> list[SurfaceNode]:
    """Turn a recognized ``ParsedMove`` into frozen Surface* nodes.

    Only the standalone forms (cross-verb retarget, relabel) produce nodes. The
    inline-tail and leading-part forms do not stand alone in the old output
    (they retag a preceding batch); for those this returns ``[]`` and callers
    use :func:`retag_moved_targets` / the leading-part destination directly.
    """
    if parsed.form is MoveForm.CROSS_VERB:
        return emit_cross_verb_move_nodes(parsed)
    if parsed.form is MoveForm.RELABEL:
        return emit_relabel_nodes(parsed)
    return []
