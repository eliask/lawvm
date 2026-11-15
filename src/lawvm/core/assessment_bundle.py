'\n\nSo the account here enumerates the COMPLETE set of\ncomparison units UP FRONT (:func:`assess_universe`): every source occurrence and every\nreference occurrence, each with a stable side-local id, classified as\nmatched / kind_mismatch / source_only / reference_only / duplicate, and each mapped to\nEXACTLY ONE terminal :class:`~lawvm.core.source_document.disposition.Disposition`. No unit is\ndropped by an overlap gate; an exception while resolving a matched cell yields a typed\n``Unresolved(CENSUS_INCOMPLETE)``, never a silent drop or a ``(0,0,0)`` — the universe stays\nTOTAL and the census sums to ``|universe|``.\n\nDOMAIN NEUTRALITY\n-----------------\nThis module carries NO jurisdiction vocabulary and imports nothing from the jurisdiction\nfrontends. It takes generic op-occurrences and a caller-supplied matched-cell resolver, and it\nemits the document-general wire (unit, dimension, claim, evidence, equivalence spec, dependency\nsignature, disposition, census). The FI-specific lowering + promotion lives in the Finland HE\ndisposition adapter (``finland/he_disposition_adapter.py``), which calls THIS.\n'
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, TypeGuard

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.projection_loss import (
    ProjectionLossReceipt,
    assert_lossy_projection_conserved,
    reason_projection_loss,
    iter_reason_projection_losses,
    projection_loss_receipts_root,
)
from lawvm.core.source_document.disposition import (
    Disposition,
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
    census_key,
)

__all__ = [
    "SCHEMA_ID",
    "REQUIRED_FIELDS",
    "STRICT_EQUIVALENCE_SPEC_REF",
    "ENGINE_LINEAGE_KIND",
    "SOURCE_ENGINE_LINEAGE_CLASSES",
    "REFERENCE_ENGINE_LINEAGE_CLASSES",
    "REFERENCE_EXACT_BASIS",
    "Occurrence",
    "MatchedOutcome",
    "UnitRecord",
    "UniverseAccount",
    "assess_universe",
    "reason_projection",
    "assert_reason_projection_conserved",
    "build_assessment_bundle",
    "structural_check",
    "AssessmentBundleShapeError",
]


SCHEMA_ID: Final[str] = "lawvm.assessment_bundle/v1"

#: The exact, closed set of 18 top-level fields a v1 bundle carries (mirrors

REQUIRED_FIELDS: Final[tuple[str, ...]] = (
    "schema_id",
    "producer_id",
    "consumer_profile_id",
    "source_package_refs",
    "unit_universe",
    "universe_enumeration_receipts",
    "candidate_claims",
    "reference_claims",
    "dependency_signatures",
    "equivalence_specs",
    "comparison_evidence",
    "alignment_evidence",
    "coverage_receipts",
    "disposition_ledger",
    "disposition_census",
    "audit_facts",
    "policy_id",
    "view_requirements",
)

_ARRAY_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "source_package_refs",
        "unit_universe",
        "universe_enumeration_receipts",
        "candidate_claims",
        "reference_claims",
        "dependency_signatures",
        "equivalence_specs",
        "comparison_evidence",
        "alignment_evidence",
        "coverage_receipts",
        "disposition_ledger",
        "audit_facts",
        "view_requirements",
    }
)
_OBJECT_FIELDS: Final[frozenset[str]] = frozenset({"disposition_census"})
_STRING_FIELDS: Final[frozenset[str]] = frozenset(
    {"schema_id", "producer_id", "consumer_profile_id", "policy_id"}
)

#: The single STRICT (empty-materiality-scope) byte-identity equivalence spec every unit's
#: relation is declared under. Only a byte-identical comparison (an EMPTY fired-difference
#: receipt) certifies ReferenceExact under it — the sole reliance-grade case.
STRICT_EQUIVALENCE_SPEC_REF: Final[str] = "spec:strict_byte_identity"


#: unicode codepoint content (a born-digital PDF text-layer reading vs the XML reference).
_DIMENSION_UNICODE_CODEPOINTS: Final[str] = "unicode_codepoints"


#: DECLARED PDF-unicode mapping (the pdfium text layer), not a source-native or vision claim.
_CLAIM_FAMILY: Final[str] = "declared_pdf_unicode_mapping"


#: package) the reading was derived from. A claim MUST carry ≥1 grounding component (the hardened
#: validator refuses an ungrounded claim), and an op-body reading is grounded in its source artifact.
_GROUNDING_KIND_ARTIFACT: Final[str] = "artifact"


#: ``accepted_bases`` member of every view requirement this producer declares (the reliance-grade
#: view is exact-or-nothing; a ``Corroborated`` cell never satisfies an exact-only requirement).
REFERENCE_EXACT_BASIS: Final[str] = "reference_exact"


def _is_mapping_row(value: JsonValue) -> TypeGuard[Mapping[str, JsonValue]]:
    return isinstance(value, Mapping)


def _is_int_mapping(value: JsonValue) -> TypeGuard[Mapping[str, int]]:
    return isinstance(value, Mapping)



#: on. A ``ReferenceExact``'s reference-independence is asserted on this axis ONLY (both lanes
#: must consume the same source occurrence, so INPUT_REPRESENTATION is necessarily shared).
ENGINE_LINEAGE_KIND: Final[str] = "engine_lineage"

#: The EXACT registered ``ENGINE_LINEAGE`` class strings the born-digital HE SOURCE lane declares,


#: pdfium text-layer extraction (``engine:pdfium_text_layer``) followed by the shared clause-parser
#: lowerer (``engine:clause_parser_lowerer``). DISJOINT from the reference lane's classes, so a
#: byte-identical matched cell mints a real (lineage-independent) ``ReferenceExact``.
SOURCE_ENGINE_LINEAGE_CLASSES: Final[tuple[str, ...]] = (
    "engine:pdfium_text_layer",
    "engine:clause_parser_lowerer",
)

