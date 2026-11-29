"""``lawvm fi-he-ir-compare`` — HE proposed-effect IR-EQUIVALENCE (PDF→ops vs XML→ops).

PHASE 2 of the structured-law goal.  Phase 1 (:mod:`lawvm.tools.fi_amendment_ir_compare`)
proved a *statute amendment's* PDF→IR path reproduces its trusted XML→IR path exactly.
Phase 2 inverts the source: an **HE** (Finnish government proposal) is itself the source
document, and its "effects on laws" are the PROPOSED amendment operations carried in its
bill text (lakiehdotus).  The product-level question is the same EXACTNESS one:

    does the HE PDF→proposed-ops path reproduce the trusted HE XML→proposed-ops path
    EXACTLY (op kind + target + proposed body), on the clean born-digital HE gold set?

Both witnesses are lowered through the IDENTICAL HE parser
(:func:`lawvm.finland.he_branch_parser._parse_one_clause`, the SAME clause grammar the
trusted XML path uses), so the op-level diff isolates PDF-text faithfulness:

    XML side (trusted reference):
        main.xml  --he_branch_parser.parse_he_branch-->  BranchProposedOp tuple
    PDF side  (path under test):
        main.pdf  --geom born-digital reading text-->  enacting-clause spans
                  --_parse_one_clause-->                BranchProposedOp tuple

HEs are BORN-DIGITAL prose, so the geom lane reads the PDF for FREE (no vision).

This is an EXACTNESS eval, not a fuzzy benchmark — there is no coverage/WER headline.
Every proposed op is either EXACTLY matched (same statute/provision target + same op
kind) or a TYPED :class:`OpDivergence` (reused from phase 1); then a PAYLOAD stage
compares each matched op's PROPOSED BODY TEXT modulo the legally-inert encoding quotient
(:mod:`lawvm.finland.op_equivalence`).  The result PASSes iff zero typed divergences.

Typed benign / deferred strata (a status on :class:`HECompareResult`, never a silent
empty — the same discipline as phase-1's ``xml_frame_only`` / ``pdf_annex_only``):

  * ``xml_wrapper_only`` — the HE main.xml is a WRAPPER pointing at a PDF (real content
    is PDF-only; a thin body + a ``.pdf``/``media`` component reference and no inline
    enacting clause).  The wrapper XML is NOT a trusted reference, so we do NOT diff it;
    its content is handled later by the PDF-as-source path.
  * ``not_applicable`` — the HE carries no enactment clauses at all (treaty ratification,
    budget, purely-rationale proposal): no proposed law effects to compare.
  * ``new_statute_only`` — every enacting clause ENACTS a brand-new law
    ("Eduskunnan päätöksen mukaisesti säädetään:"); there are no amendment operations
    against an existing statute, so the amendment-op reference is empty by construction.
  * ``xml_parse_incomplete`` — an amendment-verb enacting clause is present but the
    trusted XML parser lowered it to zero ops (an XML-side parse gap, not a PDF defect);
    deferred, never charged to the PDF path.
  * PDF-no-clause SPLIT — the PDF reading text yielded no extractable enacting clause;
    the CAUSE is now typed honestly (the old blanket ``pdf_no_clause``, which was
    affirmatively labelled "never a genuine PDF defect", silently absolved a corrupt-font
    read as clean). :func:`_classify_pdf_no_clause` discriminates:
      - ``garble_suspect`` — a corrupt-font / broken-CMap text layer (renders to control
        codes / PUA glyphs); a first-class VISION re-read ESCALATION candidate (typed
        via the unified ``ingest.suspect_region`` garble primitive), UN-ACCOUNTED and
        NEVER benign. A pervasively-garbled layer is refused at the read boundary
        (:class:`HEReadGarbledError`) before it can masquerade as a clean no-clause read.
      - ``pdf_amend_verb_unparsed`` — an enacting signature is present but no clause
        segmented (a suspect reader/segmentation defect).
      - ``pdf_no_amend_verb`` — no enacting directive in the read text (lakiehdotus
        beyond the read window or a rationale-only proposal); deferred.
      - ``pdf_page_window_exhausted`` — the read was page-truncated and the directive
        lay beyond it (provable only at the farchive layer, from the page count).
    The two non-garble no-clause causes are RETRIED once with reading-fidelity recoveries
    (a text-layer glyph-substitution cite repair, a preceding-TOC-leader appendix uncut,
    an annex/chapter target) before deferral — gated so a normally-detected HE is
    byte-identical (0 collateral); a ``garble_suspect`` is NOT retried (escalates instead).

The extraction here (enacting-clause span segmentation + per-section body payloads) is
deliberately reusable toward the FULL-HE-structure goal (extracting every section — the
general + detailed perustelut AND the lakiehdotus bill texts — as verified IR); this
module's deliverable is the narrower proposed-EFFECT op equivalence.
"""
import argparse
import hashlib
import json
import re
from dataclasses import dataclass, replace
from collections.abc import Callable

from lawvm.finland.op_equivalence import FI_FOLD_PROFILE
from lawvm.core.source_document.disposition import (
    Disposition,
    Unresolved,
    UnresolvedReason,
    census_key,
    compose_equivalence,
    prose_inert_equivalence,
    reference_equivalent_under_parser,
)
from lawvm.finland.he_branch_parser import (
    HEParseStatus,
    HEParsedBranch,
    _AKN_NS,
    _element_text,
    _parse_one_clause,
    parse_he_branch,
)
from lawvm.finland.op_equivalence import EncodingFold, text_equivalence
from lawvm.ingest.corroboration import (
    CorroborationReceipt,
    EscalationKind,
    EscalationPending,
    VisionReader,
    corroborate,
    witness_fingerprint,
)
from lawvm.ingest.llm_backends.prompt_fingerprint import prompt_fingerprint
from lawvm.ingest.source_semantic_split import (
    detect_semantic_split,
)
from lawvm.ingest.suspect_region import (
    garble_reason,
    is_pervasively_garbled,
    is_read_garbled,
)
from lawvm.ingest.text_layer_repair import (
    QWEN_VISION,
    VisionWitness,
    lm_prior,
    reconcile_vision_tokens,
)
from lawvm.tools.fi_amendment_ir_compare import DIVERGENCE_KINDS, OpDivergence
from lawvm.tools.fi_he_op_equivalence_spec import (
    HEOpEquivalenceSpec,
    build_he_op_equivalence_spec,
)
from lawvm.finland.he_proposed_effect_reading import (
    HEFlatOp,
    HEIrCompareError,
    HEReadGarbledError,
    HEReaderUnavailableError,
    HESemanticSplitError,
    PARSER_ID,
    _AMEND_VERB_RE,
    _HE_HEAD_VERB_RE,
    _PAYLOAD_CANON_TRIM,
    _PAYLOAD_OVERLAP_MIN,
    _TERMINATOR_RE,
    _WORD_RE,
    _canon_ordinal_homograph_key,
    _consequential_repeal_named_provisions,
    _flatten_reading_text,
    _lakiehdotus_region,
    _op_provision_section_token,
    _pdf_proposed_bodies,
    _pdfium_text_layer,
    _section_label_of,
    _statute_id_of,
    _titled_bill_statute_ids,
    _xml_proposed_bodies,
    extract_enacting_clause_spans,
    extract_enacting_clause_spans_llm,
    flatten_branch_ops,
)
from datetime import UTC

from lawvm.corpus_store import resolve_farchive_path

_DEFAULT_FARCHIVE = str(
    resolve_farchive_path(
        "fi_government_proposal.farchive",
        explicit_env="LAWVM_HE_FARCHIVE_DB",
    )[0]
)
_AKN_PATH_PREFIX = "akn/fi/doc/government-proposal/"

#: A comparison is a clean pass iff every divergence is "matched".
_BENIGN_MATCH = "matched"

#: Below this the HE main.xml body is a thin wrapper frame (real content is PDF-only).
_XML_WRAPPER_BODY_MAX_CHARS = 2000

#: A pathological giant HE main.pdf hangs the geom read (dense hundred-page PDFs);
#: above this byte size we TYPE it ``pdf_oversize`` and skip the read rather than
#: stall the whole corpus sweep — a logged, honest skip (NOT a silent cap), never a
#: diff. Normal HEs are a few MB; this only catches the rare outlier.
_MAX_HE_PDF_BYTES = 30_000_000

# --------------------------------------------------------------------------- #
# Terminal (non-compared) status partition — the SINGLE authority.             #
# --------------------------------------------------------------------------- #
#
# A non-compared result is NOT automatically benign. The old ``status != 'error'``
# heuristic (and a ``pdf_no_clause`` bucket the corpus affirmatively labelled "never
# a genuine PDF defect") silently absolved a corrupt-font read as clean. The partition
# below is explicit and honest — benign is an ALLOWLIST, everything else is UN-ACCOUNTED.

#: BENIGN non-compared strata: genuinely never a PDF read defect — the XML side has
#: nothing to compare (a wrapper frame, a treaty/budget with no enactment, a new-statute
#: enactment, an XML-side parse gap). Drives the ``benign`` display + the corpus benign count.
_BENIGN_NONCOMPARED_STATUSES = (
    "xml_wrapper_only",
    "not_applicable",
    "new_statute_only",
    "xml_parse_incomplete",
)

#: ESCALATION-PENDING strata: a first-class VISION re-read candidate. The deterministic
#: free lane cannot TRUST the layer; typed as an escalation candidate, NOT benign and NOT
#: a silent raw return. UN-ACCOUNTED in the aggregate until a vision re-read resolves it.
#: ``garble_suspect`` = a corrupt-font / broken-CMap read; ``source_semantic_split`` = a
#: scan+hidden-OCR sandwich whose text layer is itself an unverified OCR pass. Both need an
#: independent vision witness before the read may be trusted.
_ESCALATION_PENDING_STATUSES = ("garble_suspect", "source_semantic_split")

#: PATHOLOGY / deferred strata: a potential reader/source defect or a resource deferral
#: surfaced for adjudication — a no-clause read whose CAUSE is now typed (the split of
#: the old blanket ``pdf_no_clause``), an oversize skip, or a hard error. NEVER folded
#: into the clean count: a "0 divergences" pass with a nonzero pathology surface is NOT
#: a clean certification.
_PATHOLOGY_STATUSES = (
    "pdf_no_amend_verb",
    "pdf_amend_verb_unparsed",
    "pdf_page_window_exhausted",
    "pdf_oversize",
    "error",
)

#: The three PDF-no-clause sub-causes the discriminator emits (honest reasons that
#: replaced the single ``pdf_no_clause`` bucket). ``garble_suspect`` escalates; the other
#: two are retried once with the reading-fidelity recoveries before being deferred.
_PDF_NO_CLAUSE_STATUSES = (
    "garble_suspect",
    "pdf_no_amend_verb",
    "pdf_amend_verb_unparsed",
)
_PDF_NO_CLAUSE_RETRYABLE = ("pdf_no_amend_verb", "pdf_amend_verb_unparsed")

#: The full non-compared set (SINGLE authority; ``fi_he_ir_corpus`` imports this — no
#: dead duplicate). Any status not in ``{"compared"} ∪ this`` is a bug.
_NON_COMPARED_STATUSES = (
    _BENIGN_NONCOMPARED_STATUSES + _ESCALATION_PENDING_STATUSES + _PATHOLOGY_STATUSES
)

# --------------------------------------------------------------------------- #
# Typed failures                                                              #
# --------------------------------------------------------------------------- #


def diff_proposed_ops(
    xml_ops: tuple[HEFlatOp, ...], pdf_ops: tuple[HEFlatOp, ...]
) -> tuple[OpDivergence, ...]:
    """Op-level diff of the XML (reference) proposed ops against the PDF (under-test) ops.

    Ops are matched by ``target_ref`` (canonicalized through
    :func:`_canon_ordinal_homograph_key` so the capital-``I``/digit-``1`` glyph homograph in an
    old-format ordinal token pairs); a matched pair with the same action is ``matched``, a
    different action is ``kind_mismatch``.  A target only on the XML side is ``op_missing_in_pdf``;
    only on the PDF side is ``op_extra_in_pdf``.  Ordering is deterministic (XML reading order
    first, then PDF-only ops).  First-wins on a duplicate target within one witness (rare;
    rinnakkaistekstit dupes and a glyph-homograph re-read of one op collapse here).
    """

    def _index(flat: tuple[HEFlatOp, ...]) -> dict[str, HEFlatOp]:
        idx: dict[str, HEFlatOp] = {}
        for op in flat:
            idx.setdefault(_canon_ordinal_homograph_key(op.target_ref), op)
        return idx

    pdf_idx = _index(pdf_ops)
    out: list[OpDivergence] = []
    seen: set[str] = set()

    for op in xml_ops:
        ref = op.target_ref
        key = _canon_ordinal_homograph_key(ref)
        if key in seen:
            continue
        seen.add(key)
        pdf_op = pdf_idx.get(key)
        if pdf_op is None:
            out.append(
                OpDivergence(
                    kind="op_missing_in_pdf",
                    target_ref=ref,
                    xml_op=op.render,
                    pdf_op=None,
                    detail="proposed op present in XML IR, absent from PDF IR",
                )
            )
        elif pdf_op.action == op.action:
            out.append(
                OpDivergence(
                    kind="matched", target_ref=ref, xml_op=op.render, pdf_op=pdf_op.render, detail=""
                )
            )
        else:
            out.append(
                OpDivergence(
                    kind="kind_mismatch",
                    target_ref=ref,
                    xml_op=op.render,
                    pdf_op=pdf_op.render,
                    detail=f"same target, op kind differs: xml={op.action} pdf={pdf_op.action}",
                )
            )

    for op in pdf_ops:
        ref = op.target_ref
        key = _canon_ordinal_homograph_key(ref)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            OpDivergence(
                kind="op_extra_in_pdf",
                target_ref=ref,
                xml_op=None,
                pdf_op=op.render,
                detail="proposed op present in PDF IR, absent from XML IR",
            )
        )

    return tuple(out)


