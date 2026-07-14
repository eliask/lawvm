'The FI HE assessment adapter — enumerate the complete PDF↔XML op universe, emit the bundle.\n\nThis is the Integration-M1 PRODUCER (task #20). It re-implements no equivalence and no promotion:\n\n  * SOURCE (candidate) enumeration — the PDF reading lowered through the SHARED clause parser\n    (:func:`lawvm.finland.he_branch_parser._parse_one_clause` off ``extract_enacting_clause_spans``),\n    the same pdfium-text + ``_parse_one_clause`` path the production comparator uses.\n  * REFERENCE enumeration — the trusted XML lowered through :func:`parse_he_branch` (the COMPLETE\n    answer-key op set, so the universe is total). Certification independence is NOT taken from\n    this shared-parser reference: it comes from a SECOND, genuinely independent AKN lowering\n    (:func:`lawvm.finland.he_independent_lowering.lower_xml_reference_independently`).\n  * MATCHED-cell resolution — :func:`lawvm.finland.he_independent_lowering.independent_promotion`,\n    which mints ``ReferenceExact`` ONLY under typed lineage-disjointness (PDF source vs\n    independent AKN reference) + op-tuple equality + an EMPTY masking-fold set (only a\n    byte-identical payload certifies). Shared-parser-only agreement is NEVER certified — it is a\n    typed ``Unresolved(INDEPENDENT_PATH_UNAVAILABLE)``.\n\nThis shared enumeration lineage does NOT taint certification: a ``ReferenceExact``\nis gated on the SECOND, provably-disjoint AKN reference lineage, and shared-parser-only\nagreement yields ``INDEPENDENT_PATH_UNAVAILABLE``. Enumeration-for-completeness and\ncertification-under-independence are deliberately separate lanes (Sol §4.1).\n\nThe generic accounting + wire emission live in the jurisdiction-neutral\n:mod:`lawvm.core.assessment_bundle`; this module supplies only the FI HE lowering + the\nmatched-cell resolver.\n'
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional

from lawvm.core.assessment_bundle import (
    ENGINE_LINEAGE_KIND,
    REFERENCE_ENGINE_LINEAGE_CLASSES,
    SOURCE_ENGINE_LINEAGE_CLASSES,
    MatchedOutcome,
    Occurrence,
    UniverseAccount,
    assess_universe,
    build_assessment_bundle,
    canonical_json,
    structural_check,
)
from lawvm.core.source_document.disposition import ReferenceExact
from lawvm.finland.he_branch_parser import _parse_one_clause, parse_he_branch
from lawvm.finland.he_independent_lowering import (
    LOWERING_ID,
    NON_MASKING_FOLD_SET_FINGERPRINT,
    LoweringResult,
    independent_promotion,
    lower_xml_reference_independently,
)
from lawvm.tools.fi_he_ir_compare import (
    PARSER_ID,
    _canon_ordinal_homograph_key,
    _pdf_proposed_bodies,
    _section_label_of,
    _statute_id_of,
    _xml_proposed_bodies,
    extract_enacting_clause_spans,
    flatten_branch_ops,
)

__all__ = [
    "HEAssessmentInputs",
    "HEOpDispositionReport",
    "PRODUCER_ID",
    "CONSUMER_PROFILE_ID",
    "POLICY_ID",
    "assess_he_operations",
    "lower_source_occurrences",
    "lower_reference_occurrences",
]

#: The opaque producer identity stamped on every bundle (NOT a jurisdiction id — a producer id).
PRODUCER_ID = "lawvm.finland.he_disposition_adapter/v1"

CONSUMER_PROFILE_ID = "lawvm.consumer.he_op_reference_exact/v1"
#: The accepted-basis policy id the sealed view must satisfy (consumer-owned; producer declares none).
POLICY_ID = "lawvm.policy.he_reference_exact_view/v1"


