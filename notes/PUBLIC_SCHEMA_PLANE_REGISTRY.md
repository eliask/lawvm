# Public schema plane and authority registry

> **Status (2026-07-15):** Normative target design; name-only registry is transitional.
> This resolves `LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md` G-PROJ-01..10 at the
> architecture level.

## 1. Problem

A public schema id proves only that consumers may encounter a shape. It does not say what kind of
truth the shape carries, where it derives from, whether it can authorize replay, how complete it is,
or whether it can be rebuilt. Without those facts, a projection or overlay can be mistaken for
legal state simply because it is durable and machine-readable.

Every public schema root therefore needs a machine-readable descriptor. The descriptor is part of
the release contract; it is not documentation attached after serialization.

## 2. `PublicSchemaDescriptor`

Required fields:

```text
schema_id
schema_version
object_kind
owning_plane
producer_phase
producer_waist
canonical_source_roots
authority_semantics
coverage_semantics
rebuild_semantics
consumer_import_policy
compatibility_policy
sensitivity_policy
determinism_profile
owner
status
```

### 2.1 Owning plane

Exactly one of:

- `source`
- `surface`
- `legal_state`
- `evidence`
- `projection`
- `overlay`

A schema cannot be “evidence and legal state.” An envelope may contain separately typed rooted
members from several planes, but each member schema has one owner and crossings are explicit.

### 2.2 Authority semantics

Closed values:

- `never_replay_authority`
- `authorization_assessment_only`
- `execution_permit`
- `legal_state_value`
- `legal_state_transition`

Only the dedicated execution-permit schema may use `execution_permit`. A legal-state value or
transition carries already-authorized state; it does not itself grant future authority. Evidence,
projection, surface, source, and overlay schemas use `never_replay_authority` unless the schema is
the non-granting assessment type.

`effect_execution_authorization` booleans in legacy/report rows do not override the descriptor. Consumers branch
only on the typed permit contract.

### 2.3 Canonical source roots

The descriptor names the root types from which instances derive, for example:

- source manifestation/bundle root;
- candidate/promotion dossier root;
- legal-state checkpoint/certificate root;
- evidence ledger root;
- projection input dossier root;
- overlay provider assertion root.

An instance carries the exact root values. “Generated from the database” or a filename is not a
source-root declaration.

### 2.4 Coverage semantics

The descriptor states the accounting population and required coverage fields. An instance exposes:

- declared universe/population identity;
- accepted/benign/residual/violation/omitted counts;
- completeness status and missing population;
- scope/time/source horizon;
- authority regime.

A schema that cannot express its denominator cannot make completeness claims.

### 2.5 Rebuild semantics

Closed values:

- `canonical_not_rebuildable` — source bytes or committed legal/evidence state;
- `pure_rebuild_from_roots` — deterministic projection;
- `provider_rebuild_from_pinned_inputs` — overlay requiring an external pinned provider;
- `historical_snapshot_only` — retained snapshot whose producer cannot be rerun;
- `manual_rebuild_protocol` — governed external/human process.

Projection schemas must be `pure_rebuild_from_roots`. Overlay schemas must declare provider or
manual rebuild behavior. A projection that cannot be rebuilt is misclassified or incomplete.

### 2.6 Consumer import policy

Closed values:

- `canonical_input`
- `checker_input`
- `read_model_only`
- `overlay_only`
- `external_review_only`
- `deprecated_no_new_consumers`

A read model may be queried, displayed, or joined to canonical ids. It may not be re-imported into
legal-state compilation. Overlay-only data may enter promotion assessment as cited evidence, never
as an implicit canonical input.

### 2.7 Compatibility policy

Each version declares:

- backward/forward readability expectations;
- canonicalization and hash stability;
- additive field rules;
- unknown-field policy;
- migration/crosswalk requirements;
- retirement and last-supported version.

Load-bearing unknown fields are rejected. Permissive unknown display metadata is allowed only when
the schema marks a namespaced extension location as non-semantic.

## 3. Schema boundary laws

1. **One plane per schema.** Mixed envelopes contain separately rooted typed members.
2. **Authority never inferred.** File location, signature, official source, high confidence, or
   schema name cannot promote authority.
3. **Projection deletion invariance.** Deleting every projection store leaves source/evidence/legal
   state unchanged; rebuilding reproduces equivalent bytes or declared canonical objects.
4. **Overlay substitution invariance.** Removing/changing an unpromoted overlay changes only overlay
   and dependent candidate/evidence views, never deterministic legal state.
5. **No semantic round-trip through a lossy schema.** A later phase cannot rederive canonical facts
   from a projection or display annotation.
6. **Coverage travels with value.** A serialized value without its required coverage fields is
   invalid, not “complete by default.”
7. **Schema registration precedes emission.** Production cannot emit a new public root before its
   descriptor and trip-proof land.
8. **Consumers declare accepted descriptors.** A consumer cannot accept arbitrary `lawvm.*.vN`
   rows and branch on dynamic fields.

## 4. Descriptor instances for the new HE schemas

### 4.1 `lawvm.fi_he_operation_claim_overlay.v1`

```text
object_kind: operation_equality_claim_overlay
owning_plane: overlay
producer_phase: adjudicate
producer_waist: overlay
canonical_source_roots: HE assessment account + independent-lowering lineage commitments
authority_semantics: never_replay_authority
coverage_semantics: claim_count equals native ReferenceExact population for one HE
rebuild_semantics: pure_rebuild_from_roots
consumer_import_policy: overlay_only
compatibility_policy: v1 strict load-bearing fields; additive display fields only by version rule
sensitivity_policy: no payload text; materiality/equivalence commitments only
determinism_profile: canonical JSON, sorted keys, content-addressed claims
owner: finland HE evidence frontend
status: active
```

