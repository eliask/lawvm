'\n\nSo the account here enumerates the COMPLETE set of\ncomparison units UP FRONT (:func:`assess_universe`): every source occurrence and every\nreference occurrence, each with a stable side-local id, classified as\nmatched / kind_mismatch / source_only / reference_only / duplicate, and each mapped to\nEXACTLY ONE terminal :class:`~lawvm.core.source_document.disposition.Disposition`. No unit is\ndropped by an overlap gate; an exception while resolving a matched cell yields a typed\n``Unresolved(CENSUS_INCOMPLETE)``, never a silent drop or a ``(0,0,0)`` — the universe stays\nTOTAL and the census sums to ``|universe|``.\n\nDOMAIN NEUTRALITY\n-----------------\nThis module carries NO jurisdiction vocabulary and imports nothing from the jurisdiction\nfrontends. It takes generic op-occurrences and a caller-supplied matched-cell resolver, and it\nemits the document-general wire (unit, dimension, claim, evidence, equivalence spec, dependency\nsignature, disposition, census). The FI-specific lowering + promotion lives in the Finland HE\ndisposition adapter (``finland/he_disposition_adapter.py``), which calls THIS.\n'
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Optional, cast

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
    "Occurrence",
    "MatchedOutcome",
    "UnitRecord",
    "UniverseAccount",
    "assess_universe",
    "reason_projection",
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
    ''
    try:
        return _ASSESSMENT_REASON[reason.value]
    except KeyError as exc:  # pragma: no cover - closed enum, defensive
        raise AssessmentBundleShapeError(
            f"no assessment reason mapping for LawVM reason {reason.value!r}"
        ) from exc


# --------------------------------------------------------------------------- #
# The generic occurrence + universe account.                                   #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class Occurrence:
    """One op-occurrence lowered from ONE side (source or reference) BEFORE matching.

    ``local_id`` is a stable side-local id UNIQUE within its side (the completeness anchor);
    ``match_key`` the canonical key the two sides are paired on (e.g. a homograph-folded
    target); ``action`` the op verb; ``payload`` the op body (``None`` for a body-less op such
    as a repeal); ``raw_ref`` the side's own native locator (never normalized toward the other
    side — carried so a resolver can re-derive from this side's own reading).
    """

    side: str  # "source" | "reference"
    local_id: str
    match_key: str
    action: str
    payload: Optional[str]
    raw_ref: str = ""


@dataclass(frozen=True, slots=True)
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
    candidate_payload: Optional[str] = None
    reference_payload: Optional[str] = None


@dataclass(frozen=True, slots=True)
class UnitRecord:
    """One comparison UNIT: a stable id, its classification, and its ONE terminal disposition."""

    unit_id: str
    classification: str
    disposition: Disposition
    source_occ: Optional[Occurrence] = None
    reference_occ: Optional[Occurrence] = None
    fired_difference_classes: tuple[str, ...] = ()
    candidate_payload: Optional[str] = None
    reference_payload: Optional[str] = None


@dataclass(frozen=True, slots=True)
class UniverseAccount:
    """The TOTAL account: every unit with exactly one disposition + the two enumeration receipts."""

    units: tuple[UnitRecord, ...]
    source_occurrences: tuple[Occurrence, ...]
    reference_occurrences: tuple[Occurrence, ...]
    source_lowering_id: str
    reference_lowering_id: str

    @property
    def lawvm_census(self) -> dict[str, int]:
        """The lawvm-native HEADLINE census — counts keyed by :func:`census_key` (precise reasons)."""
        out: dict[str, int] = {}
        for u in self.units:
            k = census_key(u.disposition)
            out[k] = out.get(k, 0) + 1
        return out


def _group_by_key(
    occurrences: Sequence[Occurrence],
) -> tuple[dict[str, Occurrence], list[tuple[Occurrence, UnresolvedReason]]]:
    """Split one side into (representative-per-key, duplicate occurrences + typed reason).

    A key whose occurrences carry >1 DISTINCT action is a within-side contradiction: it gets NO
    representative and EVERY occurrence becomes a duplicate unit
    (``WITHIN_SOURCE_CONTRADICTION``) — never a silent first-wins of one colliding op. A key with
    several same-action occurrences keeps the FIRST as representative; the rest are duplicate
    units (``OWNERSHIP_CONFLICT`` — two occurrences claim the same locus). Order-invariant on the
    action SET (the classification does not depend on reading order).
    """
    by_key: dict[str, list[Occurrence]] = {}
    for occ in occurrences:
        by_key.setdefault(occ.match_key, []).append(occ)
    reps: dict[str, Occurrence] = {}
    dups: list[tuple[Occurrence, UnresolvedReason]] = []
    for _key, occs in by_key.items():
        if len({o.action for o in occs}) > 1:
            for o in occs:
                dups.append((o, UnresolvedReason.WITHIN_SOURCE_CONTRADICTION))
        else:
            reps[occs[0].match_key] = occs[0]
            for o in occs[1:]:
                dups.append((o, UnresolvedReason.OWNERSHIP_CONFLICT))
    return reps, dups