#: The EXACT registered ``ENGINE_LINEAGE`` class strings the XML/AKN REFERENCE lane declares: a
#: libxml2/lxml XML parse (``engine:lxml_libxml2_xml_parse``) followed by an INDEPENDENT AKN
#: lowerer (``engine:akn_lowerer``). DISJOINT from :data:`SOURCE_ENGINE_LINEAGE_CLASSES` by
#: construction — were a lowerer shared, the two lanes would collide on that class and the
#: independence gate would (correctly) refuse the ``ReferenceExact``.
REFERENCE_ENGINE_LINEAGE_CLASSES: Final[tuple[str, ...]] = (
    "engine:lxml_libxml2_xml_parse",
    "engine:akn_lowerer",
)

# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
#

# INDEPENDENT_PATH_UNAVAILABLE / EQUIVALENCE_MASKING_RISK / INDEPENDENT_APPLY_DISAGREEMENT /
# WITHIN_SOURCE_CONTRADICTION / OWNERSHIP_CONFLICT / POSITION_UNVERIFIED / EMPTY_NO_CLAIM /



# the module report as a schema-fidelity gap — the PRECISE lawvm reason survives in the
# lawvm-native headline census (:attr:`UniverseAccount.lawvm_census`), never fabricated away.
_ASSESSMENT_REASON: Final[Mapping[str, str]] = {
    UnresolvedReason.WITNESS_DISAGREEMENT.value: "witness_disagreement",
    UnresolvedReason.SOURCE_AMBIGUOUS.value: "source_ambiguous",
    UnresolvedReason.SOURCE_SEMANTIC_SPLIT.value: "source_semantic_split",
    UnresolvedReason.CONTENT_DIFFERENCE.value: "content_difference",
    UnresolvedReason.CENSUS_INCOMPLETE.value: "census_incomplete",
    UnresolvedReason.OUT_OF_CALIBRATION_DOMAIN.value: "out_of_calibration_domain",
    UnresolvedReason.CALIBRATION_INSUFFICIENT.value: "calibration_insufficient",
    
    # unlike the lossy mappings below, no vocabulary collapse occurs.
    UnresolvedReason.NO_INDEPENDENT_REFERENCE.value: "no_independent_reference",
    UnresolvedReason.HUMAN_REQUIRED.value: "human_required",
    
    UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value: "no_verifying_evidence",
    UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT.value: "witness_disagreement",
    UnresolvedReason.EQUIVALENCE_MASKING_RISK.value: "content_difference",
    UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value: "source_ambiguous",
    UnresolvedReason.OWNERSHIP_CONFLICT.value: "source_ambiguous",
    UnresolvedReason.POSITION_UNVERIFIED.value: "no_verifying_evidence",
    UnresolvedReason.EMPTY_NO_CLAIM.value: "no_verifying_evidence",
}


def reason_projection(reason: UnresolvedReason) -> str:
    '\n    Lossy collapses are conserved by :func:`reason_projection_loss`:\n    the precise LawVM reason remains recoverable via the retained locator and\n    :attr:`UniverseAccount.lawvm_census`.  Projecting a lossy member without a\n    receipt is refused by :func:`assert_reason_projection_conserved`.\n    '
    try:
        target = _ASSESSMENT_REASON[reason.value]
    except KeyError as exc:  # pragma: no cover - closed enum, defensive
        raise AssessmentBundleShapeError(
            f"no assessment reason mapping for LawVM reason {reason.value!r}"
        ) from exc
    receipt = reason_projection_loss(reason.value)
    if receipt is not None:
        assert_lossy_projection_conserved(
            claimed_lossy=True,
            receipts=(receipt,),
            subject_locator=receipt.retained_exact_source_locator,
        )
    return target


def assert_reason_projection_conserved(
    reason: UnresolvedReason,
) -> ProjectionLossReceipt | None:
    ''

    receipt = reason_projection_loss(reason.value)
    assert_lossy_projection_conserved(
        claimed_lossy=receipt is not None,
        receipts=() if receipt is None else (receipt,),
        subject_locator=f"lawvm.unresolved_reason:{reason.value}",
    )
    return receipt


# --------------------------------------------------------------------------- #
# The generic occurrence + universe account.                                   #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Occurrence:
    """One op-occurrence lowered from ONE side (source or reference) BEFORE matching.

    ``local_id`` is a stable side-local id UNIQUE within its side (the completeness anchor);
    ``match_key`` the canonical key the two sides are paired on (e.g. a homograph-folded
    target); ``action`` the op verb; ``payload`` the op body (``None`` for a body-less op such
    as a repeal); ``raw_ref`` the side's own native locator (never normalized toward the other
    side — carried so a resolver can re-derive from this side's own reading).
    """

    side: str  # "source | reference"
    local_id: str
    match_key: str
    action: str
    payload: str | None
    raw_ref: str = ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MatchedOutcome:
    """A resolver's verdict for ONE matched (source, reference) cell.

    ``disposition`` is the terminal lawvm disposition (a ``ReferenceExact`` ONLY when the cell
    is byte-identical under two independent lineages); ``fired_difference_classes`` the
    replayable comparator receipt — EMPTY iff the payloads were byte-identical (the sole
    ReferenceExact-eligible case), else the inert-fold classes that FIRED; ``candidate_payload``
    / ``reference_payload`` the two independently-read bodies a ReferenceExact cell binds as its
    candidate + (independent-lineage) reference claims.
    """

    disposition: Disposition
    fired_difference_classes: tuple[str, ...] = ()
    candidate_payload: str | None = None
    reference_payload: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnitRecord:
    """One comparison UNIT: a stable id, its classification, and its ONE terminal disposition."""

    unit_id: str
    classification: str
    disposition: Disposition
    source_occ: Occurrence | None = None
    reference_occ: Occurrence | None = None
    fired_difference_classes: tuple[str, ...] = ()
    candidate_payload: str | None = None
    reference_payload: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseAccount:
    """The TOTAL account: every unit with exactly one disposition + the two enumeration receipts.

    ``source_enumeration_complete`` / ``reference_enumeration_complete`` record whether each side's
    lowering lane ENUMERATED SUCCESSFULLY. A ``False`` (a lane that FAILED, distinct from a lane
    that legitimately produced no occurrences) is a BLOCKING incomplete-enumeration condition: the
    account carries a typed ``Unresolved(CENSUS_INCOMPLETE)`` sentinel unit for that side and the
    coverage receipt marks the universe non-clean — a failed lane never yields an empty-success
    "total" universe that looks complete (soundness hole #5).
    """

    units: tuple[UnitRecord, ...]
    source_occurrences: tuple[Occurrence, ...]
    reference_occurrences: tuple[Occurrence, ...]
    source_lowering_id: str
    reference_lowering_id: str
    source_enumeration_complete: bool = True
    reference_enumeration_complete: bool = True

    @property
    def lawvm_census(self) -> dict[str, int]:
        """The lawvm-native HEADLINE census — counts keyed by :func:`census_key` (precise reasons)."""
        out: dict[str, int] = {}
        for u in self.units:
            k = census_key(u.disposition)
            out[k] = (out[k] if k in out else 0) + 1
        return out

    @property
    def projection_loss_receipts(self) -> tuple[ProjectionLossReceipt, ...]:
        ''

        reasons: list[str] = []
        for unit in self.units:
            disposition = unit.disposition
            if isinstance(disposition, Unresolved):
                reasons.append(disposition.reason.value)
        return iter_reason_projection_losses(reasons)

    @property
    def projection_loss_receipts_root(self) -> str:
        """Permutation-stable root over :attr:`projection_loss_receipts`."""

        return projection_loss_receipts_root(self.projection_loss_receipts)