@dataclass(frozen=True, slots=True)
class HEAssessmentInputs:
    """The two independent witnesses of one HE plus its identity + source-package refs.

    ``xml_bytes`` the trusted reference; ``reading_text`` the PDF source reading (the pdfium
    text layer, already extracted). ``source_package_refs`` are the opaque content ids of the
    source package(s) the comparison is over (e.g. the PDF + XML blob digests).
    """

    xml_bytes: bytes
    reading_text: str
    he_year: int
    he_number: int
    he_id: Optional[str] = None
    source_package_refs: tuple[str, ...] = ()
    pdf_locator: str = ""


@dataclass(frozen=True, slots=True)
class HEOpDispositionReport:
    """The primary result: the total universe account + the emitted canonical-JSON bundle.

    ``lawvm_census`` is the HEADLINE — the lawvm-native per-op disposition census keyed by
    :func:`lawvm.core.source_document.disposition.census_key` (precise reasons). ``bundle`` is
    the 18-field ``lawvm.assessment_bundle/v1`` record (its own ``disposition_census`` is
    the downstream assessment consumer-vocabulary re-derivation). ``percent_reference_exact`` is a SECONDARY
    diagnostic only (never the headline).
    """

    he_id: str
    account: UniverseAccount
    bundle: Mapping[str, object]

    @property
    def lawvm_census(self) -> dict[str, int]:
        return self.account.lawvm_census

    @property
    def unit_count(self) -> int:
        return len(self.account.units)

    @property
    def reference_exact_count(self) -> int:
        return sum(1 for u in self.account.units if isinstance(u.disposition, ReferenceExact))

    @property
    def percent_reference_exact(self) -> float:
        """SECONDARY diagnostic (NOT the headline). 0.0 over an empty universe."""
        n = self.unit_count
        return (100.0 * self.reference_exact_count / n) if n else 0.0

    def canonical_json(self) -> str:
        return canonical_json(self.bundle)


def _stable_local_id(side: str, action: str, target_ref: str, payload: Optional[str]) -> str:
    """A STABLE, NON-POSITIONAL side-local id derived from the occurrence's own identity.

    Keyed on ``(side, action, target_ref, payload)`` — NOT on the enumeration index — so a
    reordering of the reading does NOT renumber units (soundness hole #4). Two byte-identical twin
    occurrences hash equal (a genuine duplicate the generic account then poisons as an ambiguous
    locus); a payload difference distinguishes them.
    """
    digest = hashlib.sha256(
        "\x00".join((side, action, target_ref, "\x01" if payload is None else payload)).encode(
            "utf-8"
        )
    ).hexdigest()[:16]
    return f"{side}:{digest}"


def lower_source_occurrences(
    reading_text: str, he_id: str, branch_id: str
) -> tuple[Occurrence, ...]:
    """Lower the PDF source reading into ordered op-occurrences (the candidate side).

    Uses the SAME pdfium-text + ``_parse_one_clause`` path as the production comparator: segment
    enacting-clause spans, lower each clause, flatten to ``(action, target_ref)``, and attach the
    PDF-derived body. Each occurrence gets a stable side-local id. A reading that yields no clause
    returns an empty source enumeration (every reference op then becomes ``reference_only``).
    """
    spans = extract_enacting_clause_spans(reading_text)
    pdf_ops: list[object] = []
    for span in spans:
        new_ops, _findings = _parse_one_clause(span, len(pdf_ops), he_id, branch_id)
        pdf_ops.extend(new_ops)
    pdf_flat = flatten_branch_ops(tuple(pdf_ops))
    pdf_bodies = _pdf_proposed_bodies(reading_text)
    out: list[Occurrence] = []
    for op in pdf_flat:
        body = pdf_bodies.get((_statute_id_of(op.target_ref), _section_label_of(op.target_ref)))
        out.append(
            Occurrence(
                side="source",
                local_id=_stable_local_id("source", op.action, op.target_ref, body),
                match_key=_canon_ordinal_homograph_key(op.target_ref),
                action=op.action,
                payload=body,
                raw_ref=op.target_ref,
            )
        )
    return tuple(out)