def assess_universe(
    source: Sequence[Occurrence],
    reference: Sequence[Occurrence],
    *,
    resolve_matched: Callable[[Occurrence, Occurrence], MatchedOutcome],
    source_lowering_id: str,
    reference_lowering_id: str,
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
    """
    source_reps, source_dups = _group_by_key(source)
    reference_reps, reference_dups = _group_by_key(reference)

    units: list[UnitRecord] = []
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

    for occ, reason in (*source_dups, *reference_dups):
        units.append(
            UnitRecord(
                unit_id=f"dup:{occ.side}:{occ.local_id}",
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
    )


# --------------------------------------------------------------------------- #
# The wire emitter (18 fields) + a LOCAL structural check.                     #
# --------------------------------------------------------------------------- #


def _codepoints(text: str) -> list[int]:
    return [ord(c) for c in text]


def _claim_row(claim_ref: str, unit_id: str, content: str) -> dict[str, object]:
    """A CODEPOINT_SEQUENCE claim over a unit's op-body content (a document-general reading claim)."""
    return {
        "claim_ref": claim_ref,
        "claim_kind": "codepoint_sequence",
        "value": {"kind": "codepoint_sequence", "codepoints": _codepoints(content)},
        "subject_dimension": _DIMENSION_UNICODE_CODEPOINTS,
        "subject_locus": unit_id,
        "grounding": [],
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
) -> Mapping[str, object]:
    "\n    Every field is populated FAITHFULLY to the schema the downstream assessment consumer reconstructs, or HONESTLY\n    MINIMAL where lawvm cannot yet produce a value (``audit_facts`` empty pre-#22; no\n    ``corroborated`` cell; ``view_requirements`` empty — the producer imposes no consumer view;\n    ``alignment_evidence`` empty — op-key alignment is implicit in the shared match key). The two\n    dependency signatures carry ENGINE_LINEAGE components (the only axis the downstream assessment consumer's\n    reference-independence predicate compares); source vs reference are disjoint, so a matched\n    byte-identical cell mints a real ReferenceExact.\n    "
    unit_universe: list[dict[str, object]] = []
    candidate_claims: list[dict[str, object]] = []
    reference_claims: list[dict[str, object]] = []
    comparison_evidence: list[dict[str, object]] = []
    disposition_ledger: list[dict[str, object]] = []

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
        if isinstance(disp, ReferenceExact):
            cand_ref = f"cand:{u.unit_id}"
            ref_ref = f"ref:{u.unit_id}"
            ev_ref = f"ev:{u.unit_id}"
            candidate_claims.append(
                _claim_row(cand_ref, u.unit_id, u.candidate_payload or (u.source_occ.raw_ref if u.source_occ else u.unit_id))
            )
            reference_claims.append(
                _claim_row(ref_ref, u.unit_id, u.reference_payload or (u.reference_occ.raw_ref if u.reference_occ else u.unit_id))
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
        else:  # pragma: no cover - v1 emits no Corroborated cell (mission cold-start rule)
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

    bundle: dict[str, object] = {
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
        "view_requirements": [],
    }
    return bundle


def _enumeration_receipts(account: UniverseAccount) -> list[dict[str, object]]:
    """One replayable receipt per side: the lowering id + the ORDERED occurrence enumeration.

    Makes the enumeration replayable (the downstream assessment consumer can only close the universe the producer
    declares; a receipt records EXACTLY the ordered occurrences the producer enumerated on each
    side, so a re-run is checkable and an omission is visible).
    """
    def _side(occs: tuple[Occurrence, ...], lowering_id: str, name: str) -> dict[str, object]:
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


def _coverage_receipts(account: UniverseAccount) -> list[dict[str, object]]:
    """A single totality receipt: the class tally proving every occurrence reached one unit."""
    by_class: dict[str, int] = {}
    for u in account.units:
        by_class[u.classification] = by_class.get(u.classification, 0) + 1
    return [
        {
            "receipt_kind": "universe_totality",
            "unit_count": len(account.units),
            "source_occurrence_count": len(account.source_occurrences),
            "reference_occurrence_count": len(account.reference_occurrences),
            "units_by_classification": dict(sorted(by_class.items())),
        }
    ]


def _derive_census(ledger: Sequence[Mapping[str, object]]) -> dict[str, object]:
    ''
    by_class: dict[str, int] = {}
    by_reason: dict[str, int] = {}
    for row in ledger:
        disp = cast(Mapping[str, object], row["disposition"])
        variant = str(disp["variant"])
        by_class[variant] = by_class.get(variant, 0) + 1
        if variant == "unresolved":
            reason = str(disp["reason"])
            by_reason[reason] = by_reason.get(reason, 0) + 1
    return {"by_class": by_class, "by_reason": by_reason}


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #


class AssessmentBundleShapeError(ValueError):
    """A locally-detected structural non-conformance of an emitted bundle (fail-closed)."""


def canonical_json(bundle: Mapping[str, object]) -> str:
    """Deterministic canonical JSON (sorted keys, UTF-8, compact) — byte-stable across runs."""
    return json.dumps(bundle, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def structural_check(bundle: Mapping[str, object]) -> None:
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
    sig_refs = {_req_str(s, "signature_ref", "dependency_signatures") for s in _rows(bundle, "dependency_signatures")}
    cand_refs = {_req_str(c, "claim_ref", "candidate_claims") for c in _rows(bundle, "candidate_claims")}
    ref_refs = {_req_str(c, "claim_ref", "reference_claims") for c in _rows(bundle, "reference_claims")}
    ev_rows = _rows(bundle, "comparison_evidence")
    ev_refs = {_req_str(e, "evidence_ref", "comparison_evidence") for e in ev_rows}

    for e in ev_rows:
        if _req_str(e, "candidate_claim_ref", "comparison_evidence") not in cand_refs:
            raise AssessmentBundleShapeError("comparison_evidence.candidate_claim_ref does not resolve")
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
        if not isinstance(disp_raw, Mapping):
            raise AssessmentBundleShapeError("ledger row missing disposition object")
        disp = cast(Mapping[str, object], disp_raw)
        variant = disp.get("variant")
        if variant == "reference_exact":
            if _req_str(disp, "reference_claim_ref", "disposition") not in ref_refs:
                raise AssessmentBundleShapeError("reference_exact.reference_claim_ref does not resolve")
            if _req_str(disp, "equivalence_spec_ref", "disposition") not in spec_refs:
                raise AssessmentBundleShapeError("reference_exact.equivalence_spec_ref does not resolve")
            ev_cited = disp.get("comparison_evidence_refs")
            if not isinstance(ev_cited, list) or not ev_cited:
                raise AssessmentBundleShapeError("reference_exact must cite >=1 comparison evidence")
            for r in ev_cited:
                if r not in ev_refs:
                    raise AssessmentBundleShapeError("reference_exact.comparison_evidence_ref does not resolve")
            for k in ("candidate_dependency_signature_ref", "reference_dependency_signature_ref"):
                if _req_str(disp, k, "disposition") not in sig_refs:
                    raise AssessmentBundleShapeError(f"reference_exact.{k} does not resolve")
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
    if not isinstance(declared_raw, Mapping):
        raise AssessmentBundleShapeError("disposition_census must be a JSON object")
    declared = cast(Mapping[str, object], declared_raw)
    rederived = _derive_census(_rows(bundle, "disposition_ledger"))
    if dict(cast(Mapping[str, int], declared.get("by_class", {}))) != rederived["by_class"] or dict(
        cast(Mapping[str, int], declared.get("by_reason", {}))
    ) != rederived["by_reason"]:
        raise AssessmentBundleShapeError(
            "declared disposition_census disagrees with the census re-derived from the ledger"
        )


def _rows(bundle: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    value = bundle[name]
    if not isinstance(value, list):
        raise AssessmentBundleShapeError(f"field {name!r} must be an array")
    out: list[Mapping[str, object]] = []
    for i, row in enumerate(value):
        if not isinstance(row, Mapping):
            raise AssessmentBundleShapeError(f"{name}[{i}] must be an object")
        out.append(cast(Mapping[str, object], row))
    return out


def _req_str(row: Mapping[str, object], key: str, ctx: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise AssessmentBundleShapeError(f"{ctx}: field {key!r} must be a non-empty string")
    return value