# --------------------------------------------------------------------------- #
# Out-of-scope witness-disagreement reclassification (metric integrity).       #
# --------------------------------------------------------------------------- #
#
# An omnibus HE amends MANY statutes (often incl. decrees/asetukset the law-level
# trusted XML models only a SUBSET of). When the PDF reads proposed ops on a statute the
# XML op-set never names, the outcome is one of THREE things, and honest typing must tell
# them apart — a benign catch-all that force-labels all three "witness disagreement" hides
# a target-misresolution DEFECT (the phase-1 lesson, in reverse):
#
#   (a) a GENUINE SECOND BILL — a real bill TITLE ("Laki <act>:n muuttamisesta") governs
#       the block; the PDF out-read a narrow oracle and is MORE complete. First-class
#       witness disagreement → ``pdf_out_of_scope_statute``.
#   (b) a GENUINE CONSEQUENTIAL REPEAL — a commencement clause of ANOTHER bill repeals a
#       provision of an outside act ("Tällä lailla kumotaan … vesilain (264/1961) 17 luvun
#       10 §."); a real proposed effect the law-level XML omits, but NOT a second bill (no
#       title). First-class witness disagreement → ``pdf_consequential_repeal`` — but ONLY the
#       op whose PROVISION is actually named in that clause; benigning is PER-OP, not per
#       statute, so a phantom op mis-attributed onto the same statute (e.g. a following act's
#       "24 ja 24 a §" span-slipped onto a statute whose clause names only "11 §") cannot ride
#       the statute-granular label and stays a first-class ``op_extra`` defect (case (c)).
#   (c) a PDF DEFECT — target MIS-ATTRIBUTION: the block has NEITHER a governing bill title
#       NOR a consequential-repeal head; it is phantom (a sibling bill's provisions cloned
#       onto the wrong statute by a span-boundary slip). Stays ``op_extra_in_pdf`` (defect).
#
# The gate is LABEL-INDEPENDENT and PDF-STRUCTURAL: it never reads the XML op-set to decide
# a type — only whether a title / consequential-repeal formula governs the citation in the
# lakiehdotus reading text. Statute-id present in the XML op-set (same-statute granularity)
# is not out-of-scope at all and STAYS ``op_extra_in_pdf``. The prior heuristic — "a
# CONTIGUOUS ≥3-op block on an XML-absent statute is a second bill" — was UNSOUND: a
# span-boundary slip (a consequential repeal grabbing a sibling bill's provision list, HE
# 114/1998) manufactures exactly such a "coherent block", and the size proxy force-benigned
# the phantom. Block size is no longer a criterion; the GOVERNING HEAD is.

#: A first-class witness-disagreement outcome (NOT a PDF defect): the PDF captured a whole
#: amendment block on a statute the trusted XML op-set omits, governed by a real bill TITLE
#: (omnibus-HE second bill).
_PDF_OUT_OF_SCOPE_STATUTE = "pdf_out_of_scope_statute"

#: A first-class witness-disagreement outcome (NOT a PDF defect): the PDF captured a
#: CONSEQUENTIAL REPEAL of an outside act's provision, embedded in another bill's
#: commencement/voimaantulo clause ("Tällä lailla kumotaan … (N/YEAR) … §."), which the
#: law-level XML op-set omits. A real proposed effect — PDF more complete — but NOT a
#: titled second bill, so it is typed distinctly rather than folded into either bucket.
_PDF_CONSEQUENTIAL_REPEAL = "pdf_consequential_repeal"

#: A VISION-CORROBORATED payload recovery: a matched op whose geom body diffed from the
#: trusted XML body as a spurious ``payload_mismatch`` caused by a CORRUPT-FONT text layer
#: (a broken CMap mapping glyphs to wrong-but-legible shapes), which an INDEPENDENT vision
#: read of the rendered page reconciled back to XML-equality via
#: :func:`~lawvm.ingest.text_layer_repair.reconcile_vision_tokens` (single-letter glyph
#: substitutions only, never consulting the XML). Typed DISTINCTLY from ``payload_mismatch``
#: (it is no longer an open defect) but NEVER folded into the deterministic ``exact`` headline:
#: a vision recovery is a receipted, separately-bucketed CANDIDATE — ``exact`` stays the
#: byte-reproducible free-lane count, ``corroborated`` is the vision-witness lift.
_PDF_PAYLOAD_CORROBORATED = "payload_corroborated"

#: A payload dimension whose SOURCE reading was independently pixel-corroborated (an
#: :func:`~lawvm.ingest.text_layer_repair.reconcile_vision_tokens` substitution graduated on
#: independent-pair support ALONE — never the XML) yet whose FROZEN reading STILL differs from
#: the XML reference. This is the honest ``witness_disagreement`` outcome of the two-stage
#: source⊥reference split: the pixels genuinely read a body the reference does not carry, so it
#: is a real content difference (an ``oracle_suspect`` candidate), NOT a corrupt read to be
#: masked and NOT a graduated corroboration. Typed DISTINCTLY from an unadjudicated
#: ``payload_mismatch`` (whose source was never confronted) and from ``payload_corroborated``
#: (source agrees with the reference); NEVER silently dropped. The reference selects neither the
#: frozen source reading nor its typing — only whether it happens to agree.
_PDF_PAYLOAD_WITNESS_DISAGREEMENT = "payload_witness_disagreement"

#: The language/semantic-prior tag of THIS harness's readers. HE bodies are Finnish, so both
#: the primary Qwen vision witness and a same-model second-scale read carry the Finnish LM
#: prior — a semantic-prior misread (``Å``→``Ä``, expected-word hallucination) they SHARE, so
#: they never corroborate each other. A decorrelating second witness must carry a DIFFERENT
#: (or absent) prior (a Swedish-primary OCR / parallel-text leg, or a deterministic no-prior
#: extraction). See :mod:`lawvm.ingest.text_layer_repair` (the two independence axes).
_FI_LM_PRIOR = lm_prior("fin")


# --------------------------------------------------------------------------- #
# Disposition derivation for the HE-PAYLOAD claim family (ADDITIVE / read-only) #
# --------------------------------------------------------------------------- #
#
# The typed :class:`~lawvm.core.source_document.disposition.Disposition` contract, seeded on
# ONE claim family: the HE proposed-op PAYLOAD dimension. This is a DERIVATION layer over the
# existing ``payload_*`` status strings — it renames/removes nothing and the per-op OpDivergence
# stream + the corpus wire output are UNCHANGED. :func:`payload_disposition` maps an existing
# payload status → its Disposition; the census (:func:`payload_disposition_census`) tallies it.

#: The op-payload STATUS a matched op ends in, as an explicit value the derivation maps over.
#: "exact" is IMPLICIT in the op-diff stream — a matched op whose proposed body is EQUAL to the
#: XML under :func:`text_equivalence` leaves no residual and appends NO divergence; the three
#: non-exact statuses are the ``OpDivergence.kind`` values the payload stage emits
#: (:data:`payload_mismatch <fi_he_ir_compare>` literal, :data:`_PDF_PAYLOAD_CORROBORATED`,
#: :data:`_PDF_PAYLOAD_WITNESS_DISAGREEMENT`). Named here so the mapping is closed + total.
_PAYLOAD_STATUS_EXACT = "exact"
_PDF_PAYLOAD_MISMATCH = "payload_mismatch"

#: The HE-level compare_status under which a payload claim can never even be READ: a scan+hidden-
#: OCR sandwich (an escalation-pending stratum, :data:`_ESCALATION_PENDING_STATUSES`). It maps to
#: an HE-level :class:`Unresolved` payload disposition (the source semantic split blocks reading).
_PAYLOAD_STATUS_SOURCE_SEMANTIC_SPLIT = "source_semantic_split"


def _fold_set_fingerprint() -> str:
    """A stable short fingerprint of the DECLARED inert-encoding fold set the payload quotients
    over (:class:`~lawvm.core.op_equivalence.EncodingFold`).

    Reuses the existing ``op_equivalence`` quotient — it does NOT reinvent equivalence — and
    RE-KEYS automatically if the closed fold set changes (a changed inert quotient is a changed
    equivalence, so its ``equivalence_id`` must change). Order-independent (sorted member values).
    """
    joined = "|".join(sorted(f.value for f in EncodingFold))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


#: Fingerprint of the inert-encoding fold set the payload ``text_equivalence`` folds over.
FOLD_SET_FINGERPRINT = _fold_set_fingerprint()

#: Behavior version of the shared clause parser — bumped BY HAND when a change to
#: :func:`lawvm.finland.he_branch_parser._parse_one_clause` alters its OUTPUT for some input (not
#: on inert refactors). It makes the ``equivalence_id`` re-key on a genuine BEHAVIOR change,
#: closing the "same name, changed behavior ⇒ stale equivalence claim" gap (Sol review) that a
#: bare qualified name has, while avoiding the churn a pure source-hash would suffer on inert

#: artifact + params + ICU/shaping deps); this version is the interim bridge.

#: The composed ``equivalence_id`` a payload ReferenceExact / Corroborated is proven under:
#: reference-equivalent THROUGH the shared parser AND modulo the inert prose fold set.
FI_HE_PAYLOAD_EQUIVALENCE_ID = compose_equivalence(
    reference_equivalent_under_parser(PARSER_ID),
    prose_inert_equivalence(FOLD_SET_FINGERPRINT),
)

#: The DECLARED, content-addressed descriptor of THIS equivalence (P3.2 measurement slice).
#: ADDITIVE: it DESCRIBES + fingerprints the equivalence ``compare_he`` already applies — it
#: changes no verdict and no disposition. Its ``.equivalence_id`` reproduces
#: :data:`FI_HE_PAYLOAD_EQUIVALENCE_ID` exactly (asserted in ``test_fi_he_op_equivalence_spec``),
#: so the ReferenceExact / ``payload_disposition`` path now has a content-addressed ``spec_id``
#: identity available alongside the equivalence id it is proven under. The matching-key
#: ordinal-homograph fold (:func:`_canon_ordinal_homograph_key`) is passed IN so its behaviour is
#: captured in the spec's behaviour fingerprint (the spec module stays import-clean of this one).
#: P3.2b: a later "normalise at comparison time, not read time" refactor is GATED on the masking
#: measurement this spec's identity anchors (see :mod:`lawvm.tools.fi_he_equivalence_masking`).
HE_OP_EQUIVALENCE_SPEC: HEOpEquivalenceSpec = build_he_op_equivalence_spec(
    parser_id=PARSER_ID,
    fold_set_fingerprint=FOLD_SET_FINGERPRINT,
    matching_key_normalizer=_canon_ordinal_homograph_key,
)

#: The calibration stratum HE payload readings belong to (born-digital Finnish government-
#: proposal prose — the free geom lane). Carried on a payload :class:`Corroborated` so a later
#: empirical risk bound is scoped to the stratum it was measured on.
FI_HE_PAYLOAD_STRATUM = "fi_he_born_digital_prose"

#: The independence pattern a payload :class:`Corroborated` rests on: the geom reading + an
#: INDEPENDENT vision read of the rendered page agreeing on the reconciled glyphs (never the XML
#: reference — see :func:`_corroborate_payload`).
_PAYLOAD_EVIDENCE_PATTERN = "independent_pixel_pair"


def payload_disposition(
    payload_status: str,
    *,
    reference_id: str = "",
    independent_disposition: Disposition | None = None,
) -> Disposition:
    """Map an existing HE-op payload STATUS → its typed :class:`Disposition` (pure, total).

    The DERIVATION seed for the HE-payload claim family — read-only over the existing statuses,
    it changes no wire output. Closed mapping:

      * ``exact``                       → :class:`Unresolved` (``independent_path_unavailable``) BY
                                          DEFAULT (Sol ruling §4.1). A shared-parser "exact" means
                                          both witnesses (XML + PDF) agreed THROUGH ONE clause
                                          parser — an agreement that cannot convict that parser, so
                                          it is only reference-equivalent-under-that-parser, NEVER
                                          proven operation-correct. It earns :class:`ReferenceExact`
                                          ONLY when this specific unit ALSO carries a successful
                                          INDEPENDENT lowering + non-masking payload comparison +
                                          dual-apply agreement — supplied as ``independent_disposition``
                                          (the terminal disposition from
                                          :func:`lawvm.finland.he_independent_lowering.independent_promotion`);
                                          when it is a ``ReferenceExact`` this returns it, otherwise
                                          it returns that independent verdict (a masking-risk /
                                          apply-disagreement / path-unavailable Unresolved). The
                                          shared-parser exact COUNT survives only as a DIAGNOSTIC
                                          (``exact_match_rate`` / ``n_exact``), never in the
                                          ReferenceExact bucket.
      * ``payload_corroborated``        → :class:`Unresolved` (``calibration_insufficient``) — an
                                          independent pixel pair reconciled a corrupt-font body
                                          toward pixel consensus (a SETTLED candidate), but no
                                          empirical risk bound is calibrated for this stratum yet
                                          (Tier-2 error-bar work), and the mission forbids an
                                          uncalibrated ``Corroborated`` (cold-start rule): it waits
                                          for calibration, carrying the pattern+stratum to bound.
      * ``payload_mismatch``            → :class:`Unresolved` (``content_difference``) — a residual
                                          the inert quotient could not close, unadjudicated.
      * ``payload_witness_disagreement``→ :class:`Unresolved` (``witness_disagreement``) — an
                                          independently corroborated source reading that still
                                          differs from the reference.
      * ``source_semantic_split``       → :class:`Unresolved` (``source_semantic_split``) — the
                                          HE is a scan+hidden-OCR sandwich; the payload could not
                                          be trusted to read at all (a vision-reread escalation).

    Raises ``ValueError`` on any other status (the mapping is total over the declared set).
    """
    if payload_status == _PAYLOAD_STATUS_EXACT:
        # SHARED-PARSER EXACT IS NOT ReferenceExact (Sol ruling §4.1). Promote ONLY on a supplied
        # independent verdict (typed independent lowering + non-masking + dual-apply agreement);
        # absent that, the honest terminal state is Unresolved(INDEPENDENT_PATH_UNAVAILABLE).
        if independent_disposition is not None:
            return independent_disposition
        return Unresolved(
            reason=UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE,
            required_action="independent_lower",
        )
    if payload_status == _PDF_PAYLOAD_CORROBORATED:
        # An independent pixel pair RECONCILED a corrupt-font body toward pixel consensus — a
        # settled CANDIDATE. But no empirical risk bound is calibrated for this stratum yet
        # (Tier-2), and the mission forbids an uncalibrated ``Corroborated`` (cold-start rule):
        # carry it as ``Unresolved`` pending calibration, tagging the pattern+stratum a bound must
        # be measured over. It graduates to ``Corroborated`` only once T2 supplies that bound.
        return Unresolved(
            reason=UnresolvedReason.CALIBRATION_INSUFFICIENT,
            required_action=f"calibrate:{_PAYLOAD_EVIDENCE_PATTERN}@{FI_HE_PAYLOAD_STRATUM}",
        )
    if payload_status == _PDF_PAYLOAD_MISMATCH:
        return Unresolved(reason=UnresolvedReason.CONTENT_DIFFERENCE)
    if payload_status == _PDF_PAYLOAD_WITNESS_DISAGREEMENT:
        return Unresolved(reason=UnresolvedReason.WITNESS_DISAGREEMENT)
    if payload_status == _PAYLOAD_STATUS_SOURCE_SEMANTIC_SPLIT:
        return Unresolved(
            reason=UnresolvedReason.SOURCE_SEMANTIC_SPLIT,
            required_action="vision_reread",
        )
    raise ValueError(
        f"no payload Disposition mapping for status {payload_status!r} (declared: "
        f"{_PAYLOAD_STATUS_EXACT!r}, {_PDF_PAYLOAD_CORROBORATED!r}, {_PDF_PAYLOAD_MISMATCH!r}, "
        f"{_PDF_PAYLOAD_WITNESS_DISAGREEMENT!r}, {_PAYLOAD_STATUS_SOURCE_SEMANTIC_SPLIT!r})"
    )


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


