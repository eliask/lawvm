'\nWHY THIS EXISTS\n---------------\nA verified-reading pipeline turns a source (PDF / scan / legacy XML) into IR and must, for\nevery fidelity-critical UNIT (a proposed op\'s body text, a table cell, a coverage span),\nend its claim in a typed state — never a silent guess. The LOCAL substrate ships exactly TWO\nof those states; a third (CORROBORATED) is NOT a local authority (see below):\n\n  * :class:`ReferenceExact` — the source→IR reading is EQUAL to a trusted REFERENCE under a\n    DECLARED, non-lossy equivalence (``equivalence_id``). The strongest disposition: there is\n    an answer key and the reading reproduces it modulo an inert, named quotient. lawvm emits it\n    as a WIRE FACT (the canonical-JSON ``AssessmentBundle``); the downstream validator — the\n    disposition AUTHORITY — is what MINTS a reliance-grade ReferenceExact from that fact.\n  * :class:`Unresolved` — the claim ESCALATED (witness disagreement, ambiguous source, an\n    out-of-calibration domain, a human-required call). Carried as a typed reason + optional\n    alternatives + a required action — NEVER dropped, never silently guessed.\n\nThere is therefore NO\nlocal ``Corroborated`` class in this substrate. A unit that lacked a reference but had ≥2\ngenuinely independent agreeing paths ends LOCALLY as :class:`Unresolved`\n(``CALIBRATION_INSUFFICIENT`` — the honest "settled candidate, not yet calibrated" state); at\nmost lawvm emits a wire "corroboration-eligible" fact. The\n``tests/test_no_local_corroboration_authority.py`` ratchet forbids re-introducing a local one.\n\n\nDOC-4 DISCIPLINE — MIGRATE BY CLAIM FAMILY, ADDITIVELY\n------------------------------------------------------\nThe ``Disposition`` is introduced as a DERIVATION layer OVER the existing per-family status\nstrings, ONE claim family at a time — it renames/removes nothing. The first family to adopt\nit is the FI HE proposed-op PAYLOAD dimension (see\n:func:`lawvm.tools.fi_he_ir_compare.payload_disposition`), which DERIVES a payload\n``Disposition`` from its existing ``payload_*`` statuses read-only. Later families (table\ncells, coverage) adopt the SAME types the same way. The types themselves stay\njurisdiction-agnostic; each family declares its own ``equivalence_id`` / ``evidence_pattern``\nvocabulary.\n\nEQUIVALENCE IDs ARE DECLARED STRINGS\n------------------------------------\nAn ``equivalence_id`` names the DECLARED, non-lossy relation under which ``ReferenceExact``\nholds — so a downstream reader can audit exactly WHAT was proven equal.\nTwo constructors express the two qualifiers this substrate ships with (a family composes them\nwith :func:`compose_equivalence`):\n\n  * :func:`prose_inert_equivalence` — ``prose_inert:<FOLD_SET_FINGERPRINT>``: equal modulo a\n    named inert-encoding fold set (the ``op_equivalence`` quotient; the fingerprint identifies\n    WHICH fold set).\n  * :func:`reference_equivalent_under_parser` — ``reference_equivalent_under_parser:<PARSER_ID>``:\n    the CAVEAT that a source op compared to the reference THROUGH THE SAME clause parser is\n    reference-EQUIVALENT-under-that-parser, NOT proven operation-correct (a shared-parser\n    reading of both witnesses cannot convict the parser). ``PARSER_ID`` identifies the shared\n    parser so the caveat is legible and a parser swap re-keys the claim.\n'
from dataclasses import dataclass
from enum import StrEnum

from collections.abc import Iterable

__all__ = [
    "UnresolvedReason",
    "ReferenceExact",
    "Unresolved",
    "Disposition",
    "meet",
    "census_key",
    "prose_inert_equivalence",
    "reference_equivalent_under_parser",
    "independent_operation_equality_equivalence",
    "compose_equivalence",
]