def _group_by_key(
    occurrences: Sequence[Occurrence],
) -> tuple[dict[str, Occurrence], list[tuple[Occurrence, UnresolvedReason]]]:
    """Split one side into (representative-per-key, duplicate occurrences + typed reason).

    A key occupied by EXACTLY ONE occurrence gets that occurrence as its representative. A key
    occupied by MORE THAN ONE occurrence is an AMBIGUOUS locus: it gets **NO representative**, and
    EVERY colliding occurrence becomes a typed duplicate unit — so the whole ambiguous locus is
    poisoned and can never be silently first-wins-ed into a ``ReferenceExact`` representative
    (soundness hole #6). The typed reason distinguishes the two ambiguity shapes:

      * >1 DISTINCT action at the key   → ``WITHIN_SOURCE_CONTRADICTION`` (a self-contradictory
        witness, e.g. a REPLACE and a REPEAL of the same target);
      * several SAME-action occurrences → ``OWNERSHIP_CONFLICT`` (two readings claim the same
        locus — one-to-one ownership violated, so neither is location-trustworthy).

    Order-invariant: the classification depends only on the occurrence SET at each key, never on
    reading order, and no occurrence is elected representative by arriving first.
    """
    by_key: dict[str, list[Occurrence]] = {}
    for occ in occurrences:
        by_key.setdefault(occ.match_key, []).append(occ)
    reps: dict[str, Occurrence] = {}
    dups: list[tuple[Occurrence, UnresolvedReason]] = []
    for _key, occs in by_key.items():
        if len(occs) == 1:
            reps[occs[0].match_key] = occs[0]
            continue
        # An ambiguous locus (>1 occurrence at one key): NO representative — every colliding
        # occurrence is a typed duplicate unit, so a first same-action duplicate never becomes a
        # ReferenceExact representative and the whole locus is typed-unresolved.
        reason = (
            UnresolvedReason.WITHIN_SOURCE_CONTRADICTION
            if len({o.action for o in occs}) > 1
            else UnresolvedReason.OWNERSHIP_CONFLICT
        )
        for o in occs:
            dups.append((o, reason))
    return reps, dups