def lower_reference_occurrences(
    xml_bytes: bytes, *, he_year: int, he_number: int, he_id: str
) -> tuple[tuple[Occurrence, ...], str]:
    """Lower the trusted XML into the COMPLETE ordered reference op-occurrences (+ the branch id).

    The reference enumeration is the FULL answer-key op set (:func:`parse_he_branch`) so the
    declared universe is total. (Certification independence comes from a separate AKN lowering,
    not from this shared-parser enumeration — see the module docstring.)
    """
    branch = parse_he_branch(xml_bytes, he_year=he_year, he_number=he_number, he_id=he_id)
    xml_flat = flatten_branch_ops(branch.proposed_ops)
    xml_bodies = _xml_proposed_bodies(xml_bytes)
    out: list[Occurrence] = []
    for op in xml_flat:
        body = xml_bodies.get((_statute_id_of(op.target_ref), _section_label_of(op.target_ref)))
        out.append(
            Occurrence(
                side="reference",
                local_id=_stable_local_id("reference", op.action, op.target_ref, body),
                match_key=_canon_ordinal_homograph_key(op.target_ref),
                action=op.action,
                payload=body,
                raw_ref=op.target_ref,
            )
        )
    return tuple(out), branch.branch_id


def _make_resolver(xml_bytes: bytes, akn_lowering: LoweringResult):
    """Build the matched-cell resolver: the two-independent-paths promotion over one matched pair.

    The resolver compares the genuine PDF SOURCE op (real PDF target + action + PDF body) through
    the shared parser vs the trusted XML re-lowered through the INDEPENDENT AKN lowerer, and
    returns the typed disposition ``independent_promotion`` mints — ``ReferenceExact`` ONLY on a
    byte-identical, lineage-disjoint, action-equal match (an EMPTY fired receipt), else the typed
    ``Unresolved`` (path-unavailable / masking-risk / apply-disagreement). Never re-implements the
    equivalence or the promotion.
    """

    def resolve(source_occ: Occurrence, reference_occ: Occurrence) -> MatchedOutcome:
        disposition = independent_promotion(
            xml_bytes,
            source_occ.action,
            source_occ.raw_ref,
            source_occ.payload,
            source_lowering_id=PARSER_ID,
            lowering_result=akn_lowering,
        )
        # A ReferenceExact is minted ONLY under byte identity, so its comparator fired NO fold:
        # the receipt is EMPTY (the sole reliance-grade case). For a non-exact matched cell the
        # receipt is unused (no evidence is emitted), so an empty receipt is the honest default.
        # The certified reference content is byte-identical to the candidate (proven by the
        # promotion), so the reference claim carries the candidate reading.
        return MatchedOutcome(
            disposition=disposition,
            fired_difference_classes=(),
            candidate_payload=source_occ.payload,
            reference_payload=source_occ.payload,
        )

    return resolve