class UnresolvedReason(StrEnum):
    """The CLOSED set of reasons a fidelity claim ends :class:`Unresolved`.

    Deliberately small — a new member is a conscious edit (like
    :class:`~lawvm.core.op_equivalence.EncodingFold`), added only when a claim family needs a
    genuinely new escalation cause. The current members are exactly those the FI HE-payload
    mapping (the first adopting family) requires plus the shared escalation vocabulary:

      * ``witness_disagreement``      — ≥2 independent witnesses read DIFFERENT content (no
                                        reconciliation); an ``oracle_suspect`` candidate.
      * ``source_ambiguous``          — the source itself admits >1 defensible reading.
      * ``source_semantic_split``     — a scan+hidden-OCR sandwich (the text layer is an
                                        unverified OCR pass, not the document's own glyphs).
      * ``content_difference``        — the reading differs from the reference beyond the
                                        declared inert quotient (an unadjudicated residual).
      * ``census_incomplete``         — the unit set over which the claim is made is not proven
                                        complete (an omission blind-spot).
      * ``out_of_calibration_domain`` — the unit lies outside the stratum the risk bound was
                                        calibrated on (the bound does not apply).
      * ``calibration_insufficient``  — ≥2 independent classes AGREE (a settled candidate), but NO
                                        empirical risk bound is calibrated for its stratum yet. lawvm
                                        cannot LOCALLY mint a corroboration (that authority is
                                        held by the downstream calibration validator over the
                                        wire — the cold-start rule), so the unit stays ``Unresolved``
                                        here: it waits for calibration, never a local guess.
      * ``independent_path_unavailable`` — a REFERENCE_EXACT-under-parser candidate could NOT be
                                        re-derived through a SECOND, genuinely independent lowering
                                        (an unsupported construction, or no matching independently
                                        lowered op): the shared-parser agreement stands, but the
                                        two-independent-paths promotion is withheld — never faked.
      * ``independent_apply_disagreement`` — BOTH an independent and the shared lowering produced
                                        executable ops, but a DUAL sentinel-application disagreed
                                        (different final state or a different mutation receipt — the
                                        "wrong op, same final text" catch): a first-class conflict,
                                        never masked toward the shared reading.
      * ``equivalence_masking_risk``  — two witnesses were found EQUAL only because a fold NOT
                                        proven non-masking had to FIRE to reach it (e.g.
                                        ``WHITESPACE_MIDWORD`` collapsing the genuine lexical
                                        distinction ``työn antaja`` vs ``työnantaja``): the equality
                                        rests on a masking-risk quotient, so it cannot certify —
                                        the residual is handed back, never minted ``ReferenceExact``.
      * ``position_unverified``       — a candidate's CONTENT is present in the region but its
                                        LOCATION is not constrained (no recovered bbox), so a
                                        position-free anywhere-match cannot verify the cell.
      * ``empty_no_claim``            — the unit is EMPTY (a spacer cell): it witnesses nothing and
                                        makes no fidelity claim (NOT vacuously exact).
      * ``ownership_conflict``        — two units claimed the SAME source occurrence (a reused
                                        occurrence): one-to-one ownership is violated, so neither
                                        reading is location-trustworthy.
      * ``no_independent_reference``  — born-digital source content (e.g. a native XML source) has
                                        NO independent same-representation witness by construction:
                                        the source codepoints ARE the content, so a same-artifact
                                        cross-decoder agreement proves ENGINE independence, never
                                        ARTIFACT/reference independence. It can therefore never be a
                                        ``ReferenceExact`` (that would be false-authority-by-naming);
                                        it stays a typed ``Unresolved``, and RELIANCE on it is a
                                        downstream CONSUMER decision (a frontend source-use policy),
                                        not a documentary certification. Mirrors the downstream consumer's
                                        source-validation projection documentary disposition.
      * ``within_source_contradiction`` — the SINGLE source (one witness) itself extracted ≥2
                                        MATERIALLY-DIFFERENT ops for the SAME canonical target
                                        (e.g. a REPLACE and a REPEAL of the same section): the
                                        source is self-contradictory on that unit, so NO reading
                                        may be promoted for it — a first-class conflict, never a
                                        silent first-wins pick of one of the colliding ops.
      * ``human_required``            — terminal: only a human adjudication can settle it.
    """

    WITNESS_DISAGREEMENT = "witness_disagreement"
    SOURCE_AMBIGUOUS = "source_ambiguous"
    SOURCE_SEMANTIC_SPLIT = "source_semantic_split"
    CONTENT_DIFFERENCE = "content_difference"
    CENSUS_INCOMPLETE = "census_incomplete"
    OUT_OF_CALIBRATION_DOMAIN = "out_of_calibration_domain"
    CALIBRATION_INSUFFICIENT = "calibration_insufficient"
    INDEPENDENT_PATH_UNAVAILABLE = "independent_path_unavailable"
    INDEPENDENT_APPLY_DISAGREEMENT = "independent_apply_disagreement"
    EQUIVALENCE_MASKING_RISK = "equivalence_masking_risk"
    POSITION_UNVERIFIED = "position_unverified"
    EMPTY_NO_CLAIM = "empty_no_claim"
    OWNERSHIP_CONFLICT = "ownership_conflict"
    NO_INDEPENDENT_REFERENCE = "no_independent_reference"
    WITHIN_SOURCE_CONTRADICTION = "within_source_contradiction"
    HUMAN_REQUIRED = "human_required"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReferenceExact:
    """The reading is EQUAL to a trusted reference under a declared, non-lossy equivalence.

    ``reference_id`` identifies the reference the reading reproduced (e.g. the trusted XML op);
    ``equivalence_id`` names the DECLARED relation under which equality holds (see the module
    docstring). The strongest disposition — an answer key exists and the reading matches it.
    """

    reference_id: str
    equivalence_id: str