def assess_universe(
    source: Sequence[Occurrence],
    reference: Sequence[Occurrence],
    *,
    resolve_matched: Callable[[Occurrence, Occurrence], MatchedOutcome],
    source_lowering_id: str,
    reference_lowering_id: str,
    source_enumeration_complete: bool = True,
    reference_enumeration_complete: bool = True,
    extra_units: Sequence[UnitRecord] = (),
) -> UniverseAccount:
    """Enumerate the COMPLETE comparison universe and assign every unit ONE terminal disposition.

    ``resolve_matched(source_occ, reference_occ)`` is the caller's matched-cell resolver (the
    only place equivalence/promotion is decided); it is invoked ONLY for a same-action matched
    pair and is wrapped fail-closed here — any exception becomes ``Unresolved(CENSUS_INCOMPLETE)``
    for that unit, so a resolver failure NEVER drops a unit or sinks the whole account (the
    universe stays total). ``source_lowering_id`` / ``reference_lowering_id`` are recorded in the
    replayable enumeration receipts.

    Classification (every occurrence maps to EXACTLY ONE unit):

      * ``matched``          — a representative on both sides, SAME action → ``resolve_matched``;
      * ``kind_mismatch``    — a representative on both sides, DIFFERENT action → witness disagreement;
      * ``source_only``      — a representative only on the source side → witness disagreement
                               (the reference unit is missing);
      * ``reference_only``   — a representative only on the reference side → census incomplete
                               (the source unit is missing);
      * ``duplicate``        — a within-side duplicate/contradiction occurrence (typed, never merged).

    ``source_enumeration_complete`` / ``reference_enumeration_complete`` — ``False`` marks a
    lane whose lowering FAILED (never merely empty). Each failed lane contributes a BLOCKING
    typed ``Unresolved(CENSUS_INCOMPLETE)`` sentinel unit (``enumeration:<side>``), so a dual
    failure yields a non-empty, visibly-incomplete universe rather than an empty-success "total"
    (soundness hole #5).

    ``extra_units`` are caller-supplied PRE-TYPED terminal units for op/clause candidates the
    lowering DETECTED but could NOT turn into a comparable op-occurrence — an enacting-clause span
    that lowered to no op (an unsupported construction), an op whose structural target could not be
    resolved (a targetless op), or a per-clause lowering exception. Rather than DROPPING such a
    candidate (which would silently shrink the denominator — the universal-census hole this closes),
    the caller mints it as a typed ``Unresolved`` unit and passes it here; it joins the account
    verbatim, so every detected candidate is inventoried and the census stays a TOTAL denominator.
    Each ``extra_units`` id must be unique and disjoint from the ``unit:``/``dup:``/``enumeration:``
    ids (the caller namespaces them, e.g. ``drop:source:targetless_op:<hash>``).
    """
    source_reps, source_dups = _group_by_key(source)
    reference_reps, reference_dups = _group_by_key(reference)

    units: list[UnitRecord] = list(extra_units)
    for side, complete in (
        ("source", source_enumeration_complete),
        ("reference", reference_enumeration_complete),
    ):
        if not complete:
            units.append(
                UnitRecord(
                    unit_id=f"enumeration:{side}",
                    classification="enumeration_incomplete",
                    disposition=Unresolved(
                        reason=UnresolvedReason.CENSUS_INCOMPLETE,
                        required_action=f"reprocess_{side}_lowering",
                    ),
                )
            )
    for key in sorted(set(source_reps) | set(reference_reps)):
        s = source_reps.get(key)
        r = reference_reps.get(key)
        unit_id = f"unit:{key}"
        if s is not None and r is not None and s.action == r.action:
            try:
                outcome = resolve_matched(s, r)
            except Exception as exc:  # lawvm-failloud: emits typed Unresolved(CENSUS_INCOMPLETE) below — the error becomes a production-visible disposition, never a dropped unit
                units.append(
                    UnitRecord(
                        unit_id=unit_id,
                        classification="matched",
                        disposition=Unresolved(
                            reason=UnresolvedReason.CENSUS_INCOMPLETE,
                            required_action=f"reprocess:{type(exc).__name__}",
                        ),
                        source_occ=s,
                        reference_occ=r,
                    )
                )
                continue
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="matched",
                    disposition=outcome.disposition,
                    source_occ=s,
                    reference_occ=r,
                    fired_difference_classes=outcome.fired_difference_classes,
                    candidate_payload=outcome.candidate_payload,
                    reference_payload=outcome.reference_payload,
                )
            )
        elif s is not None and r is not None:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="kind_mismatch",
                    disposition=Unresolved(
                        reason=UnresolvedReason.WITNESS_DISAGREEMENT,
                        required_action="adjudicate_op_kind",
                    ),
                    source_occ=s,
                    reference_occ=r,
                )
            )
        elif s is not None:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="source_only",
                    disposition=Unresolved(
                        reason=UnresolvedReason.WITNESS_DISAGREEMENT,
                        required_action="confirm_reference_omission",
                    ),
                    source_occ=s,
                )
            )
        else:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="reference_only",
                    disposition=Unresolved(
                        reason=UnresolvedReason.CENSUS_INCOMPLETE,
                        required_action="recover_source_unit",
                    ),
                    reference_occ=r,
                )
            )

    # Duplicate unit ids derive from the occurrence's STABLE (non-positional) local id; two
    # byte-identical twin occurrences share a local id, so an ordinal suffix (stable because
    # identical twins are interchangeable) keeps their unit ids distinct without reintroducing a
    # positional index.
    dup_ordinal: dict[tuple[str, str], int] = {}
    for occ, reason in (*source_dups, *reference_dups):
        dup_key = (occ.side, occ.local_id)
        n = dup_ordinal[dup_key] if dup_key in dup_ordinal else 0
        dup_ordinal[dup_key] = n + 1
        base = f"dup:{occ.side}:{occ.local_id}"
        unit_id = base if n == 0 else f"{base}#{n}"
        units.append(
            UnitRecord(
                unit_id=unit_id,
                classification="duplicate",
                disposition=Unresolved(reason=reason, required_action="deduplicate_occurrence"),
                source_occ=occ if occ.side == "source" else None,
                reference_occ=occ if occ.side == "reference" else None,
            )
        )

    return UniverseAccount(
        units=tuple(units),
        source_occurrences=tuple(source),
        reference_occurrences=tuple(reference),
        source_lowering_id=source_lowering_id,
        reference_lowering_id=reference_lowering_id,
        source_enumeration_complete=source_enumeration_complete,
        reference_enumeration_complete=reference_enumeration_complete,
    )


# --------------------------------------------------------------------------- #
# The wire emitter (18 fields) + a LOCAL structural check.                     #
# --------------------------------------------------------------------------- #


def _codepoints(text: str) -> list[int]:
    return [ord(c) for c in text]


def _claim_row(
    claim_ref: str, unit_id: str, content: str, grounding_component_hex: str
) -> dict[str, JsonValue]:
    """A CODEPOINT_SEQUENCE claim over a unit's op-body content (a document-general reading claim).

    Grounded in AT LEAST ONE source component (the artifact the reading was derived from,
    ``grounding_component_hex``) — a claim with no grounding is refused by the hardened validator
    (``a claim must be grounded in at least one source component``). The candidate claim grounds in
    the SOURCE (PDF) artifact, the reference claim in the REFERENCE (XML) artifact.
    """
    return {
        "claim_ref": claim_ref,
        "claim_kind": "codepoint_sequence",
        "value": {"kind": "codepoint_sequence", "codepoints": _codepoints(content)},
        "subject_dimension": _DIMENSION_UNICODE_CODEPOINTS,
        "subject_locus": unit_id,
        "grounding": [{"component_kind": _GROUNDING_KIND_ARTIFACT, "ref_hex": grounding_component_hex}],
    }


