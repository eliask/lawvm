'The FI HE assessment adapter — enumerate the complete PDF↔XML op universe, emit the bundle.\n\nThis is the Integration-M1 PRODUCER (task #20). It re-implements no equivalence and no promotion:\n\n  * SOURCE (candidate) enumeration — the PDF reading lowered through the SHARED clause parser\n    (:func:`lawvm.finland.he_branch_parser._parse_one_clause` off ``extract_enacting_clause_spans``),\n    the same pdfium-text + ``_parse_one_clause`` path the production comparator uses.\n  * REFERENCE enumeration — the trusted XML lowered through :func:`parse_he_branch` (the COMPLETE\n    answer-key op set, so the universe is total). Certification independence is NOT taken from\n    this shared-parser reference: it comes from a SECOND, genuinely independent AKN lowering\n    (:func:`lawvm.finland.he_independent_lowering.lower_xml_reference_independently`).\n  * MATCHED-cell resolution — :func:`lawvm.finland.he_independent_lowering.independent_promotion`,\n    which mints ``ReferenceExact`` ONLY under typed lineage-disjointness (PDF source vs\n    independent AKN reference) + op-tuple equality + an EMPTY masking-fold set (only a\n    byte-identical payload certifies). Shared-parser-only agreement is NEVER certified — it is a\n    typed ``Unresolved(INDEPENDENT_PATH_UNAVAILABLE)``.\n\nThis shared enumeration lineage does NOT taint certification: a ``ReferenceExact``\nis gated on the SECOND, provably-disjoint AKN reference lineage, and shared-parser-only\nagreement yields ``INDEPENDENT_PATH_UNAVAILABLE``. Enumeration-for-completeness and\ncertification-under-independence are deliberately separate lanes (Sol §4.1).\n\nUNIVERSAL ENUMERATION — no candidate silently dropped (task #38)\n----------------------------------------------------------------\nThe op universe must be a TOTAL denominator: every op/clause candidate the lowering DETECTS but\ncannot turn into a comparable op enters the account as a typed terminal ``Unresolved`` SENTINEL,\nnever a silent drop. :func:`lower_source_universe` / :func:`lower_reference_universe` route each\nsuch candidate — an enacting-clause span that lowered to NO op (an unsupported construction), an\nop whose structural target could not be resolved (a targetless op, via\n:func:`lawvm.tools.fi_he_ir_compare.partition_branch_ops` instead of the drop-silently\n``flatten_branch_ops``), and a per-clause lowering EXCEPTION (mirroring the corpus driver\'s\nexception-as-row discipline) — into an ``Unresolved(CENSUS_INCOMPLETE)`` unit passed to\n:func:`assess_universe` as ``extra_units``. An UNSUPPORTED AKN construction on the certification\npath is NOT a new unit (that would double-count the shared-parser reference op that already exists\nin the universe); it manifests on its matched/reference unit as\n``Unresolved(INDEPENDENT_PATH_UNAVAILABLE)`` — a typed terminal state, not a silent absence. A\nlegitimately non-amending HE (no enacting clause on either witness, no sentinel) has an empty\nuniverse; a "text existed but produced no op" coverage gap now surfaces as a sentinel, so it can\nnever masquerade as that empty-success.\n\nThe generic accounting + wire emission live in the jurisdiction-neutral\n:mod:`lawvm.core.assessment_bundle`; this module supplies only the FI HE lowering + the\nmatched-cell resolver.\n'
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional, cast

from lawvm.core.assessment_bundle import (
    ENGINE_LINEAGE_KIND,
    REFERENCE_ENGINE_LINEAGE_CLASSES,
    SOURCE_ENGINE_LINEAGE_CLASSES,
    MatchedOutcome,
    Occurrence,
    UnitRecord,
    UniverseAccount,
    assess_universe,
    build_assessment_bundle,
    canonical_json,
    structural_check,
)
from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.finland.he_branch_parser import (
    BranchParseRecovery,
    BranchProposedOp,
    _parse_one_clause,
    parse_he_branch,
)
from lawvm.finland.he_independent_lowering import (
    LOWERING_ID,
    NON_MASKING_FOLD_SET_FINGERPRINT,
    LoweringResult,
    independent_promotion,
    lower_xml_reference_independently,
)
from lawvm.finland.he_operation_claim_overlay import (
    OperationClaimOverlay,
    OperationReferenceExact,
    canonical_overlay_json,
    operation_overlays,
)
from lawvm.tools.fi_he_ir_compare import (
    PARSER_ID,
    _pdf_proposed_bodies,
    _section_label_of,
    _statute_id_of,
    _xml_proposed_bodies,
    extract_enacting_clause_spans,
    operation_locus_key,
    partition_branch_ops,
)