# NOTE : there is deliberately NO local ``Corroborated`` class. lawvm is not a
# disposition authority for corroboration — it has no calibration/audit-fact/CP machinery, so a
# local corroboration carrying a caller-supplied ``risk`` float could only fake a bound. A settled-
# but-uncalibrated candidate ends ``Unresolved(CALIBRATION_INSUFFICIENT)`` here; CORROBORATED is

# ``tests/test_no_local_corroboration_authority.py`` ratchet enforces this whole-graph.


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Unresolved:
    """The claim ESCALATED — a typed reason, never a silent guess.

    ``reason`` is a CLOSED :class:`UnresolvedReason`; ``alternatives`` the candidate readings
    still in contention (empty when none enumerated); ``required_action`` the next step to
    settle it (e.g. ``"vision_reread"`` / ``"human_adjudicate"``), or ``None``.
    """

    reason: UnresolvedReason
    alternatives: tuple[str, ...] = ()
    required_action: str | None = None


#: The closed union — every LOCAL fidelity claim's terminal state is one of these two. (There is

Disposition = ReferenceExact | Unresolved


# --------------------------------------------------------------------------- #
# The settledness lattice — Unresolved < ReferenceExact.                       #
# --------------------------------------------------------------------------- #
#
# A unit is only as settled as its LEAST-settled required dimension, so combining the per-
# dimension dispositions of one unit takes the MEET (greatest lower bound) = the WEAKEST.
# (Corroborated would sit strictly BETWEEN these two, but it is not a local state — it is minted


_RANK: dict[type, int] = {
    Unresolved: 0,
    ReferenceExact: 1,
}


def _rank(disposition: Disposition) -> int:
    try:
        return _RANK[type(disposition)]
    except KeyError:  # pragma: no cover - closed union, defensive
        raise TypeError(
            f"not a Disposition: {disposition!r} (expected ReferenceExact / Unresolved)"
        )