def build_assessment_bundle(
    account: UniverseAccount,
    *,
    producer_id: str,
    consumer_profile_id: str,
    policy_id: str,
    source_package_refs: Sequence[str],
    source_signature_ref: str,
    source_signature_components: Sequence[tuple[str, str]],
    reference_signature_ref: str,
    reference_signature_components: Sequence[tuple[str, str]],
    equivalence_implementation_digest: str,
    candidate_grounding_component_hex: str,
    reference_grounding_component_hex: str,
) -> Mapping[str, JsonValue]:
    "\n    Every field is populated FAITHFULLY to the hardened schema the downstream assessment consumer's validator\n    reconstructs , or HONESTLY MINIMAL where lawvm cannot yet produce a value\n    (``audit_facts`` empty pre-#22; no ``corroborated`` cell; ``alignment_evidence`` empty — op-key\n    alignment is implicit in the shared match key). The two dependency signatures carry\n    ``ENGINE_LINEAGE`` components (the only axis the downstream assessment consumer's reference-independence predicate\n    compares); the source vs reference engine-class sets must be NON-EMPTY and DISJOINT, so a\n    matched byte-identical cell mints a real (lineage-independent) ReferenceExact.\n\n    FAIL-CLOSED per ``reference_exact`` cell (reliance-critical): a cell is emitted as\n    ``reference_exact`` ONLY when it can carry BOTH independent claim values (candidate + reference\n    present AND byte-equal — the validator PERFORMS this equality itself) AND the source/reference\n    engine lineages are non-empty and disjoint. A cell that cannot is DOWNGRADED to a typed\n    ``Unresolved(CENSUS_INCOMPLETE)`` in the wire — never a ``reference_exact`` the validator would\n    refuse (``REFERENCE_VALUE_MISMATCH`` / ``MISSING_ENGINE_LINEAGE`` / ``SHARED_LINEAGE``).\n\n    ``view_requirements`` is the NON-EMPTY exact-only view: one ``reference_exact``-basis\n    requirement per emitted ``reference_exact`` cell (empty ``view_requirements`` is rejected by\n    the downstream assessment consumer's accepted-basis evaluator). With no ``reference_exact`` cell the view names the\n    first unit and is necessarily UNSATISFIED (fail-closed non-sealable), never silently absent.\n    "
    unit_universe: list[dict[str, JsonValue]] = []
    candidate_claims: list[dict[str, JsonValue]] = []
    reference_claims: list[dict[str, JsonValue]] = []
    comparison_evidence: list[dict[str, JsonValue]] = []
    disposition_ledger: list[dict[str, JsonValue]] = []
    reference_exact_units: list[str] = []

    # (hole #1) The engine-lineage class sets the ReferenceExact independence rests on. They must be
    # NON-EMPTY and DISJOINT for ANY reference_exact to be emittable; otherwise every matched cell
    # fails closed to Unresolved (a shared/empty lineage cannot certify independence).
    source_engine_classes = frozenset(
        v for k, v in source_signature_components if k == ENGINE_LINEAGE_KIND
    )
    reference_engine_classes = frozenset(
        v for k, v in reference_signature_components if k == ENGINE_LINEAGE_KIND
    )
    lineage_independent = bool(source_engine_classes) and bool(
        reference_engine_classes
    ) and not (source_engine_classes & reference_engine_classes)

    # A reading claim MUST be grounded in a non-empty source-component id (the hardened validator
    # refuses an ungrounded claim). Fail-closed at emit time rather than shipping a refused claim.
    if not candidate_grounding_component_hex or not reference_grounding_component_hex:
        raise AssessmentBundleShapeError(
            "candidate/reference grounding component hex must be non-empty (a claim must be "
            "grounded in at least one source component)"
        )

    for u in account.units:
        unit_universe.append(
            {
                "unit": u.unit_id,
                "dimension": _DIMENSION_UNICODE_CODEPOINTS,
                "claim_family": _CLAIM_FAMILY,
                "equivalence_spec_ref": STRICT_EQUIVALENCE_SPEC_REF,
            }
        )
        disp = u.disposition
        # (hole #2) A reference_exact is emittable ONLY if it can carry BOTH independent claim
        # values and they are byte-equal (the validator re-performs this equality; a producer may
        # not assert an exactness its own submitted values contradict).
        rx_emittable = (
            isinstance(disp, ReferenceExact)
            and lineage_independent
            and u.candidate_payload is not None
            and u.reference_payload is not None
            and u.candidate_payload == u.reference_payload
        )
        if rx_emittable:
            if u.candidate_payload is None:
                raise ValueError(
                    "reference-exact emission requires a candidate payload"
                )
            if u.reference_payload is None:
                raise ValueError(
                    "reference-exact emission requires a reference payload"
                )
            cand_ref = f"cand:{u.unit_id}"
            ref_ref = f"ref:{u.unit_id}"
            ev_ref = f"ev:{u.unit_id}"
            candidate_claims.append(
                _claim_row(cand_ref, u.unit_id, u.candidate_payload, candidate_grounding_component_hex)
            )
            reference_claims.append(
                _claim_row(ref_ref, u.unit_id, u.reference_payload, reference_grounding_component_hex)
            )
            comparison_evidence.append(
                {
                    "evidence_ref": ev_ref,
                    "candidate_claim_ref": cand_ref,
                    "dependency_signature_ref": source_signature_ref,
                    "polarity": "supports",
                    "evidence_kind": "exact_match",
                    "equivalence_spec_ref": STRICT_EQUIVALENCE_SPEC_REF,
                    "observation_ids": [],
                    "measurements": {},
                    # EMPTY iff byte-identical (the sole ReferenceExact-eligible case).
                    "fired_difference_classes": list(u.fired_difference_classes),
                }
            )
            disposition_ledger.append(
                {
                    "unit": u.unit_id,
                    "dimension": _DIMENSION_UNICODE_CODEPOINTS,
                    "disposition": {
                        "variant": "reference_exact",
                        "reference_claim_ref": ref_ref,
                        "equivalence_spec_ref": STRICT_EQUIVALENCE_SPEC_REF,
                        "comparison_evidence_refs": [ev_ref],
                        "candidate_dependency_signature_ref": source_signature_ref,
                        "reference_dependency_signature_ref": reference_signature_ref,
                    },
                }
            )
            reference_exact_units.append(u.unit_id)
        elif isinstance(disp, Unresolved):
            disposition_ledger.append(
                {
                    "unit": u.unit_id,
                    "dimension": _DIMENSION_UNICODE_CODEPOINTS,
                    "disposition": {
                        "variant": "unresolved",
                        "reason": reason_projection(disp.reason),
                    },
                }
            )
        elif isinstance(disp, ReferenceExact):
            # A genuine ReferenceExact the wire could NOT carry as reliance-grade (missing/unequal
            # values or a non-disjoint lineage): FAIL CLOSED to a typed Unresolved, never a
            # reference_exact the validator would refuse.
            disposition_ledger.append(
                {
                    "unit": u.unit_id,
                    "dimension": _DIMENSION_UNICODE_CODEPOINTS,
                    "disposition": {
                        "variant": "unresolved",
                        "reason": reason_projection(UnresolvedReason.CENSUS_INCOMPLETE),
                    },
                }
            )
        else:  # pragma: no cover - defensive: the local union is only ReferenceExact | Unresolved
            # No local Corroborated exists , so this arm is unreachable; it stays as a fail-closed guard against any future
            # non-emittable disposition type.
            raise AssessmentBundleShapeError(
                f"unit {u.unit_id!r} carries a non-emittable disposition {type(disp).__name__} "
                "(schema v1 emits only reference_exact / unresolved)"
            )

    equivalence_specs = [
        {
            "spec_ref": STRICT_EQUIVALENCE_SPEC_REF,
            "rule_set": [],
            "implementation_digest": equivalence_implementation_digest,
            "parameters": {},
            "unicode_dependencies": {},
            # STRICT: an empty materiality scope — no inert (folded) and no material class, so
            # only RAW byte identity certifies (a fold firing => non-empty receipt => not exact).
            "materiality_scope": {"inert_classes": [], "material_classes": []},
        }
    ]
    dependency_signatures = [
        {
            "signature_ref": source_signature_ref,
            "signature_kind": "source_reading_lineage",
            "components": [{"kind": k, "value": v} for k, v in source_signature_components],
        },
        {
            "signature_ref": reference_signature_ref,
            "signature_kind": "reference_reading_lineage",
            "components": [{"kind": k, "value": v} for k, v in reference_signature_components],
        },
    ]

    census = _derive_census(disposition_ledger)
    view_requirements = _exact_only_view_requirements(reference_exact_units, unit_universe)

    bundle: dict[str, JsonValue] = {
        "schema_id": SCHEMA_ID,
        "producer_id": producer_id,
        "consumer_profile_id": consumer_profile_id,
        "source_package_refs": list(source_package_refs),
        "unit_universe": unit_universe,
        "universe_enumeration_receipts": _enumeration_receipts(account),
        "candidate_claims": candidate_claims,
        "reference_claims": reference_claims,
        "dependency_signatures": dependency_signatures,
        "equivalence_specs": equivalence_specs,
        "comparison_evidence": comparison_evidence,
        "alignment_evidence": [],
        "coverage_receipts": _coverage_receipts(account),
        "disposition_ledger": disposition_ledger,
        "disposition_census": census,
        "audit_facts": [],
        "policy_id": policy_id,
        "view_requirements": view_requirements,
    }
    return bundle


