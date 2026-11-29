"""The CORROBORATE edge of the PDF→IR routing state machine — jurisdiction-neutral.

The cheap/deterministic reading lane earns a **candidate**, never a verdict: a
single reader agreeing with itself is NOT independence, so no candidate may graduate
to a ✔ without an INDEPENDENT vision witness confirming it. This module gives that
edge its contract:

  * :class:`EscalationPending` — a first-class TYPED PENDING. The deterministic lane
    could not certify a unit (a garbled read, a payload dispute, an unconfirmed
    post-repair), so instead of silently absolving OR silently guessing it, the unit
    is parked as an ``EscalationPending`` carrying its CANDIDATE and the reason.
  * :class:`CorroborationReceipt` — the record an injected vision witness produces. It
    carries the CLOSED :class:`~lawvm.ingest.suspect_region.AgreementResult`
    (``verdict`` ∈ ``{SUPPORTS_EXACT, CONTRADICTS, AMBIGUOUS, UNREADABLE,
    MISSING_CANDIDATE}`` + the ``equivalence_id`` the decision was made under), not a
    bare ``agreed: bool`` that conflates exactness with mere non-disagreement. It
    RECORDS the confrontation of the two independent reads; it never itself asserts a
    graduation (the caller decides). The receipt store is the statistics substrate from
    which the operating point is later derived EMPIRICALLY (do not assume it).
  * :func:`corroborate` — the offline-safe, backend-gated function that drives one
    escalation-pending through an injected vision witness and emits its receipt. With
    NO witness (the free offline sweep) it returns ``None`` — the honest un-resolved
    state, leaving the unit escalation-pending.

The MECHANISM is jurisdiction-neutral: it consumes ONLY the shared canonical
primitives — :func:`~lawvm.ingest.suspect_region.classify_reads` (which decides
agreement by the audited non-masking fold quotient
:func:`~lawvm.core.op_equivalence.text_equivalence`, NOT a token-Jaccard floor, and
fails CLOSED on the empty cases) for the agree/verdict judgement, and
:func:`~lawvm.ingest.llm_backends.prompt_fingerprint.prompt_fingerprint` for the
witness fingerprint (ties the receipt to the determinism firewall). Any jurisdiction
harness supplies only its own reader (a candidate-blind :data:`BlindVisionReader` for
the first read, or the legacy convention-blind :data:`VisionReader`) and builds its
own pendings.
"""
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Callable, Iterable

from lawvm.core.op_equivalence import DEFAULT_FOLD_PROFILE, FoldProfile
from lawvm.ingest.llm_backends.prompt_fingerprint import prompt_fingerprint
from lawvm.ingest.suspect_region import (
    AgreementResult,
    AgreementVerdict,
    FOLD_SET_FINGERPRINT,
    classify_reads,
)

class EscalationKind(StrEnum):
    """The CLOSED vocabulary of why a unit is escalation-pending (a CANDIDATE, not a ✔).

    Closed + totality-testable (mirrors the fold / recovery-kind inventory idiom): a
    meta-test asserts EVERY member has a corroborate path, so a newly-added reason can
    never silently lack a resolution edge. Extend this as the wiring reveals new
    escalation reasons — never route an escalation through a bare string.
    """

    #: A corrupt-font / broken-CMap read whose text layer rendered pervasively garbled
    #: (control codes / PUA glyphs); the deterministic candidate is the garbled read and
    #: a vision witness is REQUIRED before it may be trusted or superseded.
    GARBLE_READ = "garble_read"
    #: The PDF and XML witnesses proposed materially different body TEXT for a matched op
    #: (a payload divergence); which read is faithful is decided by an independent vision
    #: witness, not by preferring one deterministic lane.
    PAYLOAD_DISPUTE = "payload_dispute"
    #: A deterministic glyph-substitution repair produced a candidate that reads cleanly,
    #: but a repair is ALSO just a candidate — it needs an independent confirm before the
    #: repaired text is certified (post-repair still rides the corroborate edge).
    POST_REPAIR_UNCONFIRMED = "post_repair_unconfirmed"