def assess_he_operations(inputs: HEAssessmentInputs) -> HEOpDispositionReport:
    """Assess one HE's proposed ops end-to-end: enumerate the universe, resolve, emit the bundle.

    The primary Integration-M1 entrypoint. Independently lowers the PDF source and the XML
    reference to op-occurrences, enumerates the COMPLETE comparison universe up front, assigns
    every ``(unit, dimension)`` EXACTLY ONE terminal disposition (a matched cell via the
    two-independent-paths promotion; source-only / reference-only / kind-mismatch / duplicate via
    the generic account), and emits a structurally-conformant ``lawvm.assessment_bundle/v1``
    whose headline is the disposition census. A failure lowering EITHER witness degrades that side
    to an EMPTY enumeration (the other side's ops then surface as source-only / reference-only) —
    it never raises past the account, so the universe stays total.
    """
    he_id = inputs.he_id or f"HE {inputs.he_number}/{inputs.he_year} vp"

    # A lowering FAILURE (an exception) is distinct from a lane that legitimately produced no ops:
    # the former marks the side's enumeration INCOMPLETE, so the generic account emits a BLOCKING
    # typed sentinel (never an empty-success "total" — soundness hole #5).
    reference_enumeration_complete = True
    try:
        reference_occ, branch_id = lower_reference_occurrences(
            inputs.xml_bytes, he_year=inputs.he_year, he_number=inputs.he_number, he_id=he_id
        )
    except Exception:  # lawvm-failloud: an unreadable XML reference is a BLOCKING incomplete reference enumeration (typed enumeration:reference sentinel), never an empty-success total
        reference_occ, branch_id = (), ""
        reference_enumeration_complete = False

    source_enumeration_complete = True
    try:
        source_occ = lower_source_occurrences(inputs.reading_text, he_id, branch_id)
    except Exception:  # lawvm-failloud: an unreadable PDF source is a BLOCKING incomplete source enumeration (typed enumeration:source sentinel), never an empty-success total
        source_occ = ()
        source_enumeration_complete = False

    try:
        akn_lowering = lower_xml_reference_independently(inputs.xml_bytes)
    except Exception:  # lawvm-failloud: a malformed AKN reference degrades to NO independent certification (matched cells become Unresolved(INDEPENDENT_PATH_UNAVAILABLE)), never a fabricated ReferenceExact
        akn_lowering = LoweringResult((), ())

    # A STRUCTURALLY-UNPARSEABLE reference XML is a BLOCKING incomplete reference enumeration, even
    # though the shared ``parse_he_branch`` (a recover-mode parser) swallows the syntax error and
    # returns an empty op set that would otherwise masquerade as an empty-success total. The
    # independent AKN lowerer types this as an ``xml_parse_error`` residual; consume that as the
    # honest failure signal so a broken reference never yields a clean-looking universe (hole #5).
    if any(r.code == "xml_parse_error" for r in akn_lowering.residuals):
        reference_enumeration_complete = False

    account = assess_universe(
        source_occ,
        reference_occ,
        resolve_matched=_make_resolver(inputs.xml_bytes, akn_lowering),
        source_lowering_id=PARSER_ID,
        reference_lowering_id=f"shared:{PARSER_ID}",
        source_enumeration_complete=source_enumeration_complete,
        reference_enumeration_complete=reference_enumeration_complete,
    )

    bundle = build_assessment_bundle(
        account,
        producer_id=PRODUCER_ID,
        consumer_profile_id=CONSUMER_PROFILE_ID,
        policy_id=POLICY_ID,
        source_package_refs=inputs.source_package_refs,
        source_signature_ref="sig:source_pdf_shared_parser",
        
        # lane (pdfium text layer + shared clause-parser lowerer). Disjoint from the reference
        # lane's classes, so a byte-identical matched cell mints a real ReferenceExact.
        source_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in SOURCE_ENGINE_LINEAGE_CLASSES
        ],
        reference_signature_ref="sig:reference_akn_independent",
        # The registered ENGINE_LINEAGE classes for the XML/AKN REFERENCE lane (lxml/libxml2 parse
        # + independent AKN lowerer).
        reference_signature_components=[
            (ENGINE_LINEAGE_KIND, cls) for cls in REFERENCE_ENGINE_LINEAGE_CLASSES
        ],
        equivalence_implementation_digest=(
            f"strict_byte_identity:{NON_MASKING_FOLD_SET_FINGERPRINT}:"
            f"{LOWERING_ID}"
        ),
        # Each reading claim is grounded in the ARTIFACT it was derived from: the candidate (PDF)
        # reading in the source reading bytes, the reference (XML) reading in the XML bytes. These
        # content-addressed grounding ids make the claim tamper-evident and satisfy the hardened
        # validator's "a claim must be grounded in ≥1 source component" gate.
        candidate_grounding_component_hex=hashlib.sha256(
            inputs.reading_text.encode("utf-8")
        ).hexdigest(),
        reference_grounding_component_hex=hashlib.sha256(inputs.xml_bytes).hexdigest(),
    )
    structural_check(bundle)
    return HEOpDispositionReport(he_id=he_id, account=account, bundle=bundle)