def _reclassify_out_of_scope_second_bills(
    divergences: tuple[OpDivergence, ...], xml_ops: tuple[HEFlatOp, ...], flat: str
) -> tuple[OpDivergence, ...]:
    """Retype XML-absent ``op_extra`` blocks by their GOVERNING HEAD (metric integrity).

    Scans the divergence stream (``op_extra`` divergences are emitted contiguously, in PDF
    reading order, at the tail of :func:`diff_proposed_ops`). A maximal CONTIGUOUS run of
    ``op_extra_in_pdf`` divergences sharing ONE statute-id that is ABSENT from the XML op-set
    is classified LABEL-INDEPENDENTLY by what governs that statute in ``flat`` (the
    lakiehdotus reading text):

    * a real bill TITLE (:func:`_titled_bill_statute_ids`) → :data:`_PDF_OUT_OF_SCOPE_STATUTE`
      (genuine second bill, PDF more complete) — whole-block;
    * a consequential-repeal clause (:func:`_consequential_repeal_named_provisions`) →
      :data:`_PDF_CONSEQUENTIAL_REPEAL`, but PER-OP: only the op whose PROVISION reference is
      ACTUALLY NAMED in the "Tällä lailla kumotaan … (sid) <provision> §" clause (or every op
      when the WHOLE act is repealed) is benigned; any OTHER op on that statute STAYS
      ``op_extra_in_pdf`` (a phantom mis-attributed onto ``sid`` — HE 300/2022 cloned
      ``(812/2000) 24 ja 24 a §`` onto ``785/1992`` whose clause names only ``11 §``). A
      statute-granular mask absolved that phantom; provision-granular benigning surfaces it.
    * NEITHER a title NOR a consequential repeal of ``sid`` → left as ``op_extra_in_pdf`` (a
      phantom target-misresolution DEFECT — a "coherent" block with no governing head).

    Block SIZE is deliberately NOT a criterion (the prior ``≥3`` proxy force-benigned exactly
    the phantom block a span-boundary slip manufactures). Any op on a statute-id the XML
    op-set DOES name (same-statute granularity) is not out-of-scope and STAYS
    ``op_extra_in_pdf``. Only the ``kind``/``detail`` of reclassified rows change; ``matched``
    / ``op_missing_in_pdf`` / ``kind_mismatch`` / ``payload_mismatch`` rows are untouched.
    """
    xml_statute_ids = {_statute_id_of(op.target_ref) for op in xml_ops}
    xml_statute_ids.discard("")
    titled_ids = _titled_bill_statute_ids(flat)
    out = list(divergences)
    n = len(out)
    i = 0
    while i < n:
        d = out[i]
        sid = _statute_id_of(d.target_ref)
        if d.kind != "op_extra_in_pdf" or not sid or sid in xml_statute_ids:
            i += 1
            continue
        # Extend a contiguous run of op_extra on this same absent statute-id.
        j = i + 1
        while (
            j < n
            and out[j].kind == "op_extra_in_pdf"
            and _statute_id_of(out[j].target_ref) == sid
        ):
            j += 1
        block = j - i
        if sid in titled_ids:
            # Genuine omnibus second bill — whole-block witness disagreement.
            detail = (
                f"PDF captured a {block}-op amendment block on statute {sid}, GOVERNED BY A "
                "REAL BILL TITLE (Laki … muuttamisesta) yet ABSENT from the trusted XML op-set "
                "— the genuine second-bill signature of an omnibus HE whose XML models only a "
                "subset of amended statutes; first-class witness disagreement (PDF more "
                "complete), NOT a PDF op_extra defect"
            )
            for k in range(i, j):
                out[k] = replace(out[k], kind=_PDF_OUT_OF_SCOPE_STATUTE, detail=detail)
            i = j
            continue
        prov = _consequential_repeal_named_provisions(flat, sid)
        if prov is not None:
            # PER-OP: benign ONLY the op whose provision is NAMED in the repeal clause (or every
            # op when the whole act is repealed); a non-named op on ``sid`` is a phantom
            # (mis-attributed from a sibling bill) and STAYS op_extra_in_pdf — a defect the
            # statute-granular mask used to silently absolve.
            whole_act, named = prov
            for k in range(i, j):
                sec = _op_provision_section_token(out[k].target_ref)
                if not (whole_act or sec in named):
                    continue
                where = "the whole act" if whole_act else f"provision {sec or '(statute-level)'}"
                out[k] = replace(
                    out[k],
                    kind=_PDF_CONSEQUENTIAL_REPEAL,
                    detail=(
                        f"PDF captured a consequential repeal of statute {sid} {where} via a "
                        "commencement clause (Tällä lailla kumotaan … (N/YEAR) … §.) of another "
                        "bill — a real proposed effect the law-level XML op-set omits; "
                        "first-class witness disagreement (PDF more complete), the NAMED "
                        "provision of the repeal clause, NOT a titled second bill and NOT a "
                        "defect"
                    ),
                )
        i = j
    return tuple(out)


def _word_overlap(xml_text: str, pdf_text: str) -> float:
    """Fraction of the XML body's word multiset covered by the PDF body's word set."""
    xw = _WORD_RE.findall((xml_text or "").lower())
    if not xw:
        return 0.0
    pw = set(_WORD_RE.findall((pdf_text or "").lower()))
    return sum(1 for w in xw if w in pw) / len(xw)


@dataclass(frozen=True, slots=True)
class _PayloadExact:
    """One matched op whose proposed BODY reproduced the XML reference EXACTLY (accepted unit).

    The per-op residue of the payload census's ``reference_exact`` count (see
    :func:`payload_disposition_census`): a matched op that reached the payload comparison and
    left NO residual under the inert-fold quotient. ``candidate_body`` is the SOURCE (PDF)
    reading of the body — the candidate a blind auditor confronts against the source page,
    NEVER the XML reference — so surfacing it leaks nothing about the answer key.
    """

    target_ref: str
    action: str
    candidate_body: str


@dataclass(frozen=True, slots=True)
class PayloadDiffResult:
    """Outcome of the payload stage over one HE's matched proposed ops."""

    divergences: tuple[OpDivergence, ...]
    compared: int
    deferred: int
    skipped: int
    #: Ops a vision witness reconciled from ``payload_mismatch`` → ``payload_corroborated``
    #: (0 on the free offline / cold-store lane). Their receipts feed the corroboration
    #: statistics substrate (never a certification — see :data:`_PDF_PAYLOAD_CORROBORATED`).
    corroborated: int = 0
    receipts: tuple[CorroborationReceipt, ...] = ()
    #: The ACCEPTED payload units — the per-op residue of the ``reference_exact`` census count
    #: (each is one matched op whose body left no residual). Carried only to seed the ACCEPTED-
    #: UNIT AUDIT (T2.1); it is a derived read-only projection, never serialized on the default
    #: wire, so the free sweep stays byte-identical.
    exact_units: tuple["_PayloadExact", ...] = ()


#: DIAGNOSTIC-ONLY display toggle (does NOT touch the equality decision, the fold set,
#: or any counting). When set, a ``payload_mismatch`` divergence's ``detail`` carries the
#: FULL canonical XML/PDF payloads instead of the 80-char truncated preview, so the residual
#: JSONL can be adjudicated into sub-causes off-line. Off by default → text/JSON unchanged.
_EMIT_FULL_PAYLOADS = False


def set_emit_full_payloads(flag: bool) -> None:
    """Diagnostic switch: emit untrimmed payloads in ``payload_mismatch`` details."""
    global _EMIT_FULL_PAYLOADS
    _EMIT_FULL_PAYLOADS = bool(flag)


def _payload_preview(text: str) -> str:
    """Whitespace-flatten a canonical payload for the detail string.

    Truncates to :data:`_PAYLOAD_CANON_TRIM` unless the diagnostic
    :data:`_EMIT_FULL_PAYLOADS` toggle is set (then the full body is emitted).
    """
    flat = " ".join(text.split())
    if _EMIT_FULL_PAYLOADS:
        return flat
    return flat if len(flat) <= _PAYLOAD_CANON_TRIM else flat[:_PAYLOAD_CANON_TRIM] + "…"


def diff_proposed_payloads(
    xml_bodies: dict[tuple[str, str], str],
    pdf_bodies: dict[tuple[str, str], str],
    matched_ops: tuple[HEFlatOp, ...],
    *,
    vision_reader: "VisionReader | None" = None,
    vision_reader_2: "VisionReader | None" = None,
    vision_reader_2_lineage: str = QWEN_VISION,
    vision_reader_2_prior: str = _FI_LM_PRIOR,
    he_id: str = "",
    pdf_locator: str = "",
    witness_prompt: str = "",
    witness_model: str = "",
) -> PayloadDiffResult:
    """Compare the proposed BODY TEXT of each matched op across witnesses.

    REPEAL / commencement / expiry ops are skipped (no proposed body); a target whose
    body is absent on either witness — or whose PDF segment shares too few words with the
    XML body to be the same provision (a geom segmentation miss) — is TYPE-DEFERRED;
    otherwise the two bodies are compared with :func:`text_equivalence` and a surviving
    residual becomes a ``payload_mismatch``.

    Both body maps are keyed by ``(statute-id, section label)`` (the op's bill scope), so
    an omnibus HE's cross-bill "N §" reuse never pairs bill A's "17 §" body against bill B's
    "17 §" op. Each ``(statute, label)`` scope is compared once (first op in it).

    ``vision_reader`` is the OPTIONAL vision witness for the CORROBORATE edge (``None`` =
    the free offline lane, byte-identical to today). When injected, a residual-bearing body
    is confronted against an INDEPENDENT read of its rendered page: the reader is asked for
    the page's vision transcription (via the content-addressed store — a warm HIT replays
    deterministically, a cold lookup returns empty and this is a no-op), that read is
    token-reconciled against the geom body by :func:`~lawvm.ingest.text_layer_repair.
    reconcile_vision_tokens` (single-letter glyph substitutions ONLY, never reading the XML)
    in TWO IRREVERSIBLE stages (source adjudication ⊥ reference comparison, see
    :func:`_corroborate_payload`): Stage 1 FREEZES a pixel-adjudicated source reading decided
    by independent-pair support ALONE; Stage 2 compares that frozen reading to the XML. Equal ⇒
    ``payload_corroborated`` (source agrees with the reference); unequal ⇒ an independently
    corroborated source reading that still differs from the reference survives as a typed
    ``payload_witness_disagreement`` (never dropped). The reference NEVER selects which source
    reading is frozen — only whether it happens to agree. When no witness reads the page (cold
    store / offline) the byte-identical ``payload_mismatch`` stands.
    """
    out: list[OpDivergence] = []
    compared = deferred = skipped = corroborated = 0
    receipts: list[CorroborationReceipt] = []
    exact_units: list[_PayloadExact] = []
    seen_labels: set[tuple[str, str]] = set()
    for op in matched_ops:
        if op.action in ("repeal", "commencement", "expiry"):
            skipped += 1
            continue
        label = _section_label_of(op.target_ref)
        key = (_statute_id_of(op.target_ref), label)
        if not label or key in seen_labels:
            deferred += 1
            continue
        seen_labels.add(key)
        xml_text = xml_bodies.get(key)
        pdf_text = pdf_bodies.get(key)
        if xml_text is None or pdf_text is None:
            deferred += 1
            continue
        if _word_overlap(xml_text, pdf_text) < _PAYLOAD_OVERLAP_MIN:
            # PDF segment did not capture this provision's body (geom scramble) — defer.
            deferred += 1
            continue
        compared += 1
        # P3.2b: this is the SYMMETRIC comparison-time normalisation both witnesses already pass
        # through — the intended home of the "normalise at comparison time, not read time"
        # refactor (keep the PDF reading RAW; apply the declared HE_OP_EQUIVALENCE_SPEC folds only
        # HERE). GATED on the masking measurement: the P3.2 battery
        # (tools.fi_he_equivalence_masking) shows the shared fold set masks 0/N material mutants,
        # so the common mode is not (yet) the priority to break — do not refactor before re-measuring.
        eq = text_equivalence(xml_text, pdf_text)
        if not eq.residual():
            # An ACCEPTED payload unit: the source body reproduced the reference under the
            # inert-fold quotient. Record it (source reading only) to seed the accepted-unit
            # audit; this never touches the count or the wire, only the audit projection.
            exact_units.append(
                _PayloadExact(target_ref=op.target_ref, action=op.action, candidate_body=pdf_text)
            )
            continue
        # A residual payload_mismatch. Confront it with the independent vision witness (if
        # any): a CORRUPT-FONT text layer (garbled-but-legible glyphs) is reconciled against
        # the rendered page's pixels. The reconcile NEVER consults the XML to DECIDE a
        # substitution (only single-letter geom↔vision glyph confusions on independent-pair
        # support), so the frozen SOURCE reading is label-independent; the XML enters only in
        # the SEPARATE downstream comparison that types the frozen reading agrees / disagrees.
        outcome = _corroborate_payload(
            xml_text,
            pdf_text,
            vision_reader=vision_reader,
            vision_reader_2=vision_reader_2,
            vision_reader_2_lineage=vision_reader_2_lineage,
            vision_reader_2_prior=vision_reader_2_prior,
            he_id=he_id,
            target_ref=op.target_ref,
            pdf_locator=pdf_locator,
            witness_prompt=witness_prompt,
            witness_model=witness_model,
        )
        if outcome is not None:
            # The source was pixel-adjudicated (Stage 1). Record the confrontation receipt and
            # emit the Stage-2-typed divergence; only a reading that AGREES with the reference
            # is counted a graduated corroboration (the survivor is a typed witness_disagreement,
            # never dropped).
            receipts.append(outcome.receipt)
            out.append(outcome.divergence)
            if outcome.agrees_with_reference:
                corroborated += 1
            continue
        folds = ",".join(f.value for f in eq.folds) or "none"
        out.append(
            OpDivergence(
                kind="payload_mismatch",
                target_ref=op.target_ref,
                xml_op=op.render,
                pdf_op=op.render,
                detail=(
                    f"proposed body differs beyond inert encoding (folds fired: {folds}); "
                    f"xml={_payload_preview(eq.left_canon)!r} pdf={_payload_preview(eq.right_canon)!r}"
                ),
            )
        )
    return PayloadDiffResult(
        tuple(out), compared, deferred, skipped, corroborated=corroborated,
        receipts=tuple(receipts), exact_units=tuple(exact_units),
    )