@dataclass(frozen=True, slots=True)
class EscalationPending:
    """A typed pending: a fidelity-critical unit the free lane could not certify.

    ``unit_id`` is an opaque identifier (an HE id, a node path repr — the mechanism
    never parses it). ``reason`` is the honest descriptor (e.g. a ``garble_reason``
    line or a payload-dispute summary). ``region`` is an OPTIONAL opaque locator of the
    disputed region (a bbox repr, a text span, a page window) when known — the vision
    witness renders it; ``None`` when the region is the whole unit / unknown.
    ``candidate_text`` is the deterministic read the free lane produced (the candidate a
    vision read is confronted against), and ``candidate_op_summary`` an optional short
    summary of the candidate operation. ``kind`` is the closed :class:`EscalationKind`.
    """

    unit_id: str
    kind: EscalationKind
    reason: str
    region: str | None = None
    candidate_text: str | None = None
    candidate_op_summary: str | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "unit_id": self.unit_id,
            "kind": str(self.kind),
            "reason": self.reason,
            "region": self.region,
            "candidate_text": self.candidate_text,
            "candidate_op_summary": self.candidate_op_summary,
        }


@dataclass(frozen=True, slots=True)
class CorroborationReceipt:
    """The record of confronting a candidate with an INDEPENDENT vision witness.

    ``candidate`` is the deterministic read (from the pending); ``vision_read`` is the
    injected witness's independent read of the SAME region. ``result`` is the CLOSED
    :class:`~lawvm.ingest.suspect_region.AgreementResult` — the agree/verdict decision
    (``verdict`` + the ``equivalence_id`` it was made under + the inert-fold audit trail),
    computed ONLY from the canonical :func:`~lawvm.ingest.suspect_region.classify_reads`
    (never hand-rolled, never a token-Jaccard floor). ``region`` is the pending's region
    locator, and ``witness_fingerprint`` a
    :func:`~lawvm.ingest.llm_backends.prompt_fingerprint.prompt_fingerprint` over the vision
    prompt + model id (a model/prompt swap re-keys the receipt, tying it to the determinism
    firewall). This is a RECORD, not a verdict — an ``agreed`` (``SUPPORTS_EXACT``) result
    does not itself graduate a unit nor does a ``verdict_changed`` (``CONTRADICTS``) result
    condemn it; the CALLER decides from the receipt.

    ``agreed`` / ``verdict_changed`` are DERIVED convenience booleans (they read straight
    off ``result``), kept so existing receipt consumers are unchanged; ``agreed`` is now
    TRUE only for a genuine ``SUPPORTS_EXACT`` (the conflation is gone). A legacy caller
    that constructs a receipt directly from those booleans (rather than from a ``result``)
    gets a ``result`` synthesized from them, so every receipt still carries the closed type.
    """

    unit_id: str
    kind: EscalationKind
    candidate: str
    vision_read: str
    agreed: bool
    verdict_changed: bool
    region: str | None
    witness_fingerprint: str
    result: AgreementResult | None = None

    def __post_init__(self) -> None:
        # Single source of truth = the closed ``result``. When a caller supplied one, the
        # ``agreed`` / ``verdict_changed`` booleans are reconciled FROM it (so they can
        # never drift out of the closed verdict). When a legacy caller supplied only the
        # booleans, synthesize a closed ``result`` so every receipt carries one.
        if self.result is not None:
            object.__setattr__(self, "agreed", self.result.agreed)
            object.__setattr__(self, "verdict_changed", self.result.verdict_changed)
        else:
            verdict = (
                AgreementVerdict.SUPPORTS_EXACT
                if self.agreed
                else AgreementVerdict.CONTRADICTS
                if self.verdict_changed
                else AgreementVerdict.AMBIGUOUS
            )
            object.__setattr__(
                self, "result", AgreementResult(verdict, FOLD_SET_FINGERPRINT)
            )

    def to_json(self) -> dict[str, object]:
        result = self.result
        assert result is not None  # established by __post_init__
        return {
            "unit_id": self.unit_id,
            "kind": str(self.kind),
            "candidate": self.candidate,
            "vision_read": self.vision_read,
            "agreed": self.agreed,
            "verdict_changed": self.verdict_changed,
            "result": result.to_json(),
            "region": self.region,
            "witness_fingerprint": self.witness_fingerprint,
        }


