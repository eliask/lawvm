# LawVM operation-claim overlay — design proposal 

Status: IMPLEMENTED (2026-07-15). This note defines the LawVM-OWNED durable
disposition that carries the FULL operation tuple LawVM already proves internally, kept STRICTLY
SEPARATE from — and never merged into — the downstream assessment consumer wire claim. It is built in
`src/lawvm/finland/he_operation_claim_overlay.py` and emitted separately with
`lawvm fi-he-assessment-bundle --overlay-out`.

## 1. The gap this closes (verified, Sol ruling 2026-07-15)

Two facts are both true today, and they disagree about what the 44 HE `REFERENCE_EXACT` cells
assert:

- INTERNAL (LawVM): `finland/he_independent_lowering.py::independent_promotion` mints a
  `ReferenceExact` ONLY after proving the WHOLE operation tuple `(action, target, payload)` equal
  across two lineage-disjoint lowerings, under the strict empty-fold quotient. The op action and the
  structural target are load-bearing inputs to that promotion.
- WIRE (the downstream assessment consumer seam, `finland/assessment_bundle_wire.py`): the emitter DISCARDS action + target and
  publishes each cell as a payload-text-only `codepoint_sequence` claim, `claim_family =
  declared_pdf_unicode_mapping`, `dimension = unicode_codepoints`. So a wire `reference_exact`
  certifies ONLY declared-PDF-mapping (/ToUnicode) op-body byte-equality at the matched locus. It
  does not certify visible-PDF codepoints (K-22A), and it does not carry the operation tuple.

The wire projection is VALID but QUALIFIED, and it is now LOCKED against drift by two ratchets
(`tests/test_wire_projection_declared_mapping_lock.py`,
`tests/test_notes_wire_rx_language_ratchet.py`). What is MISSING is a durable, first-class home for
the operation-level assurance LawVM actually computed. Today that assurance exists only transiently
inside the promotion call and is summarized (as a count) in the native account census; it is not a
persisted, replayable, self-describing disposition. This proposal gives it one — WITHOUT touching the
wire and WITHOUT putting legal-operation semantics into the downstream assessment consumer core.

## 2. Design constraints (non-negotiable)

1. LAWVM-OWNED. The overlay lives entirely in LawVM (`finland/` + `core/source_document/`). No
   the downstream assessment consumer import; the downstream assessment consumer core learns nothing about legal-operation semantics. The firewall
   (`tests/test_core_firewall_*`, `tests/test_determinism_firewall.py`) stays green.
2. DOES NOT WEAKEN OR DUPLICATE the wire claim. The declared-mapping wire cell remains the sole
   cross-repo artifact; the overlay is a PARALLEL, LawVM-internal record. It never re-emits, mutates,
   or re-grades the wire bundle, and it is not sent across the seam.
3. MAKES EXPLICIT what the internal promotion already establishes — no NEW proof obligation, no new
   equivalence machinery. The overlay is a faithful SERIALIZATION of the promotion's own verdict
   (reuse `independent_equivalence_id`, `text_equivalence`, `LoweringLineage`), not a second
   adjudication.
4. RELATES TO, NEVER UPGRADES, the declared-mapping wire cell and K-22A. The overlay is a strictly
   STRONGER-SCOPED internal claim; it MUST NOT be read as elevating the wire cell, and it inherits
   the SAME visible-PDF caveat (K-22A) as the wire — it reads the declared /ToUnicode mapping, so it
   is silent on the visibly-painted glyph.

## 3. The durable claim shape

A frozen frontend-owned dataclass in `finland/he_operation_claim_overlay.py`, named
`OperationReferenceExact`, sits beside the jurisdiction-neutral documentary disposition; it does
not extend or replace the `Disposition` union:

```
@dataclass(frozen=True, slots=True)
class OperationReferenceExact:
    # WHAT is certified: the full operation tuple, verbatim as promoted.
    action: str                     # e.g. "replace" | "insert"
    target: str                     # the resolved structural address (whole-section legal_address)
    payload_present: bool           # True for a body-carrying op; the body TEXT is NOT stored here
    payload_equivalence_id: str     # independent_equivalence_id(...) the payload equality holds under
    # WHY it is reliance-grade: the two disjoint lineages the tuple equality rests on.
    source_lineage_id: str          # SOURCE_SHARED_PARSER_LINEAGE class-set fingerprint
    reference_lineage_id: str       # INDEPENDENT_AKN_LINEAGE class-set fingerprint
    # MATERIALITY: the EXPLICIT LawVM equivalence the tuple is declared equal under.
    operation_materiality_id: str   # a DECLARED operation-level equivalence id (see §4)
    # PROVENANCE / relation to the wire (never a pointer the downstream assessment consumer consumes):
    reference_id: str               # "<statute_id>/<section_label>" (same key the wire cell used)
    wire_projection: str            # "declared_pdf_unicode_mapping" (the strictly-weaker wire claim)
    visible_pdf_caveat: str         # "K-22A: declared /ToUnicode mapping, not visible glyph"
```

Key properties:

- The op-body TEXT is not stored (loci + hashes discipline — matches the census's no-payload-text
  rule). Payload equality is referenced by its `payload_equivalence_id`, not by carrying the bytes.
- `wire_projection` + `visible_pdf_caveat` are DECLARED, so the overlay is self-describing about
  exactly how it relates to (and does not upgrade) the wire cell and K-22A.