@dataclass(frozen=True, slots=True)
class _PayloadWitnessOutcome:
    """The outcome of confronting a residual ``payload_mismatch`` with the vision witness(es).

    Emitted by :func:`_corroborate_payload` after its TWO IRREVERSIBLE stages (source
    adjudication ⊥ reference comparison). ``divergence`` is the Stage-2-typed row and
    ``receipt`` records the confrontation (never dropped). ``agrees_with_reference`` is the
    Stage-2 verdict on the FROZEN source reading: ``True`` ⇒ the pixel-corroborated source
    matches the XML (a graduated ``payload_corroborated``); ``False`` ⇒ it is independently
    corroborated yet STILL differs from the XML (a typed ``payload_witness_disagreement``). The
    reference never selected the frozen reading — only whether it happens to agree.
    """

    divergence: OpDivergence
    receipt: CorroborationReceipt
    agrees_with_reference: bool


def _corroborate_payload(
    xml_text: str,
    pdf_text: str,
    *,
    vision_reader: "VisionReader | None",
    vision_reader_2: "VisionReader | None" = None,
    vision_reader_2_lineage: str = QWEN_VISION,
    vision_reader_2_prior: str = _FI_LM_PRIOR,
    he_id: str,
    target_ref: str,
    pdf_locator: str,
    witness_prompt: str,
    witness_model: str,
) -> "_PayloadWitnessOutcome | None":
    """Adjudicate a corrupt-font ``payload_mismatch`` via independent vision read(s).

    TWO IRREVERSIBLE STAGES keep SOURCE adjudication ⊥ REFERENCE comparison, so the XML can
    never *select* which source reading is accepted — graduation of the source reading rests on
    independent pixel-witness support ALONE:

    * **Stage 1 — source adjudication (NO reference in scope).**
      :func:`~lawvm.ingest.text_layer_repair.reconcile_vision_tokens` reconciles the geom body
      against the witnesses and FREEZES a pixel-adjudicated source reading. Each glyph
      substitution graduates only when the agreeing witnesses are INDEPENDENT on BOTH axes
      (different lineage AND not a shared language prior); the XML is NOT passed in and plays no
      part in this decision. The primary witness is Qwen vision with the harness's Finnish prior
      (:data:`_FI_LM_PRIOR`); the SECOND reader declares its own ``vision_reader_2_lineage`` and
      ``vision_reader_2_prior`` (both default to the SAME Qwen/Finnish signature — a second
      render scale, which is CORRELATED and therefore does NOT corroborate). Support needs a
      genuinely decorrelated second reader: a distinct lineage (``text_layer`` / OCR / MinerU)
      carrying a DIFFERENT or ABSENT language prior. With no independent-pair support the
      reconcile leaves the body byte-identical and this returns ``None`` (the caller keeps the
      byte-identical ``payload_mismatch``).

    * **Stage 2 — reference comparison (separate, downstream).** The FROZEN source reading is
      compared to the XML with :func:`text_equivalence`. EQUAL ⇒ a ``payload_corroborated`` row
      (the corroborated source matches the reference). UNEQUAL ⇒ a ``payload_witness_disagreement``
      row: an independently corroborated source reading that still differs from the reference (a
      genuine content difference / ``witness_disagreement``), reported against the FROZEN
      (pixel-corrected) reading — never dropped, never masked toward the XML.

    Returns ``None`` iff no witness is present or reads the page, or the reconcile found no
    independent-pair support (byte-identical free / cold lane); otherwise a
    :class:`_PayloadWitnessOutcome`. The witness is confronted through the reused
    :class:`~lawvm.ingest.corroboration.EscalationPending` seam (``PAYLOAD_DISPUTE``); the
    emitted receipt RECORDS the confrontation (``verdict_changed`` — the geom candidate was a
    corrupt read the witnesses corrected) and is a candidate, not a certification.
    """
    if vision_reader is None:
        return None
    pending = EscalationPending(
        unit_id=he_id,
        kind=EscalationKind.PAYLOAD_DISPUTE,
        reason=f"corrupt-font payload dispute at {target_ref}",
        region=pdf_locator,
        candidate_text=pdf_text,
        candidate_op_summary=target_ref,
    )
    vision_text = vision_reader(pending) or ""
    if not vision_text.strip():
        return None  # cold store / witness could not read the page → no-op (byte-identical)
    # The primary read is Qwen vision with the harness's Finnish LM prior. A second reader adds
    # its declared (lineage, prior); a same-signature second scale is CORRELATED and never
    # corroborates. Support needs a reader independent on BOTH axes (see the module doc).
    witnesses = [VisionWitness(vision_text, QWEN_VISION, _FI_LM_PRIOR)]
    vision_text_2 = vision_reader_2(pending) if vision_reader_2 is not None else None
    if vision_text_2 and vision_text_2.strip():
        witnesses.append(
            VisionWitness(vision_text_2, vision_reader_2_lineage, vision_reader_2_prior)
        )
    # ---- Stage 1: SOURCE adjudication (the XML is NOT in scope of this decision) -------------
    rec = reconcile_vision_tokens(pdf_text, witnesses)
    if not rec.changed:
        return None  # no independent-pair support → no frozen source repair (byte-identical)
    frozen_source = rec.repaired_text  # FROZEN pixel-adjudicated source reading
    # ---- Stage 2: REFERENCE comparison (separate) — decides agrees / disagrees, not the read --
    eq = text_equivalence(xml_text, frozen_source)
    agrees_with_reference = not eq.residual()
    subs = ", ".join(f"{s.geom_token}→{s.vision_token}" for s in rec.substitutions)
    classes = sorted({c for s in rec.substitutions for c in s.corroborating_lineages})
    reads = f"cross-class vision corroboration ({'+'.join(classes)})"
    receipt = CorroborationReceipt(
        unit_id=he_id,
        kind=EscalationKind.PAYLOAD_DISPUTE,
        candidate=pdf_text,
        vision_read=frozen_source,
        agreed=False,
        verdict_changed=True,
        region=f"{pdf_locator}#{target_ref}",
        witness_fingerprint=witness_fingerprint(
            witness_prompt=witness_prompt, witness_model=witness_model
        ),
    )
    if agrees_with_reference:
        divergence = OpDivergence(
            kind=_PDF_PAYLOAD_CORROBORATED,
            target_ref=target_ref,
            xml_op=None,
            pdf_op=None,
            detail=(
                f"corrupt-font geom body reconciled to XML-equality by {reads} "
                f"({len(rec.substitutions)} glyph substitution(s): {subs}) — "
                "vision-corroborated, NOT deterministic-exact"
            ),
        )
        return _PayloadWitnessOutcome(divergence, receipt, agrees_with_reference=True)
    # Independently pixel-corroborated, yet the FROZEN source reading STILL differs from the XML:
    # a genuine content difference (witness_disagreement), reported against the corrected reading
    # (the reference did not select or discard it). Typed distinctly and NEVER dropped.
    folds = ",".join(f.value for f in eq.folds) or "none"
    divergence = OpDivergence(
        kind=_PDF_PAYLOAD_WITNESS_DISAGREEMENT,
        target_ref=target_ref,
        xml_op=None,
        pdf_op=None,
        detail=(
            f"independently pixel-corroborated source reading still differs from XML "
            f"(witness_disagreement via {reads}, {len(rec.substitutions)} glyph "
            f"substitution(s): {subs}; folds fired: {folds}); "
            f"xml={_payload_preview(eq.left_canon)!r} pdf={_payload_preview(eq.right_canon)!r}"
        ),
    )
    return _PayloadWitnessOutcome(divergence, receipt, agrees_with_reference=False)


# --------------------------------------------------------------------------- #
# XML-empty classification (typed benign / deferred strata).                   #
# --------------------------------------------------------------------------- #


def _xml_body_len(xml_bytes: bytes) -> int:
    from lxml import etree

    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return 0
    mb = root.find(f".//{{{_AKN_NS}}}mainBody")
    return len(_element_text(mb)) if mb is not None else 0


def _has_pdf_component_ref(xml_bytes: bytes) -> bool:
    return bool(re.search(rb"\.pdf|/media/", xml_bytes))


def _classify_xml_empty(xml_bytes: bytes, branch: HEParsedBranch) -> tuple[str, str]:
    """Classify an HE whose trusted XML lowered to zero comparable amendment ops.

    Returns ``(compare_status, detail)`` — one of ``xml_wrapper_only`` (thin body + a
    ``.pdf``/``media`` reference and no inline enacting clause), ``not_applicable``
    (no enactment clauses at all), ``new_statute_only`` (only new-law "säädetään"
    enactments), or ``xml_parse_incomplete`` (an amendment-verb clause the XML parser
    could not lower — an XML-side gap, deferred).
    """
    if (
        branch.enactment_sections_found == 0
        and _has_pdf_component_ref(xml_bytes)
        and _xml_body_len(xml_bytes) < _XML_WRAPPER_BODY_MAX_CHARS
    ):
        return (
            "xml_wrapper_only",
            "HE main.xml is a thin PDF-wrapper (no inline enacting clause, .pdf/media "
            "component ref) — content is PDF-only, comparison deferred to the PDF-as-source path",
        )
    if branch.parse_status == HEParseStatus.NOT_APPLICABLE or branch.enactment_sections_found == 0:
        return (
            "not_applicable",
            "no enactment clauses (treaty ratification / budget / purely-rationale HE) — "
            "no proposed law effects to compare",
        )
    # Enactment clauses present but zero amendment ops. Distinguish a pure new-statute
    # enactment ("säädetään:", no amendment verb) from a genuine XML parse gap.
    any_amend = any(
        _AMEND_VERB_RE.search(op.source_span_text) for op in branch.proposed_ops
    )
    findings_text = " ".join(
        getattr(f, "clause_text", "") for f in branch.parse_findings
    )
    if not any_amend and not _AMEND_VERB_RE.search(findings_text):
        return (
            "new_statute_only",
            "every enacting clause enacts a NEW law (säädetään) — no amendment operations "
            "against an existing statute to compare",
        )
    return (
        "xml_parse_incomplete",
        "amendment-verb enacting clause present but the trusted XML parser lowered it to "
        "zero ops (XML-side parse gap, not a PDF defect) — deferred",
    )


# --------------------------------------------------------------------------- #
# Top-level comparison + report.                                              #
# --------------------------------------------------------------------------- #

@dataclass(frozen=True, slots=True)
class AcceptedPayloadUnit:
    """One ACCEPTED payload op surfaced for the accepted-unit audit (T2.1).

    A matched op whose proposed body reproduced the trusted XML reference exactly (a payload
    ``reference_exact``). ``independent`` records whether the SAME op ALSO promoted to an
    INDEPENDENT ``ReferenceExact`` under the two-independent-paths dual-apply (the stronger
    stratum). ``candidate_body`` is the SOURCE (PDF) reading and ``source_locator`` the source
    page reference — the two fields a blind auditor needs; NEITHER the XML reference body nor
    the equivalence verdict is carried, so the audit projection is leak-free by construction.
    Populated ONLY when ``compare_he`` is called with ``collect_accepted=True`` (the default
    sweep leaves it empty and never serializes it, so the wire stays byte-identical).
    """

    he_id: str
    target_ref: str
    action: str
    candidate_body: str
    independent: bool
    source_locator: str