#: A vision witness: given the escalation-pending (its region + candidate), return the
#: INDEPENDENT vision read of that region. Empty/whitespace means the witness could not
#: read the region — NOT agreement (never invent corroboration from silence). Same
#: injection shape as ``page_level._apply_rereads`` / ``make_vision_region_reader``: the
#: harness closes over the render substrate; the mechanism only calls it.
#:
#: BLIND-TRANSCRIBE CONTRACT (binding). The witness must produce a BLIND read — the pending's
#: ``candidate_text`` (the deterministic candidate the read is confronted against) MUST NOT be
#: placed in the model prompt. Echo-anchoring a transcriber on the candidate collapses its
#: independence (it delegates exactness to the model's fuzzy quotient and destroys the "two
#: independent reads" premise the whole corroborate edge rests on). ``candidate_text`` may be
#: consulted ONLY for DETERMINISTIC, PDF-side region LOCATION (e.g. picking which rendered
#: page carries the body) — never as model input. See ``fi_he_ir_compare.make_he_page_vision_
#: reader`` (candidate used only to locate the page; the model sees the rendered PIXELS + a
#: FIXED transcriber prompt, never the candidate).
VisionReader = Callable[[EscalationPending], str]


@dataclass(frozen=True, slots=True)
class BlindReadTask:
    """The FIRST-read carrier: a BLIND transcription task carrying NO candidate/reference.

    Candidate-blindness is a TYPE here, not a convention: the blind reader is handed ONLY
    the render substrate + hints and has NO programmatic path to the deterministic
    candidate (there is no field to reach it through). Echo-anchoring a transcriber on the
    candidate collapses the "two independent reads" premise the whole corroborate edge
    rests on — the split makes that structurally impossible rather than a rule to remember.

    ``region`` is the opaque region locator (same space as :class:`EscalationPending`);
    ``rendered_input`` is an OPAQUE handle to the render substrate (a page/crop id the
    harness resolves — never the candidate); ``language_hints`` / ``script_hints`` bias the
    transcription (e.g. ``("fi",)`` / ``("Latn",)``) WITHOUT revealing any candidate text;
    ``output_schema`` names the fixed transcriber output contract.
    """

    unit_id: str
    region: str | None = None
    rendered_input: str | None = None
    language_hints: tuple[str, ...] = ()
    script_hints: tuple[str, ...] = ()
    output_schema: str | None = None


@dataclass(frozen=True, slots=True)
class AdjudicationTask:
    """The COMPARE-stage carrier: the blind read confronted with the candidate + others.

    Only THIS stage sees the candidate, and it is built AFTER the blind read already
    exists (:func:`adjudication_for`), so the blind read can never have been anchored on
    the candidate. ``other_reads`` are additional independent reads (a decorrelating second
    witness), ``disagreement`` an optional pre-computed summary of the dispute.
    """

    unit_id: str
    blind_read: str
    candidate: str
    other_reads: tuple[str, ...] = ()
    disagreement: str | None = None


#: A BLIND vision witness: given a candidate-FREE :class:`BlindReadTask`, return the
#: INDEPENDENT vision read of the region. This is the TYPED-blind successor to
#: :data:`VisionReader` — it CANNOT reach the candidate (the task has no such field), so
#: blindness is enforced by construction rather than by the (still-honoured) convention on
#: :data:`VisionReader`. Empty/whitespace still means "could not read" — never agreement.
BlindVisionReader = Callable[[BlindReadTask], str]


def blind_task_for(
    pending: EscalationPending,
    *,
    rendered_input: str | None = None,
    language_hints: Iterable[str] = (),
    script_hints: Iterable[str] = (),
    output_schema: str | None = None,
) -> BlindReadTask:
    """Build the candidate-FREE :class:`BlindReadTask` for a pending.

    The pending's ``candidate_text`` is DELIBERATELY not copied — the blind task has no
    field to carry it, so the first read cannot be echo-anchored on the candidate.
    """
    return BlindReadTask(
        unit_id=pending.unit_id,
        region=pending.region,
        rendered_input=rendered_input,
        language_hints=tuple(language_hints),
        script_hints=tuple(script_hints),
        output_schema=output_schema,
    )