__all__ = [
    "HEAssessmentInputs",
    "HEOpDispositionReport",
    "SourceUniverse",
    "ReferenceUniverse",
    "PRODUCER_ID",
    "CONSUMER_PROFILE_ID",
    "POLICY_ID",
    "assess_he_operations",
    "lower_source_occurrences",
    "lower_reference_occurrences",
    "lower_source_universe",
    "lower_reference_universe",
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
    operation_claims: tuple[OperationReferenceExact, ...] = ()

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

    def operation_overlay_json(self) -> str:
        """The separate LawVM-owned full-operation sidecar; never the wire bundle."""
        return canonical_overlay_json(
            OperationClaimOverlay(he_id=self.he_id, claims=self.operation_claims)
        )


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


@dataclass(frozen=True, slots=True)
class SourceUniverse:
    """The TOTAL source lowering: comparable op-occurrences + the enumeration-DROP sentinels.

    ``occurrences`` are the comparable source ops; ``sentinels`` are typed terminal
    ``Unresolved(CENSUS_INCOMPLETE)`` units for op/clause candidates the reading DETECTED but could
    not lower to a comparable op — a named carrier (never a wide positional tuple) so the two lanes
    stay legible across the enumeration seam.
    """

    occurrences: tuple[Occurrence, ...]
    sentinels: tuple[UnitRecord, ...]


@dataclass(frozen=True, slots=True)
class ReferenceUniverse:
    """The TOTAL reference lowering: comparable occurrences + drop sentinels + the branch id."""

    occurrences: tuple[Occurrence, ...]
    sentinels: tuple[UnitRecord, ...]
    branch_id: str


def _mint_drop_sentinel(
    namespace: str, content_parts: tuple[str, ...], required_action: str, used: dict[str, int]
) -> UnitRecord:
    """Mint ONE typed terminal ``Unresolved(CENSUS_INCOMPLETE)`` unit for a DROPPED op/clause.

    ``namespace`` names the drop SHAPE (``drop:source:targetless_op`` /
    ``drop:source:unsupported_construction`` / ``drop:source:clause_exception`` and the
    ``reference`` twins); ``content_parts`` are HASHED (never emitted as text) into a stable,
    NON-POSITIONAL id so a reordering of the reading does not renumber sentinels and NO real HE
    payload leaks into the id. ``used`` disambiguates a genuine hash collision with a stable
    ordinal suffix (two indistinguishable dropped candidates stay two distinct units). The reason
    is always ``CENSUS_INCOMPLETE`` — a dropped candidate is precisely an OMISSION from the
    enumerated universe (the closed-enum member for "the unit set is not proven complete"); the
    precise shape lives in the namespace + ``required_action``, so the reason tally stays a single
    honest "enumeration incomplete" bucket without expanding the closed reason enum.
    """
    digest = hashlib.sha256("\x00".join(content_parts).encode("utf-8")).hexdigest()[:16]
    base = f"{namespace}:{digest}"
    n = used.get(base, 0)
    used[base] = n + 1
    unit_id = base if n == 0 else f"{base}#{n}"
    return UnitRecord(
        unit_id=unit_id,
        classification="enumeration_incomplete",
        disposition=Unresolved(
            reason=UnresolvedReason.CENSUS_INCOMPLETE, required_action=required_action
        ),
    )


def lower_source_universe(
    reading_text: str, he_id: str, branch_id: str
) -> SourceUniverse:
    """Lower the PDF source reading into (ordered op-occurrences, DROP sentinels) — TOTAL, no drop.

    Uses the SAME pdfium-text + ``_parse_one_clause`` path as the production comparator: segment
    enacting-clause spans, lower each clause, partition to comparable ``(action, target_ref)`` ops
    (kept) vs targetless ops (dropped), and attach the PDF-derived body to each kept op. Every
    enacting-clause candidate the reading DETECTED but the lowering could not turn into a comparable
    op is inventoried as a typed terminal ``Unresolved`` sentinel instead of being silently dropped
    (the universal-census discipline):

      * a span that lowered to NO op → ``drop:source:unsupported_construction``;
      * a per-clause lowering EXCEPTION → ``drop:source:clause_exception`` (mirrors the corpus
        driver's exception-as-row discipline: one bad clause never sinks the side, and never
        vanishes);
      * an op whose structural target could not be resolved (empty ``target_provision_ref``) →
        ``drop:source:targetless_op``.

    A reading that yields no clause AND no sentinel returns an empty source universe (a genuinely
    non-amending source; every reference op then becomes ``reference_only``).
    """
    spans = extract_enacting_clause_spans(reading_text)
    pdf_ops: list[object] = []
    sentinels: list[UnitRecord] = []
    used: dict[str, int] = {}
    for span in spans:
        try:
            new_ops, _findings = _parse_one_clause(span, len(pdf_ops), he_id, branch_id)
        except Exception as exc:  # lawvm-failloud: one un-lowerable clause becomes a typed drop sentinel (never sinks the side, never silently gone)
            sentinels.append(
                _mint_drop_sentinel(
                    "drop:source:clause_exception",
                    (span, type(exc).__name__),
                    f"reprocess_clause:{type(exc).__name__}",
                    used,
                )
            )
            continue
        if not new_ops:
            # An enacting-clause span the shared parser could not lower to ANY op (an unsupported
            # construction): inventoried, never dropped.
            sentinels.append(
                _mint_drop_sentinel(
                    "drop:source:unsupported_construction",
                    (span,),
                    "lower_unsupported_construction",
                    used,
                )
            )
            continue
        pdf_ops.extend(new_ops)
    pdf_flat, targetless = partition_branch_ops(tuple(pdf_ops))
    for raw in targetless:
        op = cast(BranchProposedOp, raw)
        sentinels.append(
            _mint_drop_sentinel(
                "drop:source:targetless_op",
                (op.operation_kind, op.target_statute_id, op.source_span_text),
                "resolve_op_target",
                used,
            )
        )
    pdf_bodies = _pdf_proposed_bodies(reading_text)
    out: list[Occurrence] = []
    for op_flat in pdf_flat:
        body = pdf_bodies.get(
            (_statute_id_of(op_flat.target_ref), _section_label_of(op_flat.target_ref))
        )
        out.append(
            Occurrence(
                side="source",
                local_id=_stable_local_id("source", op_flat.action, op_flat.target_ref, body),
                match_key=operation_locus_key(
                    op_flat.action, op_flat.target_ref, relocation_dest=op_flat.relocation_dest
                ),
                action=op_flat.action,
                payload=body,
                raw_ref=op_flat.target_ref,
            )
        )
    return SourceUniverse(occurrences=tuple(out), sentinels=tuple(sentinels))


def lower_source_occurrences(
    reading_text: str, he_id: str, branch_id: str
) -> tuple[Occurrence, ...]:
    """The comparable source op-occurrences only (drops routed to sentinels via
    :func:`lower_source_universe`). Kept for callers that need just the occurrence enumeration."""
    return lower_source_universe(reading_text, he_id, branch_id).occurrences


def lower_reference_universe(
    xml_bytes: bytes, *, he_year: int, he_number: int, he_id: str
) -> ReferenceUniverse:
    """Lower the trusted XML into (COMPLETE reference op-occurrences, DROP sentinels, branch id).

    The reference enumeration is the FULL answer-key op set (:func:`parse_he_branch`) so the
    declared universe is total. Symmetric to :func:`lower_source_universe`, every answer-key
    candidate the parser DETECTED but could not turn into a comparable op is inventoried as a typed
    terminal ``Unresolved`` sentinel rather than dropped:

      * a clause the shared parser recorded as un-parseable (a ``BranchParseRecovery`` finding on
        ``parse_he_branch``, i.e. NO op parsed) → ``drop:reference:unsupported_construction``;
      * an op whose structural target could not be resolved → ``drop:reference:targetless_op``.

    (Certification independence comes from a separate AKN lowering, not from this shared-parser
    enumeration — see the module docstring.)
    """
    branch = parse_he_branch(xml_bytes, he_year=he_year, he_number=he_number, he_id=he_id)
    xml_flat, targetless = partition_branch_ops(branch.proposed_ops)
    sentinels: list[UnitRecord] = []
    used: dict[str, int] = {}
    for finding in branch.parse_findings:  # answer-key clauses that lowered to NO op
        if isinstance(finding, BranchParseRecovery):
            sentinels.append(
                _mint_drop_sentinel(
                    "drop:reference:unsupported_construction",
                    (finding.rule_id, finding.clause_text),
                    "lower_unsupported_construction",
                    used,
                )
            )
    for raw in targetless:
        op = cast(BranchProposedOp, raw)
        sentinels.append(
            _mint_drop_sentinel(
                "drop:reference:targetless_op",
                (op.operation_kind, op.target_statute_id, op.source_span_text),
                "resolve_op_target",
                used,
            )
        )
    xml_bodies = _xml_proposed_bodies(xml_bytes)
    out: list[Occurrence] = []
    for op_flat in xml_flat:
        body = xml_bodies.get(
            (_statute_id_of(op_flat.target_ref), _section_label_of(op_flat.target_ref))
        )
        out.append(
            Occurrence(
                side="reference",
                local_id=_stable_local_id(
                    "reference", op_flat.action, op_flat.target_ref, body
                ),
                match_key=operation_locus_key(
                    op_flat.action, op_flat.target_ref, relocation_dest=op_flat.relocation_dest
                ),
                action=op_flat.action,
                payload=body,
                raw_ref=op_flat.target_ref,
            )
        )
    return ReferenceUniverse(
        occurrences=tuple(out), sentinels=tuple(sentinels), branch_id=branch.branch_id
    )


def lower_reference_occurrences(
    xml_bytes: bytes, *, he_year: int, he_number: int, he_id: str
) -> tuple[tuple[Occurrence, ...], str]:
    """The comparable reference op-occurrences + branch id (drops routed to sentinels via
    :func:`lower_reference_universe`). Kept for callers that need just the enumeration."""
    ref = lower_reference_universe(
        xml_bytes, he_year=he_year, he_number=he_number, he_id=he_id
    )
    return ref.occurrences, ref.branch_id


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
    reference_occ: tuple[Occurrence, ...] = ()
    reference_sentinels: tuple[UnitRecord, ...] = ()
    branch_id = ""
    try:
        ref_universe = lower_reference_universe(
            inputs.xml_bytes, he_year=inputs.he_year, he_number=inputs.he_number, he_id=he_id
        )
        reference_occ = ref_universe.occurrences
        reference_sentinels = ref_universe.sentinels
        branch_id = ref_universe.branch_id
    except Exception:  # lawvm-failloud: an unreadable XML reference is a BLOCKING incomplete reference enumeration (typed enumeration:reference sentinel), never an empty-success total
        reference_enumeration_complete = False

    source_enumeration_complete = True
    source_occ: tuple[Occurrence, ...] = ()
    source_sentinels: tuple[UnitRecord, ...] = ()
    try:
        src_universe = lower_source_universe(inputs.reading_text, he_id, branch_id)
        source_occ = src_universe.occurrences
        source_sentinels = src_universe.sentinels
    except Exception:  # lawvm-failloud: an unreadable PDF source is a BLOCKING incomplete source enumeration (typed enumeration:source sentinel), never an empty-success total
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
        # Every op/clause candidate DETECTED but not lowerable to a comparable occurrence enters the
        # universe as a typed terminal Unresolved(CENSUS_INCOMPLETE) sentinel — never silently
        # dropped from the denominator (the universal-census discipline; holes #1/#2/#4).
        extra_units=(*source_sentinels, *reference_sentinels),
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
    claims = operation_overlays(account.units)
    if len(claims) != sum(
        1 for unit in account.units if isinstance(unit.disposition, ReferenceExact)
    ):
        raise RuntimeError("operation-claim overlay did not conserve every internal ReferenceExact")
    return HEOpDispositionReport(
        he_id=he_id, account=account, bundle=bundle, operation_claims=claims
    )
