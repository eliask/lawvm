# STORE0 — semantic stream boundary and storage requirements ADR

**Status:** documentation decision and bounded storage mechanics landed after
the consumer review (`e0bfb841c`); domain adoption, migration, and any public
or authority use remain conditional and are not authorized by this ADR.

**Scope:** inventory the existing persistence surfaces and define the smallest
future storage-neutral contract for source and claim lifecycle streams. The
bounded backend adds only opaque immutable-object and per-stream append/CAS
evidence mechanics. It does not migrate existing data, change a domain schema,
or grant any replay, selection, identity, correction, reliance, authority, or
finality meaning.

## Decision in brief

Keep three storage families separate:

1. **Immutable rebuildable artifacts** — the existing
   `lawvm.core.stage_artifact_store` owns content-addressed stage payloads and
   complete six-plane roots. It may be reused for deterministic computation,
   but it is not a semantic event log and cannot own lifecycle heads.
2. **Semantic lifecycle streams** — a future small append-only substrate may
   own only opaque, typed records, stream linkage, hashes, generations, and
   compare-and-swap publication. The source-history and public-claim owners
   retain all domain meaning and derive current views themselves.
3. **Performance and operational caches** — performance manifests, stage/CAS
   reuse, corpus/run caches, and SQLite/report exports remain evidence or
   derived products. They must never be used as semantic stream history or as
   an authority shortcut.

No generic semantic stream implementation is authorized until two real
semantic lifecycle consumers (one source and one claim), their codecs, and this
ADR receive fresh review. In particular, do not retrofit
`LocalStageArtifactStore` into an event store merely because it already has
locking and atomic publication.

## Existing inventory

| Surface | Current responsibility | Keep / boundary | Open requirement |
| --- | --- | --- | --- |
| `src/lawvm/core/stage_artifact_store.py` | Content-addressed immutable stage artifacts, payload codec, six-plane roots, same-key determinism, atomic file publication, runtime revalidation | Keep as rebuildable computation cache; no semantic event status, currentness, or authority | Document any future adapter rather than adding stream semantics here |
| `src/lawvm/core/manual_claims/storage.py` | Immutable manual-claim objects, append-only claim events, regenerable current/by-kind projections, load-time hash checks | Existing claim-domain store remains the claim owner; its event payload has claim meaning and is not a generic kernel stream | A future PC lifecycle consumer must state whether it can use a storage-neutral append primitive without changing this contract |
| `src/lawvm/core/provenance_graph_storage.py` | Content-addressed graph nodes/edges/assertions/attestations/builds/snapshots with idempotent writes and hash verification | Keep as provenance graph storage; graph semantics remain in the graph owner | Do not treat graph snapshots as source/claim lifecycle heads |
| `src/lawvm/finland/consolidated_store.py`, `transparent_store.py`, `archive_store.py` | Cached source manifestations, PIT selection, archive access, and refresh policy | Source acquisition/history owners decide source facts; cache entries are not correction/currentness truth | A real source-history lifecycle consumer and immutable before/after event codec are still required |
| `src/lawvm/finland/he_payload_verdict_store.py` | Content-addressed cached payload/adjudication verdicts | Keep as an overlay/evidence cache; no semantic claim or authority promotion | Do not merge its verdict cache with a claim lifecycle stream |
| `src/lawvm/api/service.py` (`LocalService.state` / `ProvisionStateRuntime`) | Read-only `lawvm.provision_state.v1` state projection from the provision-state runtime seam | Separate state/oracle read surface; it does not append semantic events or decide source currentness/claims | Producer is the provision-state/corpus compile seam; no independently committed expected digest is claimed by the API |
| `src/lawvm/api/service.py` (`_TransitionGraphReader` / `LocalService`) | Read-only API projections over `transition-graph.v1/v2` and `statute-family-graph.v1/v2` SQLite artifacts: timeline, effects, events, family/regime summaries | Derived read surface; it never appends semantic events or decides source/currentness/claims | Producers are `tools/export_transition_graph.py`, `tools/export_statute_family.py`, and `tools/export_viewer_corpus.py`; current family output is v2 with derivation ledgers, while v1 remains a common-field read-only compatibility lane; schema/meta/shape are validated and a file digest is reported, but no independently committed expected hash is compared at this API boundary |
| `src/lawvm/tools/export_viewer_corpus.py` and its transition/family exporters | Produces namespaced SQLite transition/family artifacts plus manifests and failure/residual rows | Rebuildable projection/export product; not a semantic stream head | Validate schema/meta/shape and report artifact digests; reject missing/incomplete family components rather than silently bundling a partial family |
| `src/lawvm/tools/ee_publication_db.py` | Offline Estonia publication/report DB (`meta`, `pairs`, `divergences`, `text_blobs`) | Regenerable audit/report artifact; no source-history or claim-lifecycle authority | Rebuild from the typed publication inputs and retain database/schema/hash diagnostics |
| `src/lawvm/finland/transparent_store.py` | Cached Finlex/PIT source manifestations and refresh/listing metadata | Source acquisition/cache surface; not a semantic correction/currentness stream | Source policy owns freshness/currentness; cached bytes remain rebuildable inputs and must retain availability/failure diagnostics |
| `src/lawvm/tools/fi_pipeline_gold_batch.py` + `src/lawvm/core/pipeline_capture.py` | `.cache/pipeline_gold.db` capture cache for bounded FI batch evidence; absence/empty/error is a typed availability result | Evidence/test cache only; never a source or claim stream and never a replay permit | Capture rows need explicit producer/schema roots and a bounded rebuild/eviction policy |
| `src/lawvm/core/performance_manifest.py`, `stage_artifact_store.py`, and cache accounts | Exact implementation/input/evidence/policy/profile/dependency roots for measurements and reuse | Separate performance identity from legal/semantic identity | Any new cache needs bounded lifetime, invalidation, and value/evidence parity |