def adjudication_for(
    pending: EscalationPending,
    blind_read: str,
    *,
    other_reads: Iterable[str] = (),
    disagreement: str | None = None,
) -> AdjudicationTask:
    """Build the COMPARE-stage :class:`AdjudicationTask` (candidate revealed here ONLY)."""
    return AdjudicationTask(
        unit_id=pending.unit_id,
        blind_read=blind_read,
        candidate=pending.candidate_text or "",
        other_reads=tuple(other_reads),
        disagreement=disagreement,
    )


def witness_fingerprint(
    *, witness_prompt: str = "", witness_model: str = "", witness_vocab: Iterable[str] = ()
) -> str:
    """The receipt's witness fingerprint via the canonical :func:`prompt_fingerprint`.

    Composes the vision PROMPT and the MODEL id (folded in as a second prompt, as the FI
    tagger folds its model into ``tagger_id``) plus the closed output vocabulary, so any
    edit to the prompt, the model, or the vocabulary MECHANICALLY re-keys every receipt
    computed under the old contract. Reinvents nothing.
    """
    return prompt_fingerprint(witness_prompt, witness_model, vocab=witness_vocab)


def corroborate(
    pending: EscalationPending,
    *,
    vision_reader: VisionReader | None = None,
    blind_reader: BlindVisionReader | None = None,
    language_hints: Iterable[str] = (),
    script_hints: Iterable[str] = (),
    output_schema: str | None = None,
    witness_prompt: str = "",
    witness_model: str = "",
    witness_vocab: Iterable[str] = (),
    fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
) -> CorroborationReceipt | None:
    """Drive one escalation-pending through an injected vision witness → a receipt (or None).

    Two reader shapes, in precedence order (both offline-safe / backend-gated):

      * ``blind_reader`` (PREFERRED) — a candidate-blind :data:`BlindVisionReader` fed a
        candidate-FREE :class:`BlindReadTask` (:func:`blind_task_for`): the first read
        cannot reach the candidate by construction.
      * ``vision_reader`` (LEGACY) — a convention-blind :data:`VisionReader` fed the
        :class:`EscalationPending` (candidate present but contractually not shown to the
        model). Retained so existing offline wiring is unchanged.

    Gating:

      * neither reader given (the free offline sweep) → return ``None``. The unit stays
        escalation-pending — the honest un-resolved state, never a fabricated ✔.
      * the witness returns empty/whitespace (it could not read the region) → also
        ``None``: absence of a second read is NOT corroboration (never invent a verdict
        from silence). The unit stays escalation-pending.
      * otherwise → build the receipt whose ``result`` is the CLOSED decision from
        :func:`~lawvm.ingest.suspect_region.classify_reads`: ``SUPPORTS_EXACT`` iff the two
        reads are equal under the audited non-masking fold quotient (``text_equivalence``),
        ``CONTRADICTS`` when they disagree and the witness is the strictly-less-implausible
        read (a would-be false-exact CAUGHT), ``AMBIGUOUS`` for an unresolved residual, and
        ``MISSING_CANDIDATE`` when there was no candidate to corroborate (fail CLOSED). The
        old token-Jaccard "agreement" is GONE — ``"shall not apply"`` no longer reads as
        agreeing with ``"shall apply"``, and an empty candidate never reads as agreed.

    A ``CONTRADICTS`` result means the candidate must NOT be certified exact (the caller
    supersedes it / types a witness disagreement). Only a ``SUPPORTS_EXACT`` result means
    the candidate is corroborated. Neither is asserted here — this RECORDS.
    """
    if blind_reader is not None:
        task = blind_task_for(
            pending,
            language_hints=language_hints,
            script_hints=script_hints,
            output_schema=output_schema,
        )
        vision_read = blind_reader(task) or ""
    elif vision_reader is not None:
        vision_read = vision_reader(pending) or ""
    else:
        return None
    if not vision_read.strip():
        return None
    candidate = pending.candidate_text or ""
    result = classify_reads(vision_read, candidate, fold_profile=fold_profile)
    return CorroborationReceipt(
        unit_id=pending.unit_id,
        kind=pending.kind,
        candidate=candidate,
        vision_read=vision_read,
        agreed=result.agreed,
        verdict_changed=result.verdict_changed,
        region=pending.region,
        witness_fingerprint=witness_fingerprint(
            witness_prompt=witness_prompt,
            witness_model=witness_model,
            witness_vocab=witness_vocab,
        ),
        result=result,
    )