def meet(dispositions: Iterable[Disposition]) -> Disposition:
    """The COARSEST disposition over a set — the WEAKEST (least-settled) member.

    A unit's overall disposition is only as strong as its least-settled required dimension:
    ``meet`` returns the member of lowest rank in the settledness lattice
    (``Unresolved`` < ``ReferenceExact``). Pure and total over any NON-EMPTY
    iterable; deterministic first-wins on a rank tie (so the result is independent of any
    stable re-ordering into equal-rank runs). Raises ``ValueError`` on an empty iterable — the
    meet of no dimensions is undefined (there is no unit to be settled).
    """
    weakest: Disposition | None = None
    weakest_rank = 3
    for d in dispositions:
        r = _rank(d)
        if r < weakest_rank:
            weakest, weakest_rank = d, r
    if weakest is None:
        raise ValueError("meet() of an empty disposition set is undefined")
    return weakest


def census_key(disposition: Disposition) -> str:
    """A stable string KEY grouping equivalent dispositions for a census tally.

    ``ReferenceExact`` → ``"reference_exact"``; ``Unresolved`` → ``"unresolved:<reason>"`` (the
    reason distinguishes escalation causes). Independent of the payload fields (``reference_id`` /
    alternatives), so a census counts by KIND, not by identity. (There is no ``"corroborated"``
    key: corroboration is not a local disposition — only the downstream validator can certify it.)
    """
    if isinstance(disposition, ReferenceExact):
        return "reference_exact"
    if isinstance(disposition, Unresolved):
        return f"unresolved:{disposition.reason.value}"
    raise TypeError(f"not a Disposition: {disposition!r}")


# --------------------------------------------------------------------------- #
# equivalence_id constructors — DECLARED vocabulary (see the module docstring). #
# --------------------------------------------------------------------------- #


def prose_inert_equivalence(fold_set_fingerprint: str) -> str:
    """``prose_inert:<FOLD_SET_FINGERPRINT>`` — equal modulo a named inert-encoding fold set."""
    return f"prose_inert:{fold_set_fingerprint}"


def reference_equivalent_under_parser(parser_id: str) -> str:
    """``reference_equivalent_under_parser:<PARSER_ID>`` — the shared-clause-parser caveat.

    A source op compared to the reference THROUGH THE SAME clause parser is
    reference-EQUIVALENT-under-that-parser, NOT proven operation-correct: a reading of both
    witnesses through one parser cannot convict the parser. ``parser_id`` identifies the shared
    parser so the caveat is auditable and a parser swap re-keys the claim.
    """
    return f"reference_equivalent_under_parser:{parser_id}"


def independent_operation_equality_equivalence(relation_fingerprint: str) -> str:
    """``independent_operation_equality:<FINGERPRINT>`` — the TWO-INDEPENDENT-PATHS equivalence.

    Names the relation under which the source reading and the trusted reference were shown
    equal by lowering EACH through a DISTINCT declared implementation and then finding their
    OPERATION TUPLES (action, target, payload) EQUAL under the declared inert quotient. Strictly
    STRONGER than :func:`reference_equivalent_under_parser`: it is NOT a reading of both witnesses
    through one shared parser (which cannot convict that parser), so a single-lowering bug shared
    by source and reference cannot fabricate it. ``relation_fingerprint`` identifies the SPECIFIC
    pair of lowering implementations the independence rests on, so a swap of EITHER lowering
    re-keys the claim (the parser-swap re-key discipline, extended to the independent pair).

    THE OPERATION EQUALITY — NOT A SENTINEL-STATE PROOF — is the epistemic basis (review B1a).
    A prior framing rested the claim on a pure sentinel DUAL-APPLY reaching an identical final
    state + receipt. That is VACUOUS as independent evidence: once the two ops are equal on the
    fields the pure apply consumes (action, target, payload), determinism gives an identical
    result BY CONSTRUCTION — the matching state/receipt adds no information. The dual-apply is
    retained only as a DERIVED consistency check
    (:data:`lawvm.core.op_dual_apply.DERIVED_OPERATION_PROJECTION_CONSISTENT`), not the proof.
    """
    return f"independent_operation_equality:{relation_fingerprint}"


def compose_equivalence(*equivalence_ids: str) -> str:
    """Compose several declared equivalence qualifiers into one ``a+b`` id (order-preserving)."""
    return "+".join(equivalence_ids)