The inventory is intentionally conservative: a row's “owner” names the
component that produces or interprets that artifact, not a legal authority
source. API digests are reported evidence unless an independent expected hash
is committed; a generic store may not infer a verdict from any row.

## Proposed storage-neutral contract

The future substrate, if approved, should expose only typed infrastructure
operations equivalent to these concepts:

- `put_object(schema_id, object_id, canonical_bytes)` — immutable content
  object; writing the same bytes twice is idempotent, while a digest collision
  or schema mismatch is a hard error;
- `read_object(schema_id, object_id)` — recompute and verify the object hash;
- `read_head(stream_id)` — return `(head_hash, generation)` or an explicit
  empty-head value;
- `append(stream_id, expected_head, expected_generation, record_ref)` — one
  atomic compare-and-swap that links the new record to the exact prior head;
- `rebuild_projection(stream_id, target_generation)` — a caller-owned replay of
  typed records into a derived view, never a store-owned semantic decision.

The exact Python API, wire format, and backend remain undecided. The contract
must not expose a boolean `current`, `valid`, `official`, `selected`,
`authorized`, or `final` field that the substrate interprets. Domain payloads
are opaque to the substrate but not untyped at their owner boundary: each
consumer supplies a named schema/version and a strict codec.

### Required envelope fields

Every persisted record reference must commit:

- storage schema and domain payload schema/version;
- stream identifier and namespace;
- record hash and canonical byte length/digest;
- previous-head hash and expected generation;
- resulting generation and append timestamp/actor metadata as evidence;
- codec identifier and dependency/object references;
- an append-request identity/idempotency key when the caller needs retry-safe
  publication.

Read-time corruption/validation is **not** a persisted field. A read returns a
typed validation diagnostic (or a verified object) computed from the stored
schema, digest, length, and referenced objects; it must never carry a stale
serialized `valid` result.

The store owns linkage integrity only. A source owner decides whether a record
means a new manifestation, correction observation, or unresolved currentness.
A claim owner decides whether a lifecycle event is declaration, evaluation,
retraction, or supersession. Those meanings must remain typed domain events
outside the generic substrate.

## Integrity and concurrency requirements

The implementation gate is a testable protocol, not an in-memory lock claim:

1. **Request identity and idempotency:** an append request identity is a
   content-addressed tuple of stream, expected head/generation, record/object
   hash, schema, and caller idempotency key. Repeating the same request (including
   a retry after a lost response or a concurrent identical retry) returns the
   already-published result and creates no second logical record. Reusing one
   idempotency key for different content is a hard conflict.
2. **CAS conflict:** two distinct contenders with one expected head yield
   exactly one success; the loser receives a typed stale-head/generation
   rejection and may reread, but may not silently substitute a different
   semantic append. A same-key/different-record attempt is a hard content
   conflict, even if the expected head is still current.
3. **ABA protection:** a stream that returns to an equal-looking payload still
   has a distinct generation/head lineage; stale `(head, generation)` pairs
   cannot append.
4. **Reopen/rebuild:** close and reopen the store, verify every object, recover
   the exact head, and rebuild the caller's projection byte-for-byte.
5. **Corruption:** truncate, alter, duplicate, reorder, or replace an object or
   link row; reads fail closed with a distinct diagnostic and never skip the
   damaged record.
6. **Crash boundaries:** inject failure before object publication, after object
   publication but before link publication, during link publication, and after
   the CAS. A pre-CAS crash publishes no new head; an acknowledged CAS is
   recoverable and idempotent.
7. **Interleaving:** exercise concurrent appenders, reopen during append, stale
   readers, identical retries, and distinct contenders. The resulting head
   sequence is linearizable; identical retries resolve idempotently, while
   genuine losing contenders remain visible as typed conflicts.