@dataclass(frozen=True, slots=True)
class HECompareResult:
    """The full outcome of one HE's XML↔PDF proposed-effect IR comparison."""

    he_id: str
    branch_id: str
    compare_status: str
    divergences: tuple[OpDivergence, ...]
    xml_op_count: int
    pdf_op_count: int
    detail: str = ""
    payload_compared: int = 0
    payload_deferred: int = 0
    payload_skipped: int = 0
    #: The CORROBORATE edge (populated ONLY when a vision witness is injected — the free
    #: offline sweep leaves both ``None``, so a witness-less row is byte-identical). When
    #: the status is escalation-pending and a witness is present, ``escalation_pending`` is
    #: the typed pending confronted and ``corroboration_receipt`` the witness's record
    #: (``None`` if the witness could not read the region → the unit stays pending).
    escalation_pending: EscalationPending | None = None
    corroboration_receipt: CorroborationReceipt | None = None
    #: PAYLOAD corroborations: ops a vision witness reconciled from ``payload_mismatch`` →
    #: ``payload_corroborated`` (0 / () on the free offline / cold-store lane). ``corroborated``
    #: is the count; ``payload_receipts`` the per-op receipts (the statistics substrate). NEVER
    #: folded into ``exact`` — a vision recovery is a receipted candidate, not a certification.
    corroborated: int = 0
    payload_receipts: tuple[CorroborationReceipt, ...] = ()
    #: ADDITIVE two-independent-paths census (T3.2), computed ONLY when ``compare_he`` is
    #: called with ``independent=True`` (the default free sweep leaves all three 0, so a
    #: default row is byte-identical). Of the matched ops, how many ALSO promote to an
    #: INDEPENDENT ``ReferenceExact`` (source read through the shared parser AND the trusted XML
    #: re-lowered through the independent AKN lowerer, agreeing under dual sentinel-application),
    #: vs stay ``INDEPENDENT_PATH_UNAVAILABLE`` (could not independently lower / out of the clean
    #: whole-section slice) or ``INDEPENDENT_APPLY_DISAGREEMENT`` (lowered but the dual-apply /
    #: payload check disagreed). NEVER folds into ``exact`` — it is a STRONGER, separately
    #: reported disposition, and shared-parser agreement ALONE never promotes here.
    independent_exact: int = 0
    independent_path_unavailable: int = 0
    independent_apply_disagreement: int = 0
    #: B1b: matched keys whose PDF SOURCE group is a WITHIN_SOURCE_CONTRADICTION (the single PDF
    #: witness extracted materially-different ops — e.g. REPLACE + REPEAL — for one target).
    #: EXCLUDED from the promotable set (emit NO independent ReferenceExact) and counted here.
    #: Nonzero only under ``independent=True``; NEVER folded into ``independent_exact``.
    independent_within_source_contradiction: int = 0
    #: The ACCEPTED payload units of THIS HE (T2.1 accepted-unit audit), populated ONLY when
    #: ``compare_he`` is called with ``collect_accepted=True``. Additive + never serialized on
    #: the default wire, so a default (no-audit) row is byte-identical.
    accepted_units: tuple[AcceptedPayloadUnit, ...] = ()
    #: COUNT of payload accepted units EXCLUDED from the audit because no genuine PDF source op
    #: was found for their key (fail-closed — never leak the XML target; see
    #: :func:`_assemble_accepted_units`). 0 today; surfaced in the audit manifest diagnostics.
    accepted_pdf_source_unresolved: int = 0

    @property
    def counts(self) -> dict[str, int]:
        c = {k: 0 for k in DIVERGENCE_KINDS}
        for d in self.divergences:
            c[d.kind] = c.get(d.kind, 0) + 1
        return c

    @property
    def typed_divergence_count(self) -> int:
        return sum(1 for d in self.divergences if d.kind != _BENIGN_MATCH)

    @property
    def exact_equivalent(self) -> bool:
        """True iff the PDF proposed-op IR is EXACTLY the XML IR (zero typed divergences).

        Only meaningful when ``compare_status == "compared"``.
        """
        return self.compare_status == "compared" and self.typed_divergence_count == 0


def _pdf_source_groups(
    pdf_flat: tuple[HEFlatOp, ...]
) -> tuple[dict[str, HEFlatOp], frozenset[str]]:
    """Group the PDF SOURCE ops by canonical key; return ``(representative_by_key, contradiction_keys)``.

    Closes the B1b false-ReferenceExact hole: the old first-wins ``setdefault`` per canonical key
    silently discarded a CONTRADICTORY within-PDF duplicate, so PDF ops ``[REPLACE T, REPEAL T]``
    against XML ``[REPLACE T]`` promoted ``REPLACE`` to exact and dropped the ``REPEAL``
    contradiction. The grouping is ORDER-INVARIANT and retains ALL source anchors before any
    dedup:

      * ONE op, or several BYTE/SEMANTIC-IDENTICAL ops (a duplicate-extraction — the same action
        on the same folded target; e.g. a rinnakkaisteksti reprint or a glyph-homograph re-read
        ``luku_11``≡``luku_II``): multiplicity is preserved, NOT fabricated into a contradiction —
        the first op is the group REPRESENTATIVE and the key may still promote if the XML agrees.
      * several MATERIALLY DIFFERENT ops — ``>1`` DISTINCT action for one canonical target
        (``REPLACE`` vs ``REPEAL``): the single PDF witness is SELF-CONTRADICTORY on that target,
        so the group is a :attr:`UnresolvedReason.WITHIN_SOURCE_CONTRADICTION` — it has NO
        representative and can NEVER first-wins one of its colliding ops into a promotion.

    The classification depends only on the SET of actions in the group, so it is invariant to the
    PDF reading order (a REPLACE-then-REPEAL and a REPEAL-then-REPLACE both contradict).
    """
    groups: dict[str, list[HEFlatOp]] = {}
    for op in pdf_flat:
        groups.setdefault(_canon_ordinal_homograph_key(op.target_ref), []).append(op)
    representatives: dict[str, HEFlatOp] = {}
    contradiction_keys: set[str] = set()
    for key, ops in groups.items():
        if len({op.action for op in ops}) > 1:
            contradiction_keys.add(key)  # materially-different ops → within-source contradiction
        else:
            representatives[key] = ops[0]  # single or identical dups → first is the representative
    return representatives, frozenset(contradiction_keys)


def _matched_pdf_source_ops(
    divergences: tuple[OpDivergence, ...], pdf_flat: tuple[HEFlatOp, ...]
) -> tuple[tuple[HEFlatOp, ...], frozenset[str]]:
    """Recover the genuine PDF-derived SOURCE op of each ``matched`` row (real PDF target/action).

    Returns ``(matched_source_ops, within_source_contradiction_keys)``.

    The two-independent-paths promotion (T3.2) must compare the PDF SOURCE op against the
    independently-lowered XML op — NOT the XML op against itself. ``diff_proposed_ops`` pairs an
    XML op to its PDF op by the homograph-folded key (:func:`_canon_ordinal_homograph_key`); we
    recover the PDF SIDE of each matched pair here so its OWN target + action is what the
    promotion sees (e.g. a PDF Roman-``II`` read of a section the XML wrote arabic ``11`` — a
    LOOSER op-match that the derived operation-projection check must NOT certify as exact).

    B1b: the PDF side is resolved through :func:`_pdf_source_groups`, so a matched key whose PDF
    group is a WITHIN_SOURCE_CONTRADICTION (materially-different ops for one target) yields NO
    source op — it is EXCLUDED from the promotable set and returned in the contradiction keys
    (typed, counted), never silently first-wins REPLACE over a discarded REPEAL. Never feeds the
    XML op back in as the "source".
    """
    representatives, contradiction_keys = _pdf_source_groups(pdf_flat)
    out: list[HEFlatOp] = []
    matched_contradictions: set[str] = set()
    for d in divergences:
        if d.kind != _BENIGN_MATCH:
            continue
        # d.target_ref is the XML op's ref for a matched row; its homograph key finds the PDF op.
        key = _canon_ordinal_homograph_key(d.target_ref)
        if key in contradiction_keys:
            matched_contradictions.add(key)  # never promote a self-contradictory source group
            continue
        pdf_op = representatives.get(key)
        if pdf_op is not None:
            out.append(pdf_op)
    return tuple(out), frozenset(matched_contradictions)


def _independent_dual_apply_census(
    xml_bytes: bytes,
    matched_source_ops: tuple[HEFlatOp, ...],
    pdf_bodies: dict[tuple[str, str], str],
) -> tuple[int, int, int]:
    """(independent_exact, path_unavailable, apply_disagreement) over the matched ops (T3.2).

    ``matched_source_ops`` are the genuine PDF-DERIVED source ops (real PDF target + action, via
    :func:`_matched_pdf_source_ops`), NOT the XML ops — the promotion compares the SOURCE reading
    (this PDF op + its PDF body) through the shared parser vs the trusted XML re-lowered through
    the INDEPENDENT AKN lowerer, agreeing under dual sentinel-application. Feeding the XML op on
    both legs would be XML-vs-XML (fake independence); the source op is always the PDF side.
    Read-only + additive: it derives nothing the default sweep emits and is wrapped so a rare
    lowering error never sinks the compare (it degrades to no promotion, never a false one).
    """
    try:
        from lawvm.finland.he_independent_lowering import (
            independent_promotion,
            lower_xml_reference_independently,
        )

        lowering = lower_xml_reference_independently(xml_bytes)
    # lawvm-failloud: unavailable-count return preserves a failed independent lowering.
    except Exception:  # a malformed reference never fabricates OR sinks a promotion
        return (0, len(matched_source_ops), 0)
    exact = unavailable = disagreement = 0
    for op in matched_source_ops:
        try:
            source_payload: str | None = None
            if op.action in ("replace", "insert"):
                # The PDF body keyed by the PDF op's OWN (statute, section) — the genuine source
                # reading, never the XML op's key.
                source_payload = pdf_bodies.get(
                    (_statute_id_of(op.target_ref), _section_label_of(op.target_ref))
                )
                if source_payload is None:
                    unavailable += 1
                    continue
            disposition = independent_promotion(
                xml_bytes,
                op.action,
                op.target_ref,
                source_payload,
                source_lowering_id=PARSER_ID,
                lowering_result=lowering,
            )
        # lawvm-failloud: unavailable-count return preserves a failed independent apply.
        except Exception:
            unavailable += 1
            continue
        key = census_key(disposition)
        if key == "reference_exact":
            exact += 1
        elif key == f"unresolved:{UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT.value}":
            disagreement += 1
        else:
            unavailable += 1
    return exact, unavailable, disagreement