- It is minted ONLY from a successful `independent_promotion` (§5), so it cannot assert more than the
  promotion proved.

## 4. The EXPLICIT LawVM materiality equivalence

The overlay carries an `operation_materiality_id` naming the DECLARED operation-level equivalence the
tuple is asserted equal under — the LawVM-owned analogue of the wire's strict byte-identity spec
(which the wire does NOT lift to the tuple), raised here to the operation level. The implementation
prefixes the successful independent-promotion equivalence id; that existing id already composes the
independent operation-equality relation and the empty non-masking prose fold set:

```
operation_materiality_id =
    "lawvm.operation_tuple_equality.v1|" + successful_reference_exact.equivalence_id
```

Materiality declared EXPLICITLY:

- ACTION: exact (unequal actions are `INDEPENDENT_APPLY_DISAGREEMENT`, never folded).
- TARGET: exact on the whole-section legal address (the promotion addresses whole sections).
- PAYLOAD: byte-identical under the CURRENT non-masking fold set (empty), i.e. no fold may fire; a
  masking-risk fold escalates to `EQUIVALENCE_MASKING_RISK` and mints NO overlay. This is the same
  materiality the promotion already gates on — the overlay only NAMES it durably.

This id is DISTINCT from the wire's `spec:strict_byte_identity` (which is scoped to the payload
codepoints only). Giving the operation-level equivalence its own content-addressed id is what keeps
the two claims from being conflated.

## 5. How it is produced (no new adjudication)

`independent_promotion` returns `ReferenceExact | Unresolved`. After the total universe account
retains that verdict, `operation_overlays(account.units)` projects the successful unit's same source
occurrence, target, action, equivalence id, and fixed lowering lineages. It performs no re-read and
no re-comparison. On every non-success arm, NO overlay is minted (fail-closed): the overlay set is a subset
of the native-account `reference_exact` set (61 in the frozen cohort), and each overlay is exactly one
promoted tuple. The 17 that fail CLOSED on the wire (missing/unequal submitted values or a
non-disjoint lineage under the wire's own re-check) STILL carry an overlay if the internal promotion
succeeded — because the overlay records the INTERNAL verdict, which is the point. (That divergence
count, native 61 vs wire 44, is exactly the operation-level assurance the wire cannot express and the
overlay makes durable.)

## 6. Where it is persisted

A LawVM-owned sidecar, NOT the wire bundle. `operation_claims` is carried on the per-HE
census/report object the runner already builds (`tools/fi_he_op_census.py` /
`tools/fi_he_assessment_bundle.py`), serialized to its own canonical-JSON file
(`he_<n>_<year>_operation_overlay.json`) alongside — never inside — the assessment bundle. No
cross-repo publish path exists in this checkout to read it (that lane was removed with the downstream assessment consumer bridge). This keeps the seam byte-for-byte unchanged and guarantees the overlay is not
mistaken for a wire artifact.

## 7. Relation to the wire cell and K-22A (explicit)

- STRENGTH: `OperationReferenceExact` is STRICTLY STRONGER-SCOPED than the wire cell (it adds action
  + target). It NEVER upgrades the wire cell — the wire cell remains declared-mapping payload
  equality, full stop.
- DIRECTION: overlay ⇒ wire-cell-eligibility is NOT implied and NOT asserted; the wire cell has its
  OWN independent fail-closed gate (`build_assessment_bundle`). The overlay does not gate, feed, or
  relax that.
- K-22A: the overlay reads the declared /ToUnicode mapping, identical to the wire; it makes NO
  visible-PDF codepoint claim and is silent on the visibly-painted glyph. `visible_pdf_caveat`
  records this so the overlay cannot be misread as a visible-witness claim. Closing K-22A remains
  separate, unowned by this proposal.

## 8. Ratchets carried by the build

- A firewall assertion that the overlay type + its producer live in LawVM only and are never imported
  by, or serialized into, the downstream assessment consumer wire bundle.
- A subset invariant: `{overlay cells} ⊆ {native reference_exact cells}` and every overlay's
  `payload_equivalence_id` equals the promotion's `independent_equivalence_id` for that locus.
- A no-payload-text assertion (the overlay stores loci + equivalence ids + hashes, never HE body
  text), mirroring the census discipline.
- A projection-separation assertion: the overlay's `operation_materiality_id` is NOT
  `spec:strict_byte_identity`, and no wire cell ever carries an action/target (already locked by
  `test_wire_projection_declared_mapping_lock.py`).

## 9. Explicitly out of scope

- No change to the 44 wire RX, the census counts (N=1228 / R=44), or the downstream assessment consumer seam.
- No Corroborated / caller-risk authority in LawVM core (`test_no_local_corroboration_authority`
  stays green).
- No visible-PDF (K-22A) resolution.
- No execution authorization: `effect_execution_authorization` is fixed false and construction rejects an attempt
  to relabel a claim true.

## 10. Corpus verification

The real frozen 109-HE slow census passed on 2026-07-15: N=1228, native operation-level RX=61,
durable operation overlays=61, wire RX=44. The two-HE production emit regression also writes the
sidecars separately and verifies their aggregate count. Synthetic and CLI tests prove no HE payload
text enters a sidecar, no operation claims enter the wire, and a claim cannot be relabelled as replay
authority.