8. **Reference closure:** a head cannot publish a record whose referenced
   immutable object is absent or fails its codec/hash check.

The chosen backend must state its durability boundary (filesystem `fsync`,
SQLite transaction, or another reviewed primitive). POSIX `flock`, an
`RLock`, or process-local state alone is not a durable CAS proof.

## Domain consumers and sequencing

### Bounded consumer gate (reviewed, still evidence-only)

The two real consumers that now make a future storage-neutral substrate worth
reviewing are deliberately different and remain domain-owned:

| Consumer | Owning codec/producer | What a future record would carry | Explicit nonclaim |
| --- | --- | --- | --- |
| SM1 New Zealand manifestation-history observations | `src/lawvm/new_zealand/source_history_adapter.py`, `NZSourceHistoryTransitionCodec` | One typed adjacent-version source transition, its manifestation/witness references, diff evidence, and residuals | no official correction, keeper-currentness, selected source, or replay authority |
| GB5 FI verification-run observations | `src/lawvm/finland/bench_run_manifest.py`, consumed passively by `src/lawvm/tools/bench.py` | Recomputed run identity components and a match/mismatch/missing binding with typed residuals | no validity/currentness/finality, release claim, replay authority, or mutation permit |

These are the STORE0 consumer gate, not a public-claim or institutional-
authority decision. The existing manual-claim store remains the owner of
manual claim semantics; GB5 is a verification-observation consumer, not a
second claim schema. Each codec already has a strict shape/integrity boundary
or a typed passive binding and must be reviewed independently before any
generic append implementation is started. The old “NZ + manual claims” wording
in earlier plans is superseded by this matrix.

### Source-history consumer (first required real consumer)

The source owner must provide a real bounded population before storage code is
started: exact source bytes/manifests, typed manifestation identities, source
locator/observation metadata, and residuals for unavailable or conflicting
history. SM1 supplies the bounded observation/codec surface, but it must still
be able to rebuild a historical view from its own event records without
deriving correction kind or currentness from a text diff.

The FI official-correction/currentness lane is currently externally blocked;
that blocker is not satisfied by adding a stream. Until an official/keeper
head owner exists, the source consumer must emit `not_computed` or
uncheckable residuals and cannot publish a positive currentness claim.

### Public-claim consumer (second required real consumer)

The claim lifecycle owner must first qualify one real historical claim and all
of its verdict branches, stale-dependency/retraction/supersession behavior,
and projection rebuild. It must keep historical evaluation separate from
current reliance and authority. A persisted claim row is not a permit and no
generic stream may import the authority/finality plane.

The existing manual-claim storage and provenance graph stores are evidence for
this design, not proof that a new generic public-claim stream is ready. GB5 is
not that stream and must not be relabelled as one. Do not create a second claim
schema or silently reinterpret existing manual-claim events.

### Performance/compiler consumers

Performance stage/corpus reuse may continue independently. Its identity must
retain implementation, input, evidence, policy, profile, dependency, and
environment roots; its cache hit/miss/rejection is not a semantic lifecycle
event. A performance cache may reference a semantic record by hash, but a
semantic stream must never depend on a cache hit or on an uncommitted worktree.

## Migration, reader, and deletion rules

- Existing stores remain readable under their current schema until a named
  migration reader proves byte/hash and projection parity.
- A new stream schema requires an explicit old→new record crosswalk, fixture
  population, corruption behavior, and rebuild comparison. Do not invalidate
  or rewrite old evidence merely to fit a generic envelope.
- Regenerable projections (current state, by-kind indexes, snapshots, reports)
  may be deleted and rebuilt only after their owner proves deterministic
  reconstruction from the authoritative domain objects/events.
- A future generic substrate must be deleted or narrowed if the two real
  consumers require incompatible ordering, transaction, codec, or retention
  semantics. Do not add an “extra metadata” escape hatch to force convergence.
- No implementation may import authority/finality modules or make a storage
  head a public claim, selected state, identity, correction, or currentness
  result.

## Review and stop triggers

Sol/human review is required before implementation. Stop and bank this ADR if:

- either real consumer is only a synthetic scaffold;
- the proposed API needs semantic fields in the generic envelope;
- transaction durability or crash recovery is hand-waved as a lock;
- source and claim lifecycle requirements cannot share one codec/ordering
  contract without semantic widening;
- a performance cache is being used to satisfy a semantic persistence gate;
- the design would require AF imports, public-schema changes, or authority
  terminology.

**Next admissible step:** prove storage-disabled/storage-enabled projection
parity for SM1 and GB5, then review old-schema migration readers, crash/CAS
receipts, and deterministic rebuild before any incumbent owner is replaced.
That review may reject or narrow the generic substrate if ordering or retention
needs diverge. No public claim, currentness result, or authority transition is
part of STORE0.