def _exact_only_view_requirements(
    reference_exact_units: Sequence[str], unit_universe: Sequence[Mapping[str, JsonValue]]
) -> list[dict[str, JsonValue]]:
    """The NON-EMPTY exact-only view: one ``reference_exact``-basis requirement per RX cell.

    Empty ``view_requirements`` is rejected by the downstream assessment consumer's accepted-basis evaluator (a view must
    state ≥1 requirement), so this is never ``[]`` over a non-empty universe. With no
    ``reference_exact`` cell the view names the first unit (deterministic, sorted) with an exact-only
    basis — necessarily UNSATISFIED (that cell is ``Unresolved``), i.e. a fail-closed non-sealable
    view rather than a silently-absent one. Over a genuinely empty universe there is nothing to
    view, so the list stays empty (a degenerate no-op bundle).
    """
    if reference_exact_units:
        units = list(reference_exact_units)
    elif unit_universe:
        units = [min(str(row["unit"]) for row in unit_universe)]
    else:
        return []
    return [
        {
            "unit": unit_id,
            "dimension": _DIMENSION_UNICODE_CODEPOINTS,
            "accepted_bases": [REFERENCE_EXACT_BASIS],
        }
        for unit_id in units
    ]


def _enumeration_receipts(account: UniverseAccount) -> list[dict[str, JsonValue]]:
    """One replayable receipt per side: the lowering id + the ORDERED occurrence enumeration.

    Makes the enumeration replayable (the downstream assessment consumer can only close the universe the producer
    declares; a receipt records EXACTLY the ordered occurrences the producer enumerated on each
    side, so a re-run is checkable and an omission is visible).
    """
    def _side(occs: tuple[Occurrence, ...], lowering_id: str, name: str) -> dict[str, JsonValue]:
        return {
            "side": name,
            "lowering_id": lowering_id,
            "occurrence_count": len(occs),
            "occurrences": [
                {
                    "local_id": o.local_id,
                    "match_key": o.match_key,
                    "action": o.action,
                    "has_payload": o.payload is not None,
                }
                for o in occs
            ],
        }

    return [
        _side(account.source_occurrences, account.source_lowering_id, "source"),
        _side(account.reference_occurrences, account.reference_lowering_id, "reference"),
    ]


def _coverage_receipts(account: UniverseAccount) -> list[dict[str, JsonValue]]:
    """A single totality receipt: the class tally + the per-side enumeration-completeness verdict.

    ``enumeration_complete`` is the AND of both lanes' completeness; ``blocking_incomplete_enumeration``
    is its negation. A failed lowering lane (``*_enumeration_complete == False``) makes this receipt
    BLOCKING — the universe is NOT a clean total — so a dual failure can never present as an
    empty-success "total" that looks complete (soundness hole #5).
    """
    by_class: dict[str, int] = {}
    for u in account.units:
        by_class[u.classification] = (
            by_class[u.classification] if u.classification in by_class else 0
        ) + 1
    complete = account.source_enumeration_complete and account.reference_enumeration_complete
    return [
        {
            "receipt_kind": "universe_totality",
            "unit_count": len(account.units),
            "source_occurrence_count": len(account.source_occurrences),
            "reference_occurrence_count": len(account.reference_occurrences),
            "units_by_classification": dict(sorted(by_class.items())),
            "source_enumeration_complete": account.source_enumeration_complete,
            "reference_enumeration_complete": account.reference_enumeration_complete,
            "enumeration_complete": complete,
            "blocking_incomplete_enumeration": not complete,
        }
    ]