def _independent_op_disposition_by_key(
    xml_bytes: bytes,
    matched_source_ops: tuple[HEFlatOp, ...],
    pdf_bodies: dict[tuple[str, str], str],
    contradiction_keys: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """Per-op independent ``census_key`` keyed by the op's homograph-folded match key (T2.1).

    The IDENTITY-preserving sibling of :func:`_independent_dual_apply_census`: it runs the SAME
    per-op :func:`independent_promotion` (same lowering, same conditions) but returns, per matched
    op, the :func:`census_key` of its independent disposition keyed by
    :func:`_canon_ordinal_homograph_key` (the key the op-diff paired the witnesses on), so the
    accepted-unit audit can label each accepted payload op ``independent`` iff its key maps to
    ``"reference_exact"``. Used ONLY on the opt-in audit path; the byte-identical default census
    still flows through the untouched :func:`_independent_dual_apply_census`.

    B1b: ``contradiction_keys`` (matched keys whose PDF group is a within-source contradiction)
    are recorded EXPLICITLY as ``unresolved:within_source_contradiction`` — they are excluded from
    ``matched_source_ops`` (so they never promote), and this makes the exclusion an auditable
    typed fact rather than a silent absence (so the accepted-unit audit labels them non-independent).
    """
    out: dict[str, str] = {
        key: f"unresolved:{UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value}"
        for key in contradiction_keys
    }
    try:
        from lawvm.finland.he_independent_lowering import (
            independent_promotion,
            lower_xml_reference_independently,
        )

        lowering = lower_xml_reference_independently(xml_bytes)
    # lawvm-failloud: unresolved disposition rows preserve a failed independent lowering.
    except Exception:  # a malformed reference never fabricates OR sinks a promotion
        for op in matched_source_ops:
            out[_canon_ordinal_homograph_key(op.target_ref)] = (
                f"unresolved:{UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value}"
            )
        return out
    for op in matched_source_ops:
        key = _canon_ordinal_homograph_key(op.target_ref)
        try:
            source_payload: str | None = None
            if op.action in ("replace", "insert"):
                source_payload = pdf_bodies.get(
                    (_statute_id_of(op.target_ref), _section_label_of(op.target_ref))
                )
                if source_payload is None:
                    out[key] = f"unresolved:{UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value}"
                    continue
            disposition = independent_promotion(
                xml_bytes,
                op.action,
                op.target_ref,
                source_payload,
                source_lowering_id=PARSER_ID,
                lowering_result=lowering,
            )
        # lawvm-failloud: unresolved disposition row preserves a failed independent apply.
        except Exception:
            out[key] = f"unresolved:{UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value}"
            continue
        out[key] = census_key(disposition)
    return out


def _assemble_accepted_units(
    he_id: str,
    pdf_locator: str,
    exact_units: tuple[_PayloadExact, ...],
    matched_source_ops: tuple[HEFlatOp, ...],
    disp_by_key: dict[str, str],
) -> tuple[tuple[AcceptedPayloadUnit, ...], int]:
    """Assemble the accepted-unit audit records from the GENUINE PDF SOURCE ops (T2.1).

    Returns ``(units, pdf_source_unresolved)`` — the accepted units and a COUNT of payload accepted
    units that FAILED CLOSED (see below).

    LEAK-FREEDOM (the T3.2 pattern): the blind auditor must confront the accepted SOURCE reading,
    never the reference. ``exact_units`` carry the XML reference ``target_ref`` (the op-diff pairs
    on it), but the op-diff matches a PDF ``II`` to an XML ``11`` under the homograph fold — so the
    candidate op / source locator MUST carry the PDF source op's OWN target + action (recovered via
    :func:`_matched_pdf_source_ops`), never the XML-normalized ``11``.

    FAIL CLOSED: if no genuine PDF source op is found for a payload accepted unit's key
    (:func:`_matched_pdf_source_ops` can silently omit a failed pairing), the unit is NOT emitted
    with the XML target — that would leak the reference-normalized target into the "blind" queue
    (the exact "toward the reference" masking channel this eliminates) AND mint a fake audit unit.
    It is EXCLUDED from the audit population and counted in the returned
    ``pdf_source_unresolved`` residual (surfaced in the manifest diagnostics). Today every matched
    op has a PDF source op, so the residual is 0 and no real unit is dropped; the guard makes a
    future/latent pairing failure a typed, counted exclusion rather than a silent reference leak.

    ``candidate_body`` is already the PDF source reading. ``independent`` is the op's independent
    census disposition (keyed by the homograph-folded match key). STRUCTURAL independent accepted
    units (body-less repeal / commencement / expiry ops the payload stage skips, so NOT among the
    578 payload ``reference_exact``, yet promoted to an independent ``ReferenceExact``) are appended
    from the PDF source ops so the independent stratum is the FULL 156, never a payload subset.
    """
    pdf_by_key: dict[str, HEFlatOp] = {}
    for op in matched_source_ops:
        pdf_by_key.setdefault(_canon_ordinal_homograph_key(op.target_ref), op)

    out: list[AcceptedPayloadUnit] = []
    payload_keys: set[str] = set()
    pdf_source_unresolved = 0
    for u in exact_units:
        key = _canon_ordinal_homograph_key(u.target_ref)
        payload_keys.add(key)
        pdf_op = pdf_by_key.get(key)
        if pdf_op is None:
            # FAIL CLOSED: no genuine PDF source reading → never emit the XML target; exclude the
            # unit and count it as a typed residual (a reference leak is worse than a dropped unit).
            pdf_source_unresolved += 1
            continue
        out.append(
            AcceptedPayloadUnit(
                he_id=he_id,
                target_ref=pdf_op.target_ref,
                action=pdf_op.action,
                candidate_body=u.candidate_body,
                independent=disp_by_key.get(key) == "reference_exact",
                source_locator=f"{pdf_locator}#{pdf_op.target_ref}",
            )
        )
    for op in matched_source_ops:
        key = _canon_ordinal_homograph_key(op.target_ref)
        if key in payload_keys or disp_by_key.get(key) != "reference_exact":
            continue
        out.append(
            AcceptedPayloadUnit(
                he_id=he_id,
                target_ref=op.target_ref,
                action=op.action,
                candidate_body="",
                independent=True,
                source_locator=f"{pdf_locator}#{op.target_ref}",
            )
        )
    return tuple(out), pdf_source_unresolved


def compare_he(
    xml_bytes: bytes,
    reading_text: str,
    *,
    he_year: int,
    he_number: int,
    he_id: str | None = None,
    classify_fn: "Callable[[str], object] | None" = None,
    vision_reader: "VisionReader | None" = None,
    vision_reader_2: "VisionReader | None" = None,
    vision_reader_2_lineage: str = QWEN_VISION,
    vision_reader_2_prior: str = _FI_LM_PRIOR,
    pdf_locator: str = "",
    witness_prompt: str = "",
    witness_model: str = "",
    independent: bool = False,
    collect_accepted: bool = False,
) -> HECompareResult:
    """Diff an HE's proposed-op IR from its two witnesses (XML bytes + PDF reading text).

    Pure over its two inputs (no farchive / geom) so CI exercises it hermetically.  The
    XML side is the trusted :func:`parse_he_branch`; the PDF side segments enacting-clause
    spans out of ``reading_text`` and lowers them through the IDENTICAL
    ``_parse_one_clause``.  Typed benign/deferred strata are returned as a status, never
    raised.

    ``classify_fn`` is OPTIONAL and defaults to the mechanical, char-bounded
    :func:`extract_enacting_clause_spans` (no behaviour change).  When supplied it selects
    the LLM-gated :func:`extract_enacting_clause_spans_llm` instead — the injected classifier
    (real use: cache-through ``classify_candidate_cached``) removes the char bound so a
    whole mega-amendment bill's johtolause is recovered rather than dropped.  The LLM only
    SEGMENTS; the spans still flow through the SAME ``_parse_one_clause`` and are EXACT-diffed
    against the trusted XML, so the exactness invariant is untouched.

    ``vision_reader`` is the OPTIONAL vision witness for the payload CORROBORATE edge
    (``None`` = the free offline lane, byte-identical). It renders a corrupt-font op body's
    page and reconciles glyph confusions; see :func:`diff_proposed_payloads`. It flows only
    into the payload stage — the deterministic op-structure diff is untouched.
    """
    hid = he_id or f"HE {he_number}/{he_year} vp"
    branch = parse_he_branch(xml_bytes, he_year=he_year, he_number=he_number, he_id=hid)
    branch_id = branch.branch_id
    xml_flat = flatten_branch_ops(branch.proposed_ops)

    if not xml_flat:
        status, detail = _classify_xml_empty(xml_bytes, branch)
        return HECompareResult(hid, branch_id, status, (), 0, 0, detail)

    # PDF witness. Try the NORMAL path first; only when it finds NO enacting clause at all
    # (would-be ``pdf_no_clause``) do we RETRY with the reading-fidelity recoveries turned on
    # (``aggressive``: slash-as-"1" cite repair, preceding-TOC-leader appendix uncut, annex/luku
    # target). Gating the recoveries to this fallback keeps every already-detected HE's result
    # byte-identical to the normal path (0 collateral), while rescuing an HE whose johtolause was
    # invisible only because of a text-layer defect. Both passes lower the SAME spans through the
    # SAME ``_parse_one_clause`` and EXACT-diff them against the trusted XML.
    result = _compare_pdf_witness(
        xml_bytes, reading_text, xml_flat, hid, branch_id, classify_fn, aggressive=False,
        vision_reader=vision_reader, vision_reader_2=vision_reader_2,
        vision_reader_2_lineage=vision_reader_2_lineage,
        vision_reader_2_prior=vision_reader_2_prior, pdf_locator=pdf_locator,
        witness_prompt=witness_prompt, witness_model=witness_model, independent=independent,
        collect_accepted=collect_accepted,
    )
    # Retry the reading-fidelity recoveries only for a RECOVERABLE no-clause cause (a
    # missing amendment verb / an unparsed enacting signature). A ``garble_suspect`` is
    # NOT retried here — the aggressive text recoveries cannot repair a corrupt-font layer;
    # it escalates to vision instead.
    if result.compare_status in _PDF_NO_CLAUSE_RETRYABLE:
        recovered = _compare_pdf_witness(
            xml_bytes, reading_text, xml_flat, hid, branch_id, classify_fn, aggressive=True,
            vision_reader=vision_reader, vision_reader_2=vision_reader_2,
            vision_reader_2_lineage=vision_reader_2_lineage,
            vision_reader_2_prior=vision_reader_2_prior, pdf_locator=pdf_locator,
            witness_prompt=witness_prompt, witness_model=witness_model, independent=independent,
            collect_accepted=collect_accepted,
        )
        if recovered.compare_status == "compared":
            return recovered
    return result


def _classify_pdf_no_clause(reading_text: str) -> "tuple[str, str]":
    """Discriminate the CAUSE of a PDF that yielded no extractable enacting clause.

    The old blanket ``pdf_no_clause`` bucket was affirmatively labelled "never a genuine
    PDF defect" — which silently absolved a corrupt-font read as clean. This splits it
    into honest, PROVEN sub-causes read straight off the reading text:

      ``garble_suspect``          the reading text is materially GARBLED (a corrupt-font /
                                  broken-CMap layer) — a first-class VISION re-read
                                  escalation candidate, NOT benign (checked FIRST: a
                                  garbled layer cannot yield a clause for any other reason).
      ``pdf_amend_verb_unparsed`` an enacting SIGNATURE is present (an amendment head verb
                                  AND the ``seuraavasti:`` terminator) yet no clause
                                  segmented — a SUSPECT reader/segmentation defect.
      ``pdf_no_amend_verb``       no enacting directive found in the read text at all —
                                  the lakiehdotus is beyond the read page window or the
                                  proposal is rationale-only; deferred, not a read defect.

    (A true ``pdf_page_window_exhausted`` — the read was PAGE-TRUNCATED, provable only at
    the farchive layer — is re-typed there; the reading-text-only discriminator cannot
    distinguish it from ``pdf_no_amend_verb`` and never falsely asserts it.)
    """
    if is_read_garbled(reading_text):
        return ("garble_suspect", garble_reason(reading_text))
    flat = re.sub(r"\s+", " ", reading_text or "").strip()
    # PDF-witness no-clause DIAGNOSTICS: do an enacting signature (terminator + amendment
    # head verb) exist at all? Reads ONLY the PDF reading text to TYPE the defect cause,
    # never the XML and never a production op.
    # lawvm-regex: witness_only PDF-witness no-clause defect diagnostic (terminator present?).
    has_terminator = bool(_TERMINATOR_RE.search(flat))
    # lawvm-regex: witness_only PDF-witness no-clause defect diagnostic (head verb present?).
    has_head_verb = bool(_HE_HEAD_VERB_RE.search(flat))
    if has_terminator and has_head_verb:
        return (
            "pdf_amend_verb_unparsed",
            "an enacting signature (amendment head verb + 'seuraavasti:' terminator) is "
            "present in the PDF reading text but no clause segmented — suspect reader/"
            "segmentation defect, adjudicate (not forced into an all-missing diff)",
        )
    return (
        "pdf_no_amend_verb",
        "no enacting directive (amendment head verb + 'seuraavasti:' terminator) found in "
        "the PDF reading text — lakiehdotus beyond the read page window or a rationale-only "
        "proposal; deferred, not forced into an all-missing diff",
    )


def _compare_pdf_witness(
    xml_bytes: bytes,
    reading_text: str,
    xml_flat: tuple[HEFlatOp, ...],
    hid: str,
    branch_id: str,
    classify_fn: "Callable[[str], object] | None",
    *,
    aggressive: bool,
    vision_reader: "VisionReader | None" = None,
    vision_reader_2: "VisionReader | None" = None,
    vision_reader_2_lineage: str = QWEN_VISION,
    vision_reader_2_prior: str = _FI_LM_PRIOR,
    pdf_locator: str = "",
    witness_prompt: str = "",
    witness_model: str = "",
    independent: bool = False,
    collect_accepted: bool = False,
) -> HECompareResult:
    """Segment the PDF witness, diff against ``xml_flat``, and run the payload stage.

    ``aggressive`` is threaded through the extraction / body-segmentation so the fallback pass
    (see :func:`compare_he`) reads with the reading-fidelity recoveries enabled; the normal pass
    (``aggressive=False``) is byte-identical to the pre-existing behaviour.

    ``vision_reader`` (``None`` = free offline lane) flows into the payload stage only, where a
    corrupt-font ``payload_mismatch`` is reconciled against an independent vision page read.
    """
    if classify_fn is None:
        spans = extract_enacting_clause_spans(reading_text, aggressive=aggressive)
    else:
        spans = extract_enacting_clause_spans_llm(
            reading_text, classify_fn=classify_fn, aggressive=aggressive
        )
    pdf_ops: list = []
    for span in spans:
        new_ops, _findings = _parse_one_clause(span, len(pdf_ops), hid, branch_id)
        pdf_ops.extend(new_ops)
    pdf_flat = flatten_branch_ops(tuple(pdf_ops))

    if not pdf_flat:
        status, detail = _classify_pdf_no_clause(reading_text)
        return HECompareResult(hid, branch_id, status, (), len(xml_flat), 0, detail)

    divergences = diff_proposed_ops(xml_flat, pdf_flat)
    # Retype XML-absent op_extra blocks by their GOVERNING HEAD in the PDF reading text — a
    # real bill title (genuine second bill) or a consequential-repeal formula (a real effect
    # the XML omits) → first-class witness disagreement; neither → phantom DEFECT stays
    # op_extra_in_pdf. Label-independent (never reads the XML op-set to decide a type).
    reclass_flat = _lakiehdotus_region(
        _flatten_reading_text(reading_text, aggressive=aggressive), aggressive=aggressive
    )
    divergences = _reclassify_out_of_scope_second_bills(divergences, xml_flat, reclass_flat)

    matched_refs = {d.target_ref for d in divergences if d.kind == _BENIGN_MATCH}
    matched_ops = tuple(op for op in xml_flat if op.target_ref in matched_refs)
    xml_bodies = _xml_proposed_bodies(xml_bytes)
    pdf_bodies = _pdf_proposed_bodies(reading_text, aggressive=aggressive)
    payload = diff_proposed_payloads(
        xml_bodies, pdf_bodies, matched_ops,
        vision_reader=vision_reader, vision_reader_2=vision_reader_2,
        vision_reader_2_lineage=vision_reader_2_lineage,
        vision_reader_2_prior=vision_reader_2_prior,
        he_id=hid, pdf_locator=pdf_locator,
        witness_prompt=witness_prompt, witness_model=witness_model,
    )

    # ADDITIVE two-independent-paths census (T3.2), gated so the default sweep is byte-identical
    # (independent=False → all three stay 0 and are never emitted). Computed here where the
    # matched ops + PDF bodies + XML bytes are all in scope.
    ind_exact = ind_unavailable = ind_disagreement = ind_contradiction = 0
    if independent:
        # DEFECT-2 FIX: promote against the genuine PDF-DERIVED source ops (real PDF target +
        # action + PDF body), NOT the XML ``matched_ops`` — the latter would be XML-vs-XML.
        # B1b: a matched key whose PDF group is a WITHIN_SOURCE_CONTRADICTION is EXCLUDED from the
        # promotable set (never first-wins one colliding op into a false exact) and counted.
        matched_source_ops, contradiction_keys = _matched_pdf_source_ops(divergences, pdf_flat)
        ind_exact, ind_unavailable, ind_disagreement = _independent_dual_apply_census(
            xml_bytes, matched_source_ops, pdf_bodies
        )
        ind_contradiction = len(contradiction_keys)

    # ACCEPTED-UNIT AUDIT (T2.1), opt-in only: project each accepted payload op into an
    # AcceptedPayloadUnit tagged with the STRONGER independent stratum (whether the SAME op's
    # key also promotes to an independent ReferenceExact). Opt-in so nothing on the default
    # sweep changes; the independent per-key disposition is recomputed here so the byte-
    # identical default census (via the untouched _independent_dual_apply_census) is never
    # disturbed.
    accepted: tuple[AcceptedPayloadUnit, ...] = ()
    accepted_pdf_source_unresolved = 0
    if collect_accepted:
        matched_source_ops, contradiction_keys = _matched_pdf_source_ops(divergences, pdf_flat)
        disp_by_key = _independent_op_disposition_by_key(
            xml_bytes, matched_source_ops, pdf_bodies, contradiction_keys
        )
        accepted, accepted_pdf_source_unresolved = _assemble_accepted_units(
            hid, pdf_locator, payload.exact_units, matched_source_ops, disp_by_key
        )

    return HECompareResult(
        hid,
        branch_id,
        "compared",
        divergences + payload.divergences,
        len(xml_flat),
        len(pdf_flat),
        payload_compared=payload.compared,
        payload_deferred=payload.deferred,
        payload_skipped=payload.skipped,
        corroborated=payload.corroborated,
        payload_receipts=payload.receipts,
        independent_exact=ind_exact,
        independent_path_unavailable=ind_unavailable,
        independent_apply_disagreement=ind_disagreement,
        independent_within_source_contradiction=ind_contradiction,
        accepted_units=accepted,
        accepted_pdf_source_unresolved=accepted_pdf_source_unresolved,
    )


# --------------------------------------------------------------------------- #
# Farchive-backed witness reads (geom lane, free for born-digital HEs).        #
# --------------------------------------------------------------------------- #


#: Below this many non-space chars the pdfium text layer is absent/sparse (a scanned HE
#: or an image-only PDF) → fall back to the geom bbox reconstruction.
_TEXT_LAYER_MIN_CHARS = 400



def he_pdf_reading_text(
    farchive: str, pdf_locator: str, *, max_pages: int = 5000
) -> str:
    """Reconstruct an HE main.pdf's reading text (born-digital, zero image tokens).

    Reads ALL pages up to ``max_pages`` because the lakiehdotus (bill text) sits near the
    END of the HE, after the perustelut — and in a GIANT multi-bill omnibus HE the later
    bills sit hundreds of pages in (HE 61/2018 is 1760 pages, its bills printed
    alphabetically).  The cap is deliberately high (5000, guarded by ``_MAX_HE_PDF_BYTES``
    for pathological outliers): a low page cap SILENTLY drops whole late bills from the
    op-set (the dominant op_missing cause on mega-omnibus HEs), and the native text-layer
    read is zero-token so there is no reason to truncate a born-digital document early.
    PRIMARY lane is the native pdfium TEXT LAYER (correct reading order for born-digital
    HEs); it falls back to the geom bbox reconstruction only when the text layer is
    absent/sparse (a scanned HE).
    """
    import hashlib
    from datetime import datetime

    from farchive import Farchive
    from lawvm.core.source_document.extraction import SourceManifestation
    from lawvm.tools.fi_producer_compare import GeomProducer, _load_pages

    fa = Farchive(farchive, readonly=True)
    try:
        data = fa.get(pdf_locator)
    finally:
        fa.close()
    if not data:
        raise HEIrCompareError(f"fi-he-ir-compare: HE main.pdf not found: {pdf_locator}")
    text_layer = _pdfium_text_layer(data, max_pages)
    # SEMANTIC-SPLIT SCREEN (before trusting the text layer): a scan+hidden-OCR SANDWICH
    # (visible content is a page raster; the "text layer" is render-invisible OCR text —
    # HE 91/1998) yields a DENSE but UNTRUSTWORTHY layer that would sail through the length
    # gate below and be returned as if it were the document's own glyphs. Type it instead:
    # the extracted layer is itself an OCR pass, so tag its language prior (an ``lm_prior``,
    # NOT ``no_prior``) and route it to the vision/escalation lane. We do NOT attempt the
    # full vision re-read here — the point is to STOP silently trusting the sandwich layer.
    split = detect_semantic_split(data)
    if split is not None:
        raise HESemanticSplitError(
            replace(split, text_layer_prior=_FI_LM_PRIOR), text_layer=text_layer
        )
    if len(re.sub(r"\s+", "", text_layer)) >= _TEXT_LAYER_MIN_CHARS:
        # A DENSE text layer is not automatically a CLEAN one: a corrupt-font / broken-
        # CMap layer emits >400 control-code / PUA glyphs and would pass the length gate,
        # then yield no clause and fall into a benign-looking no-clause bucket. Refuse to
        # return a PERVASIVELY garbled layer raw — type it a vision-escalation candidate.
        # (A PARTIALLY garbled read is NOT refused here: it flows on and, if it then
        # yields no clause, is typed ``garble_suspect`` by the no-clause discriminator.)
        if is_pervasively_garbled(text_layer):
            raise HEReadGarbledError(garble_reason(text_layer), garbled_text=text_layer)
        return text_layer
    # No usable text layer (scanned / image-only) → geom bbox reconstruction.
    man = SourceManifestation(
        artifact_digest=hashlib.sha256(data).hexdigest(),
        source_bytes=data,
        locator=pdf_locator,
        source_role="gazette",
        fetched_at=datetime.now(tz=UTC),
        media_type="application/pdf",
    )
    pages = _load_pages(man, max_pages)
    return "\n".join(GeomProducer().reconstruct_pages(man, pages))


#: FI-local map from an escalation-pending STATUS to its jurisdiction-neutral
#: :class:`~lawvm.ingest.corroboration.EscalationKind` (mirrors ``_ESCALATION_PENDING_
#: STATUSES``; a new escalation status must register its kind here, kept 1:1 with that
#: tuple). Both HE escalation statuses share the ``GARBLE_READ`` resolution edge: the
#: corroborate mechanism is identical — confront the deterministic (untrusted) text
#: candidate with an INDEPENDENT blind vision witness before it may be trusted or
#: superseded. ``source_semantic_split``'s candidate is a hidden-OCR text layer (plausible
#: prose, but an unverified OCR pass), not a control-code garble, but it needs exactly that
#: same blind vision re-read; the honest *status* string keeps the two strata distinct in
#: the corpus census. (A dedicated ``EscalationKind`` is a corroboration.py change deferred
#: to a later wave.)
_ESCALATION_STATUS_TO_KIND: dict[str, EscalationKind] = {
    "garble_suspect": EscalationKind.GARBLE_READ,
    "source_semantic_split": EscalationKind.GARBLE_READ,
}


def _maybe_corroborate(
    result: HECompareResult,
    *,
    vision_reader: "VisionReader | None",
    candidate_text: str,
    region: str | None,
    witness_prompt: str,
    witness_model: str,
) -> HECompareResult:
    """The CORROBORATE edge (FI-local wiring): confront an escalation-pending with a witness.

    Backend-gated and offline-SAFE. With no ``vision_reader`` (the free sweep) OR a
    non-escalation status, the result is returned UNCHANGED — so a witness-less row is
    byte-identical to today (the free lane's integrity is non-negotiable). When a witness
    IS injected and the status is escalation-pending, build the typed
    :class:`~lawvm.ingest.corroboration.EscalationPending` (the deterministic candidate +
    reason + region) and drive it through the jurisdiction-neutral
    :func:`~lawvm.ingest.corroboration.corroborate`. The receipt is attached; the STATUS is
    left as-is (this RECORDS — a downstream lane decides graduation from the receipt store).
    """
    if vision_reader is None or result.compare_status not in _ESCALATION_STATUS_TO_KIND:
        return result
    pending = EscalationPending(
        unit_id=result.he_id,
        kind=_ESCALATION_STATUS_TO_KIND[result.compare_status],
        reason=result.detail,
        region=region,
        candidate_text=candidate_text,
    )
    receipt = corroborate(
        pending,
        vision_reader=vision_reader,
        witness_prompt=witness_prompt,
        witness_model=witness_model,
        fold_profile=FI_FOLD_PROFILE,
    )
    return replace(result, escalation_pending=pending, corroboration_receipt=receipt)


def compare_he_from_farchive(
    farchive: str,
    he_year: int,
    he_number: int,
    *,
    he_id: str | None = None,
    lang: str = "fin",
    max_pages: int = 5000,
    classify_fn: "Callable[[str], object] | None" = None,
    vision_reader: "VisionReader | None" = None,
    vision_reader_2: "VisionReader | None" = None,
    vision_reader_2_lineage: str = QWEN_VISION,
    vision_reader_2_prior: str = _FI_LM_PRIOR,
    witness_prompt: str = "",
    witness_model: str = "",
    independent: bool = False,
    collect_accepted: bool = False,
) -> HECompareResult:
    """Read both HE witnesses from the farchive and run :func:`compare_he`.

    XML from ``.../fin@/main.xml``; PDF reading text from ``.../fin@/main.pdf`` via the
    free geom lane.  A missing/unreadable witness surfaces as an ``error`` status.

    ``classify_fn`` is passed straight through to :func:`compare_he` — ``None`` (default)
    keeps the mechanical enacting-clause segmentation; an injected classifier switches the
    PDF side onto the LLM-gated span extractor.

    ``vision_reader`` is the OPTIONAL vision witness for the CORROBORATE edge. ``None``
    (default) is the free offline sweep: every result is byte-identical to today, and an
    escalation-pending (``garble_suspect``) unit stays honestly un-resolved. When injected,
    an escalation-pending unit is corroborated and its result carries the receipt
    (``witness_prompt`` / ``witness_model`` fingerprint the witness). The read lane itself
    is unchanged — the witness only confronts a unit the free lane could not certify.
    """
    from farchive import Farchive

    base = f"{_AKN_PATH_PREFIX}{he_year}/{he_number}/{lang}@/"
    hid = he_id or f"HE {he_number}/{he_year} vp"
    branch_id = f"fi/he/{he_year}/{he_number}"
    fa = Farchive(farchive, readonly=True)
    try:
        xml_bytes = fa.get(base + "main.xml")
        pdf_bytes = fa.get(base + "main.pdf")
    finally:
        fa.close()
    if not xml_bytes:
        return HECompareResult(
            hid, branch_id, "error", (), 0, 0, f"HE main.xml not found: {base}main.xml"
        )
    # Guard the rare pathological giant PDF: skip the read (which would hang the whole
    # sweep) and TYPE it, so the corpus completes and the skip is visible, not silent.
    if pdf_bytes and len(pdf_bytes) > _MAX_HE_PDF_BYTES:
        return HECompareResult(
            hid,
            branch_id,
            "pdf_oversize",
            (),
            0,
            0,
            f"HE main.pdf is {len(pdf_bytes) // 1_000_000} MB (> "
            f"{_MAX_HE_PDF_BYTES // 1_000_000} MB) — geom read skipped to keep the sweep "
            "live; type-deferred, not diffed",
        )
    try:
        reading_text = he_pdf_reading_text(farchive, base + "main.pdf", max_pages=max_pages)
    except HEReaderUnavailableError:
        # A missing PDF backend is an environment failure, never a benign per-HE skip: let
        # it propagate so a backend-less sweep fails LOUDLY, instead of typing every HE
        # ``error`` (a non-compared status an aggregate would read as clean). Absence of a
        # witness must never read as absence of divergence.
        raise
    except HESemanticSplitError as exc:
        # The PDF is a scan+hidden-OCR SANDWICH: the dense text layer is an unverified OCR
        # pass, NOT the document's own glyphs. Type it a first-class VISION re-read
        # escalation candidate (``source_semantic_split``) — honestly un-certified, NEVER
        # silently trusted. The OCR text layer's language prior is an ``lm_prior`` (not
        # ``no_prior``) — recorded in the detail so a downstream witness set never treats
        # this OCR layer as prior-free. An injected vision witness confronts it (the OCR text
        # layer is the candidate) via the CORROBORATE edge.
        split_result = HECompareResult(
            hid,
            branch_id,
            "source_semantic_split",
            (),
            0,
            0,
            f"{exc.finding.evidence}; text-layer prior={exc.finding.text_layer_prior} "
            "(OCR pass — tagged with a language prior, NOT no_prior)",
        )
        return _maybe_corroborate(
            split_result,
            vision_reader=vision_reader,
            candidate_text=exc.text_layer,
            region=base + "main.pdf",
            witness_prompt=witness_prompt,
            witness_model=witness_model,
        )
    except HEReadGarbledError as exc:
        # The PDF text layer is pervasively garbled (corrupt font / broken CMap). Type it
        # a first-class VISION re-read escalation candidate — un-accounted, NEVER a benign
        # no-clause bucket and NEVER a silent raw return. The state is honestly
        # ``garble_suspect`` / escalation-pending; if a vision witness is injected the
        # CORROBORATE edge confronts the garbled read (the candidate) with it.
        garble_result = HECompareResult(hid, branch_id, "garble_suspect", (), 0, 0, str(exc))
        return _maybe_corroborate(
            garble_result,
            vision_reader=vision_reader,
            candidate_text=exc.garbled_text,
            region=base + "main.pdf",
            witness_prompt=witness_prompt,
            witness_model=witness_model,
        )
    # lawvm-failloud: HECompareResult.error status preserves the PDF read failure.
    except Exception as exc:  # a bad/unreadable PDF is a typed status, never a crash
        return HECompareResult(
            hid,
            branch_id,
            "error",
            (),
            0,
            0,
            f"HE main.pdf read failed: {type(exc).__name__}: {exc}",
        )
    result = compare_he(
        xml_bytes,
        reading_text,
        he_year=he_year,
        he_number=he_number,
        he_id=he_id,
        classify_fn=classify_fn,
        vision_reader=vision_reader,
        vision_reader_2=vision_reader_2,
        vision_reader_2_lineage=vision_reader_2_lineage,
        vision_reader_2_prior=vision_reader_2_prior,
        pdf_locator=base + "main.pdf",
        witness_prompt=witness_prompt,
        witness_model=witness_model,
        independent=independent,
        collect_accepted=collect_accepted,
    )
    # PAGE-WINDOW is provable ONLY here (needs the page count vs ``max_pages``): if the
    # read found no enacting directive AND the PDF had more pages than we read, the
    # lakiehdotus genuinely sat beyond the window — re-type the reading-text-only
    # ``pdf_no_amend_verb`` to the sharper ``pdf_page_window_exhausted``. Both are
    # UN-ACCOUNTED; this only makes the deferral cause honest. (Default reads the whole
    # doc, so this fires only for an explicitly page-capped sweep.)
    if result.compare_status == "pdf_no_amend_verb" and pdf_bytes:
        if _pdf_page_count(pdf_bytes) > max_pages:
            return replace(
                result,
                compare_status="pdf_page_window_exhausted",
                detail=(
                    f"PDF has >{max_pages} pages (the read page window); no enacting "
                    "directive within the window — lakiehdotus beyond the window, deferred"
                ),
            )
    # A PARTIALLY-garbled read that yielded no clause is typed ``garble_suspect`` by the
    # no-clause discriminator (via :func:`compare_he`); confront it with the injected
    # witness too, using the (partially-garbled) reading text as the candidate.
    return _maybe_corroborate(
        result,
        vision_reader=vision_reader,
        candidate_text=reading_text,
        region=base + "main.pdf",
        witness_prompt=witness_prompt,
        witness_model=witness_model,
    )


def _pdf_page_count(data: bytes) -> int:
    """The PDF's page count (0 if the backend is unavailable). Holds the systemic lock."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return 0
    from lawvm.ingest.visual import PDFIUM_LOCK

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(data)
        try:
            return len(pdf)
        finally:
            pdf.close()


# --------------------------------------------------------------------------- #
# Vision page witness (payload corroborate edge) — render + blind transcribe.  #
# --------------------------------------------------------------------------- #
#
# The independent second reader for the corrupt-font payload dispute. It reads the
# rendered PAGE PIXELS (via pdfium raster) with a BLIND faithful-transcriber prompt —
# the geom candidate is NEVER shown to the model (no echo-anchoring, per the vision
# adjudicator design). Its output is content-addressed in the recovered-text store so a
# warm run replays deterministically and a cold REPLAY run makes no backend call.

#: The blind faithful-transcriber system prompt (never shows the geom candidate).
_VISION_TRANSCRIBE_SYSTEM = (
    "You are a faithful transcriber. Transcribe the visible text of this document page "
    "EXACTLY as printed, preserving spelling, Finnish diacritics, and section markers. "
    "Output only the transcription, no commentary."
)
#: Raster scale for the page render (folded into the store fingerprint).
_VISION_RENDER_SCALE = 2.5
#: A SECOND raster scale for the same Qwen transcriber. NOTE: a second render scale is the
#: SAME producer lineage (:data:`~lawvm.ingest.text_layer_repair.QWEN_VISION`) — the vision
#: calibration proved a semantic-prior misread (``Å``→``Ä``, expected-word hallucination) is
#: INPUT-INVARIANT, so two scales agree on the SAME wrong byte. It therefore does NOT satisfy
#: the reconcile's independence bar on its own; a build at this scale is a warm/diagnostic
#: second read, but genuine graduation needs a witness independent on BOTH axes — a DISTINCT
#: lineage AND a different/absent language prior (a Swedish-primary OCR / parallel-text leg, or
#: a deterministic no-prior extraction), passed via ``vision_reader_2_lineage`` +
#: ``vision_reader_2_prior``. A same-Finnish-prior reader of a different lineage still shares
#: the ``Å``→``Ä`` semantic error and does NOT corroborate.
_VISION_RENDER_SCALE_2 = 3.3


def vision_witness_fingerprint(model: str, scale: float = _VISION_RENDER_SCALE) -> str:
    """The content-address fingerprint of the vision page read (prompt + model + scale).

    Folds the blind transcriber prompt, the served model id, and the render scale via the
    canonical :func:`~lawvm.ingest.llm_backends.prompt_fingerprint.prompt_fingerprint`, so a
    prompt/model/scale swap re-keys every stored transcription (the determinism firewall).
    """
    return prompt_fingerprint(_VISION_TRANSCRIBE_SYSTEM, model, f"scale={scale}")


def _page_texts(pdf_bytes: bytes) -> "list[str]":
    """Per-page pdfium text layer (whitespace-normalized) — the page-location substrate."""
    import pypdfium2 as pdfium

    from lawvm.ingest.visual import PDFIUM_LOCK

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(pdf_bytes)
        try:
            out = []
            for i in range(len(pdf)):
                tp = pdf[i].get_textpage()
                # lawvm-regex: witness_only PDF-witness whitespace flatten for page-location; never reads XML.
                out.append(re.sub(r"\s+", " ", tp.get_text_range()))
                tp.close()
            return out
        finally:
            pdf.close()


def _locate_body_page(page_texts: "list[str]", geom_body: str) -> int:
    """Index of the page whose text layer best covers ``geom_body`` (−1 if none).

    Uses the geom body's DISTINCTIVE long tokens (≥10 chars, so a corrupt token or a
    stray short word does not dominate) and picks the page containing the most of them.
    Purely PDF-side (both the body and the page text come from the same geom read).
    """
    # lawvm-regex: witness_only PDF-witness anchor tokens for page location; never reads XML.
    anchors = {t for t in re.findall(r"[^\W\d]{10,}", geom_body)}
    if not anchors:
        return -1
    best_page, best_hits = -1, 0
    for i, txt in enumerate(page_texts):
        hits = sum(1 for a in anchors if a in txt)
        if hits > best_hits:
            best_page, best_hits = i, hits
    return best_page


def _render_page_png(pdf_bytes: bytes, page_index: int, scale: float) -> bytes:
    """Rasterize one PDF page to PNG bytes (holds the systemic pdfium lock)."""
    import io

    import pypdfium2 as pdfium

    from lawvm.ingest.visual import PDFIUM_LOCK

    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(pdf_bytes)
        try:
            pil = pdf[page_index].render(scale=scale).to_pil()
        finally:
            pdf.close()
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return buf.getvalue()


def _blind_transcribe(png: bytes, *, base_url: str, model: str, timeout: float = 300.0) -> str:
    """Blind-transcribe a rendered page via the OpenAI-compatible multimodal backend."""
    import base64
    import json as _json
    import urllib.request

    b64 = base64.b64encode(png).decode("ascii")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _VISION_TRANSCRIBE_SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    {"type": "text", "text": "Transcribe this page verbatim."},
                ],
            },
        ],
        "temperature": 0.0,
        "max_tokens": 4096,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        data=_json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        out = _json.loads(resp.read())
    return out["choices"][0]["message"]["content"]


def make_he_page_vision_reader(
    farchive: str,
    *,
    store: object,
    model: str,
    live: bool = False,
    base_url: str = "http://localhost:8080",
    scale: float = _VISION_RENDER_SCALE,
) -> "VisionReader":
    """Build the payload-corroborate :class:`VisionReader` (render + store-gated transcribe).

    Given a payload :class:`~lawvm.ingest.corroboration.EscalationPending` (``region`` = the
    HE ``main.pdf`` locator, ``candidate_text`` = the geom op body), the reader locates the
    body's page (PDF-side), then returns that page's BLIND vision transcription — served
    through the content-addressed :class:`~lawvm.ingest.recovered_text_store.RecoveredTextStore`:

      * a WARM store HIT (keyed by ``(artifact digest, page, fingerprint)``) replays the
        cached transcription DETERMINISTICALLY (identical across runs);
      * a COLD lookup in REPLAY mode (``live=False``) returns "" — NO backend call, so a
        replay sweep is deterministic and byte-identical wherever the store is not warm;
      * a COLD lookup in LIVE mode (``live=True``) renders the page, transcribes it via the
        backend, PERSISTS it content-addressed, and returns it (the warming path).

    The reader caches the loaded PDF + page text layers per locator so repeated ops on the
    same HE do not re-parse. Fully PDF-side: the page location + transcription never read XML.
    """
    import hashlib

    from lawvm.ingest.recovered_text_store import RecoveredTextStore

    if not isinstance(store, RecoveredTextStore):  # narrow, explicit (never a duck-typed sink)
        raise TypeError("make_he_page_vision_reader requires a RecoveredTextStore")
    fingerprint = vision_witness_fingerprint(model, scale)
    cache: dict[str, tuple[bytes, str, list[str]]] = {}

    def _load(locator: str) -> tuple[bytes, str, list[str]]:
        hit = cache.get(locator)
        if hit is not None:
            return hit
        from farchive import Farchive

        fa = Farchive(farchive, readonly=True)
        try:
            data = fa.get(locator)
        finally:
            fa.close()
        if not data:
            raise HEIrCompareError(f"vision witness: PDF not found: {locator}")
        digest = hashlib.sha256(data).hexdigest()
        entry = (data, digest, _page_texts(data))
        cache[locator] = entry
        return entry

    def reader(pending: EscalationPending) -> str:
        if pending.region is None or not pending.candidate_text:
            return ""
        try:
            pdf_bytes, digest, page_texts = _load(pending.region)
        # lawvm-failloud: missing vision source yields no corroboration; replay remains conservative.
        except Exception:
            return ""  # a missing/unreadable PDF is not a corroboration (never fabricate one)
        # BLIND contract: candidate_text is used ONLY to LOCATE the body's page (deterministic,
        # PDF-side) — it is NEVER passed to the model. The transcribe below sees only the
        # rendered PIXELS + a fixed prompt (no echo-anchoring). See the VisionReader contract.
        page = _locate_body_page(page_texts, pending.candidate_text)
        if page < 0:
            return ""
        cached = store.get(digest, page, fingerprint)
        if cached is not None:
            return cached
        if not live:
            return ""  # REPLAY: cold store → no backend call (deterministic, byte-identical)
        text = _blind_transcribe(
            _render_page_png(pdf_bytes, page, scale), base_url=base_url, model=model
        )
        store.put(digest, page, fingerprint, text)
        return text

    return reader


def result_to_json(result: HECompareResult) -> dict:
    return {
        "he_id": result.he_id,
        "branch_id": result.branch_id,
        "compare_status": result.compare_status,
        "detail": result.detail,
        "xml_op_count": result.xml_op_count,
        "pdf_op_count": result.pdf_op_count,
        "counts": result.counts,
        "typed_divergence_count": result.typed_divergence_count,
        "exact_equivalent": result.exact_equivalent,
        "payload_compared": result.payload_compared,
        "payload_deferred": result.payload_deferred,
        "payload_skipped": result.payload_skipped,
        "corroborated": result.corroborated,
        "divergences": [
            {
                "kind": d.kind,
                "target_ref": d.target_ref,
                "xml_op": d.xml_op,
                "pdf_op": d.pdf_op,
                "detail": d.detail,
            }
            for d in result.divergences
        ],
    }


_KIND_GLYPH = {
    "matched": "=",
    "op_missing_in_pdf": "-",
    "op_extra_in_pdf": "+",
    "kind_mismatch": "~",
    "payload_mismatch": "≠",
    _PDF_OUT_OF_SCOPE_STATUTE: "≈",
    _PDF_CONSEQUENTIAL_REPEAL: "≈",
    _PDF_PAYLOAD_CORROBORATED: "✓",
    _PDF_PAYLOAD_WITNESS_DISAGREEMENT: "≠",
}


def _print_result(result: HECompareResult) -> None:
    print(f"fi-he-ir-compare  {result.he_id}  ({result.branch_id})")
    print("=" * 78)
    if result.compare_status != "compared":
        # Benign is an EXPLICIT allowlist, NOT ``status != 'error'``: a garbled read
        # (``garble_suspect``) or a typed no-clause defect is UN-ACCOUNTED / escalation-
        # pending, never silently absolved as benign.
        if result.compare_status in _BENIGN_NONCOMPARED_STATUSES:
            label = "benign/deferred"
        elif result.compare_status in _ESCALATION_PENDING_STATUSES:
            label = "escalation-pending (vision re-read)"
        else:
            label = "pathology/un-accounted"
        print(f"STATUS: {result.compare_status}  ({label})")
        print(f"  {result.detail}")
        if result.xml_op_count:
            print(f"  (XML→ops produced {result.xml_op_count} proposed ops)")
        return
    c = result.counts
    print(
        f"XML ops={result.xml_op_count}  PDF ops={result.pdf_op_count}   "
        f"matched={c['matched']}  op_missing_in_pdf={c['op_missing_in_pdf']}  "
        f"op_extra_in_pdf={c['op_extra_in_pdf']}  kind_mismatch={c['kind_mismatch']}  "
        f"payload_mismatch={c['payload_mismatch']}  "
        f"payload_corroborated={c.get(_PDF_PAYLOAD_CORROBORATED, 0)}  "
        f"payload_witness_disagreement={c.get(_PDF_PAYLOAD_WITNESS_DISAGREEMENT, 0)}  "
        f"pdf_out_of_scope_statute={c.get(_PDF_OUT_OF_SCOPE_STATUTE, 0)}  "
        f"pdf_consequential_repeal={c.get(_PDF_CONSEQUENTIAL_REPEAL, 0)}"
    )
    print(
        f"  payload stage: compared={result.payload_compared}  "
        f"deferred={result.payload_deferred}  no_body_skipped={result.payload_skipped}  "
        f"corroborated(vision)={result.corroborated}"
    )
    print("-" * 78)
    for d in result.divergences:
        g = _KIND_GLYPH.get(d.kind, "?")
        if d.kind == "matched":
            print(f"  {g} {d.target_ref:<28} {d.xml_op}")
        elif d.kind == "op_missing_in_pdf":
            print(f"  {g} {d.target_ref:<28} XML:{d.xml_op}  (dropped by PDF)")
        elif d.kind == "op_extra_in_pdf":
            print(f"  {g} {d.target_ref:<28} PDF:{d.pdf_op}  (not in XML)")
        elif d.kind == _PDF_OUT_OF_SCOPE_STATUTE:
            print(f"  {g} {d.target_ref:<28} PDF:{d.pdf_op}  (out-of-scope 2nd bill; witness disagreement)")
        elif d.kind == _PDF_CONSEQUENTIAL_REPEAL:
            print(f"  {g} {d.target_ref:<28} PDF:{d.pdf_op}  (consequential repeal in commencement clause; witness disagreement)")
        elif d.kind == "payload_mismatch":
            print(f"  {g} {d.target_ref:<28} {d.detail}")
        elif d.kind == _PDF_PAYLOAD_CORROBORATED:
            print(f"  {g} {d.target_ref:<28} {d.detail}")
        elif d.kind == _PDF_PAYLOAD_WITNESS_DISAGREEMENT:
            print(f"  {g} {d.target_ref:<28} {d.detail}")
        else:
            print(f"  {g} {d.target_ref:<28} xml={d.xml_op}  pdf={d.pdf_op}")
    print("-" * 78)
    verdict = (
        "PASS (exact proposed-op equivalence)"
        if result.exact_equivalent
        else f"FAIL ({result.typed_divergence_count} typed divergence(s) to escalate)"
    )
    print(
        f"EXACT proposed-op equivalence: {verdict}   "
        f"[{c['matched']}/{len(result.divergences)} ops matched]"
    )


def main(args: argparse.Namespace) -> None:
    """CLI handler for ``lawvm fi-he-ir-compare``."""
    if getattr(args, "full_payloads", False):
        set_emit_full_payloads(True)
    farchive = args.farchive or _DEFAULT_FARCHIVE
    m = re.match(r"^(\d{4})/(\d{1,5})$", str(args.he or ""))
    if not m:
        raise SystemExit("fi-he-ir-compare: pass an HE as YEAR/NUM (e.g. 2024/1)")
    he_year, he_number = int(m.group(1)), int(m.group(2))
    result = compare_he_from_farchive(
        farchive, he_year, he_number, lang=args.lang, max_pages=args.max_pages
    )
    if args.json:
        print(json.dumps(result_to_json(result), ensure_ascii=False, indent=2))
    else:
        _print_result(result)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(result_to_json(result), fh, ensure_ascii=False, indent=2)