Its fixed `effect_execution_authorization=false` is defense in depth. The overlay-plane descriptor is the
controlling interpretation.

### 4.2 `lawvm.fi_he_source_authorization_report.v1`

```text
object_kind: official_source_use_authorization_report
owning_plane: evidence
producer_phase: adjudicate
producer_waist: certificate/evidence report
canonical_source_roots: source projection + authored trust policy + recomputed manifestation
authority_semantics: authorization_assessment_only
coverage_semantics: one requested source-use assessment with all validation failures conserved
rebuild_semantics: pure_rebuild_from_roots
consumer_import_policy: read_model_only
compatibility_policy: reject unknown load-bearing fields and unsupported policy/schema versions
sensitivity_policy: source identities/digests; no legal payload required
determinism_profile: pinned trust and manifestation inputs
owner: finland official-HE source policy
status: active
```

“Authorization” here means authorization to use the manifestation as a declared source input. It is
not process-local execution admission and cannot authorize legal-state mutation.

## 5. Certificate and projection relationship

The certificate is a rooted dossier envelope, not a license for embedded schemas to change plane.
Projection roots commit to read models; evidence roots commit to findings/claims; transition/state
roots commit to legal-state derivation. A checker verifies each member under its descriptor and
rejects cross-plane substitution even when hashes are well-formed.

Public viewers and APIs return descriptor id/version with each object or envelope member. Consumers
can therefore distinguish:

- checked legal-state value;
- non-granting evidence assessment;
- reproducible projection;
- external overlay;
- uncheckable/missing artifact.

## 6. Registry and CI migration

The current naming-hygiene list becomes one field of a richer registry:

1. add typed `PublicSchemaDescriptor` and a deterministic registry module/data file;
2. seed every existing public schema with at least plane, authority, rebuild, and import policy;
3. mark genuinely unknown legacy semantics `deprecated_no_new_consumers`, not guessed;
4. update naming ratchet to require exactly one descriptor per discovered schema id;
5. add trip-proofs for missing descriptor, duplicate owner, illegal plane/authority combination,
   projection without rebuild root, overlay with execution authority, and unknown load-bearing fields;
6. make emitters cite their descriptor and required root/coverage fields;
7. make public consumers declare accepted schemas and import policies;
8. ratchet unclassified legacy schemas to zero.

This is primarily registry and boundary work. It must not trigger a rewrite of every serializer in
one patch; migrate by schema family while blocking new unclassified roots immediately.

## 7. Required proof matrix

- projection store deletion/rebuild leaves canonical state roots unchanged;
- overlay removal leaves deterministic state unchanged;
- projection row substituted for legal-state/checker input is rejected;
- evidence authorization assessment substituted for legal-state validation/admission input is rejected;
- same JSON shape under the wrong schema/plane is rejected;
- missing or mismatched source root invalidates the instance;
- coverage count/population mismatch invalidates completeness claims;
- unknown load-bearing field is rejected with concrete schema-upgrade diagnostic;
- additive namespaced display metadata cannot affect canonical hash/control flow;
- version migration emits total crosswalk where identities or joins change;
- every production emitter and consumer is reachable in a guard-liveness test.

## 8. Questions resolved and remaining work

Resolved:

- schema existence, plane, authority, coverage, rebuild, import, and compatibility are one
  registration decision;
- projections are pure rebuildable read models;
- overlays are substitutable non-authoritative enrichments unless explicitly promoted through the
  separate promotion chain;
- evidence assessments and legal-state values cannot masquerade as phase-local admission results;
- the two new HE schema semantics are explicitly classified.

Remaining proof work:

- machine descriptor type/registry and initial census;
- legacy schema classification without inventing unknown semantics;
- emitter/consumer enforcement and trip-proofs;
- certificate checker enforcement of plane-specific roots;
- public compatibility/version migration tooling.

## 9. 2026-08-11 owner-frontier audit

The existing implementation has a typed descriptor/registry and a live
projection consumer, but it does not yet have an owner-ratified public schema
registry or a versioned consumer crosswalk.  The descriptor owner is
`src/lawvm/core/public_claim_surface.py::PublicSchemaDescriptor` and the
deterministic registry is `PublicSchemaRegistry`; both are explicitly
non-authorizing.  Their current fields bind plane/authority, coverage,
rebuild/import policy, compatibility, consumers, and roots, but they do not
claim owner ratification or schema freeze.

The narrow read-only audit
`qualify_public_schema_projection` binds a real
`PublicClaimProjection` schema context, accepts a caller-supplied
`PublicSchemaConsumerCrosswalk` and a root from the existing projection
rebuild path, and retains typed blockers for missing owner ratification,
missing/mismatched crosswalks, missing rebuild evidence, or root mismatch.
It always reports `schema_freeze=False`, `authorizes_mutation=False`, and
`replay_authorized=False`; a descriptor root, projection root, rebuild root, or
claim evaluator verdict is not promoted into authority.

Guard-liveness evidence is in
`tests/test_public_claim_integration.py::test_real_projection_consumer_retains_schema_owner_frontier`
and
`::test_crosswalk_is_checked_but_does_not_ratify_schema` (8 tests in the
focused integration file pass; focused Ruff and Ty checks pass).  The first
test exercises the actual projection and rebuild path and retains
`SCHEMA_OWNER_RATIFICATION_MISSING` plus
`SCHEMA_CONSUMER_CROSSWALK_MISSING`; the second proves that supplying a
crosswalk and matching rebuild root still leaves the owner frontier blocked.
This is qualification evidence only, not an owner decision and not a public
schema freeze.  The remaining work is an owner decision, a total versioned
crosswalk, and independent consumer/rebuild evidence before any freeze.