def _derive_census(ledger: Sequence[Mapping[str, JsonValue]]) -> Mapping[str, JsonValue]:
    ''
    by_class: dict[str, int] = {}
    by_reason: dict[str, int] = {}
    for row in ledger:
        disp_raw = row["disposition"]
        if not _is_mapping_row(disp_raw):
            raise AssessmentBundleShapeError("ledger row missing disposition object")
        disp = disp_raw
        variant = str(disp["variant"])
        by_class[variant] = (by_class[variant] if variant in by_class else 0) + 1
        if variant == "unresolved":
            reason = str(disp["reason"])
            by_reason[reason] = (by_reason[reason] if reason in by_reason else 0) + 1
    return {"by_class": by_class, "by_reason": by_reason}


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #


class AssessmentBundleShapeError(ValueError):
    """A locally-detected structural non-conformance of an emitted bundle (fail-closed)."""


def canonical_json(bundle: Mapping[str, JsonValue]) -> str:
    """Deterministic canonical JSON (sorted keys, UTF-8, compact) — byte-stable across runs."""
    return json.dumps(bundle, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def structural_check(bundle: Mapping[str, JsonValue]) -> None:
    """A lightweight LOCAL check that ``bundle`` conforms to the v1 field + row shape.

    Mirrors what the downstream assessment consumer's validator would enforce structurally (18 exact fields, field
    container types, row shapes, graph closure of refs, and a census that re-derives from the
    ledger) WITHOUT importing the downstream assessment consumer. Deferred to #25: the real typed reconstruction +
    lineage/strict-spec proofs. Raises :class:`AssessmentBundleShapeError` on any violation.
    """
    keys = set(bundle)
    missing = set(REQUIRED_FIELDS) - keys
    extra = keys - set(REQUIRED_FIELDS)
    if missing:
        raise AssessmentBundleShapeError(f"missing field(s): {sorted(missing)}")
    if extra:
        raise AssessmentBundleShapeError(f"unknown field(s): {sorted(extra)}")
    if bundle["schema_id"] != SCHEMA_ID:
        raise AssessmentBundleShapeError(f"schema_id must be {SCHEMA_ID!r}")
    for name in _STRING_FIELDS:
        if not isinstance(bundle[name], str):
            raise AssessmentBundleShapeError(f"field {name!r} must be a string")
    for name in _ARRAY_FIELDS:
        if not isinstance(bundle[name], list):
            raise AssessmentBundleShapeError(f"field {name!r} must be a JSON array")
    for name in _OBJECT_FIELDS:
        if not isinstance(bundle[name], Mapping):
            raise AssessmentBundleShapeError(f"field {name!r} must be a JSON object")

    spec_refs = {_req_str(s, "spec_ref", "equivalence_specs") for s in _rows(bundle, "equivalence_specs")}
    sig_components: dict[str, frozenset[str]] = {}
    for s in _rows(bundle, "dependency_signatures"):
        ref = _req_str(s, "signature_ref", "dependency_signatures")
        comps = s.get("components")
        if not isinstance(comps, list):
            raise AssessmentBundleShapeError("dependency_signatures.components must be an array")
        engine_values: set[str] = set()
        for c in comps:
            if not _is_mapping_row(c):
                continue
            crow = c
            if crow.get("kind") == ENGINE_LINEAGE_KIND:
                engine_values.add(_req_str(crow, "value", "dependency_signatures.components"))
        sig_components[ref] = frozenset(engine_values)
    sig_refs = set(sig_components)
    for namespace in ("candidate_claims", "reference_claims"):
        for c in _rows(bundle, namespace):
            grounding = c.get("grounding")
            if not isinstance(grounding, list) or not grounding:
                raise AssessmentBundleShapeError(
                    f"{namespace}: a claim must be grounded in >=1 source component"
                )
            for g in grounding:
                if not isinstance(g, Mapping):
                    raise AssessmentBundleShapeError(f"{namespace}: grounding entry must be an object")
                _req_str(g, "component_kind", f"{namespace}.grounding")
                _req_str(g, "ref_hex", f"{namespace}.grounding")
    cand_value: dict[str, JsonValue] = {
        _req_str(c, "claim_ref", "candidate_claims"): c.get("value") for c in _rows(bundle, "candidate_claims")
    }
    ref_value: dict[str, JsonValue] = {
        _req_str(c, "claim_ref", "reference_claims"): c.get("value") for c in _rows(bundle, "reference_claims")
    }
    cand_refs = set(cand_value)
    ref_refs = set(ref_value)
    ev_rows = _rows(bundle, "comparison_evidence")
    ev_refs = {_req_str(e, "evidence_ref", "comparison_evidence") for e in ev_rows}
    ev_candidate: dict[str, str] = {}

    for e in ev_rows:
        cand_ref = _req_str(e, "candidate_claim_ref", "comparison_evidence")
        if cand_ref not in cand_refs:
            raise AssessmentBundleShapeError("comparison_evidence.candidate_claim_ref does not resolve")
        ev_candidate[_req_str(e, "evidence_ref", "comparison_evidence")] = cand_ref
        if _req_str(e, "dependency_signature_ref", "comparison_evidence") not in sig_refs:
            raise AssessmentBundleShapeError("comparison_evidence.dependency_signature_ref does not resolve")
        if "fired_difference_classes" not in e:
            raise AssessmentBundleShapeError("comparison_evidence row missing fired_difference_classes receipt")

    universe_keys: set[tuple[str, str]] = set()
    for row in _rows(bundle, "unit_universe"):
        unit = _req_str(row, "unit", "unit_universe")
        dim = _req_str(row, "dimension", "unit_universe")
        _req_str(row, "claim_family", "unit_universe")
        if _req_str(row, "equivalence_spec_ref", "unit_universe") not in spec_refs:
            raise AssessmentBundleShapeError("unit_universe.equivalence_spec_ref does not resolve")
        cell = (unit, dim)
        if cell in universe_keys:
            raise AssessmentBundleShapeError(f"duplicate universe cell {cell}")
        universe_keys.add(cell)

    ledger_cells: set[tuple[str, str]] = set()
    for row in _rows(bundle, "disposition_ledger"):
        unit = _req_str(row, "unit", "disposition_ledger")
        dim = _req_str(row, "dimension", "disposition_ledger")
        cell = (unit, dim)
        if cell not in universe_keys:
            raise AssessmentBundleShapeError(f"ledger cell {cell} is OUTSIDE the declared universe")
        if cell in ledger_cells:
            raise AssessmentBundleShapeError(f"duplicate ledger cell {cell}")
        ledger_cells.add(cell)
        disp_raw = row.get("disposition")
        if not _is_mapping_row(disp_raw):
            raise AssessmentBundleShapeError("ledger row missing disposition object")
        disp = disp_raw
        variant = disp.get("variant")
        if variant == "reference_exact":
            reference_claim_ref = _req_str(disp, "reference_claim_ref", "disposition")
            if reference_claim_ref not in ref_refs:
                raise AssessmentBundleShapeError("reference_exact.reference_claim_ref does not resolve")
            if _req_str(disp, "equivalence_spec_ref", "disposition") not in spec_refs:
                raise AssessmentBundleShapeError("reference_exact.equivalence_spec_ref does not resolve")
            ev_cited = disp.get("comparison_evidence_refs")
            if not isinstance(ev_cited, list) or not ev_cited:
                raise AssessmentBundleShapeError("reference_exact must cite >=1 comparison evidence")
            candidate_refs_cited: set[str] = set()
            for r in ev_cited:
                if r not in ev_refs:
                    raise AssessmentBundleShapeError("reference_exact.comparison_evidence_ref does not resolve")
                candidate_refs_cited.add(ev_candidate[str(r)])
            # (hole #2) mirror the validator-PERFORMED equality: the ONE cited candidate value must
            # be byte-equal to the disposition's reference value (a producer cannot assert an
            # exactness its own submitted claim values contradict — REFERENCE_VALUE_MISMATCH).
            if len(candidate_refs_cited) != 1:
                raise AssessmentBundleShapeError(
                    "reference_exact cites comparators naming != 1 distinct candidate claim"
                )
            (candidate_ref,) = tuple(candidate_refs_cited)
            if cand_value[candidate_ref] != ref_value[reference_claim_ref]:
                raise AssessmentBundleShapeError(
                    "reference_exact candidate claim value != reference claim value "
                    "(would be refused REFERENCE_VALUE_MISMATCH)"
                )
            cand_sig = _req_str(disp, "candidate_dependency_signature_ref", "disposition")
            ref_sig = _req_str(disp, "reference_dependency_signature_ref", "disposition")
            for name, k in (("candidate", cand_sig), ("reference", ref_sig)):
                if k not in sig_refs:
                    raise AssessmentBundleShapeError(
                        f"reference_exact.{name}_dependency_signature_ref does not resolve"
                    )
            # (hole #1) mirror the reference-independence gate: BOTH engine-lineage sets non-empty
            # and DISJOINT (an empty/shared engine lineage is refused MISSING/SHARED_LINEAGE).
            cand_engines = sig_components[cand_sig]
            ref_engines = sig_components[ref_sig]
            if not cand_engines or not ref_engines:
                raise AssessmentBundleShapeError(
                    "reference_exact rests on an EMPTY engine lineage (would be refused "
                    "MISSING_ENGINE_LINEAGE)"
                )
            if cand_engines & ref_engines:
                raise AssessmentBundleShapeError(
                    "reference_exact candidate/reference share engine-lineage class(es) "
                    f"{sorted(cand_engines & ref_engines)} (would be refused SHARED_LINEAGE)"
                )
        elif variant == "unresolved":
            _req_str(disp, "reason", "disposition")
        else:
            raise AssessmentBundleShapeError(f"unknown/unsupported disposition variant {variant!r}")

    if ledger_cells != universe_keys:
        raise AssessmentBundleShapeError(
            "ledger does not assign exactly one disposition to every universe cell "
            f"(missing {sorted(universe_keys - ledger_cells)})"
        )

    declared_raw = bundle["disposition_census"]
    if not _is_mapping_row(declared_raw):
        raise AssessmentBundleShapeError("disposition_census must be a JSON object")
    declared = declared_raw
    rederived = _derive_census(_rows(bundle, "disposition_ledger"))
    declared_by_class = declared["by_class"] if "by_class" in declared else {}
    declared_by_reason = declared["by_reason"] if "by_reason" in declared else {}
    if (
        not _is_int_mapping(declared_by_class)
        or not _is_int_mapping(declared_by_reason)
        or dict(declared_by_class) != rederived["by_class"]
        or dict(declared_by_reason) != rederived["by_reason"]
    ):
        raise AssessmentBundleShapeError(
            "declared disposition_census disagrees with the census re-derived from the ledger"
        )

    # (hole #3) view_requirements: NON-EMPTY over a non-empty universe (an empty view is rejected by
    
    view_rows = _rows(bundle, "view_requirements")
    if universe_keys and not view_rows:
        raise AssessmentBundleShapeError(
            "view_requirements is empty over a non-empty universe (an empty view is rejected)"
        )
    for row in view_rows:
        unit = _req_str(row, "unit", "view_requirements")
        dim = _req_str(row, "dimension", "view_requirements")
        if (unit, dim) not in universe_keys:
            raise AssessmentBundleShapeError(
                f"view_requirements names cell ({unit!r}, {dim!r}) outside the declared universe"
            )
        bases = row.get("accepted_bases")
        if not isinstance(bases, list) or not bases or any(not isinstance(b, str) for b in bases):
            raise AssessmentBundleShapeError(
                "view_requirements.accepted_bases must be a non-empty array of basis strings"
            )
        if list(bases) != [REFERENCE_EXACT_BASIS]:
            raise AssessmentBundleShapeError(
                f"view_requirements.accepted_bases must be exact-only [{REFERENCE_EXACT_BASIS!r}]"
            )


def _rows(bundle: Mapping[str, JsonValue], name: str) -> list[Mapping[str, JsonValue]]:
    value = bundle[name]
    if not isinstance(value, list):
        raise AssessmentBundleShapeError(f"field {name!r} must be an array")
    out: list[Mapping[str, JsonValue]] = []
    for i, row in enumerate(value):
        if not _is_mapping_row(row):
            raise AssessmentBundleShapeError(f"{name}[{i}] must be an object")
        out.append(row)
    return out


def _req_str(row: Mapping[str, JsonValue], key: str, ctx: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise AssessmentBundleShapeError(f"{ctx}: field {key!r} must be a non-empty string")
    return value
