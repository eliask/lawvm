> **Status (2026-08-20):** R8a requirements packet remains the boundary for a
> shared backend.  The manual-claim owner now has a domain-local deterministic
> storage codec for its persisted consumer; NZ source history has no codec or
> shared backend.  Their domain ordering and payload semantics still do not
> converge into one domain-aware stream.  A future backend may share only an
> opaque immutable-object/CAS envelope.

# STORE R8a two-consumer requirements

## Owner and fixture inventory

| consumer | current owner | frozen real fixture | authoritative data | rebuildable data |
|---|---|---|---|---|
| manual claims | `lawvm.core.manual_claims.storage.ClaimStore` + `manual_claims.state.project_state` | `tests/test_fi_manual_claims_storage.py::_make_claim`, FI `fi.v1.INLINE_STATUTE_RESOLUTION`, schema `v1` | `objects/sha256/<claim_id>.json`, append-only `events.jsonl` | `states/current/`, `by-kind/` |
| NZ source history | `lawvm.new_zealand.source_history_adapter.build_nz_source_history_from_archive` + substrate source-history/checker | `tests/test_new_zealand_source_history_adapter.py`, work `act_public_1908_196`, corpus `nz:archive:act_public_1908_196:v1`, committed `SourceAccountHead` and expected IDs | typed source account events/manifests/revisions/deltas/corrections and the archive bytes | selected historical/current views, correction evidence, production adapter report |

The manual-claim store verifies immutable claim IDs on read and projects state
from the event log.  Its event rows currently carry claim-domain status and
producer data, but no generic stream generation, predecessor hash, or durable
append-request identity.  The NZ adapter constructs a typed source account
from archived XML versions and an independently supplied expected universe;
its account head already commits event and population roots, but source
currentness remains a policy result and is never a generic-store fact.

## Codec and envelope requirements

Each domain codec must produce deterministic canonical bytes and a strict typed
payload.  The storage-neutral envelope may commit only:

1. envelope schema/version and domain payload schema/version;
2. namespace and stream identifier;
3. immutable record/object hash and canonical byte length;
4. codec identifier and referenced immutable object IDs;
5. predecessor head hash and expected generation;
6. resulting generation and append observation metadata;
7. an explicit append-request/idempotency identity;
8. typed dependency/reference edges needed for closure.

Read-time verification is a computed typed result, not a persisted `valid`
field.  The envelope must reject wrong schema, malformed bytes, hash/length
tamper, missing references, conflicting same-key payloads, stale heads, ABA
generations, and duplicate/reordered links.  It must not interpret
`current`, `official`, `selected`, `authorized`, `final`, confidence, review,
or claim status.

## Manual-claim codec requirements

### Closed v1 envelope decision

`ManualClaimStorageCodec` v1 uses a closed five-key envelope: `schema`, `kind`,
`payload`, `payload_hash`, and `payload_length`.  Missing or unknown envelope
keys, an unsupported schema, and payload hash/length disagreement are read-time
errors.  The envelope is framing only; it does not interpret claim lifecycle,
review, confidence, or replay authority.  Raw legacy records without the
envelope remain readable, but new codec writes use the closed v1 shape.

The codec must round-trip the exact `ManualCompilationClaim` fields, including
scope, typed target/value pairs, source locator/span/hash, dependency
fingerprint, supersedes/disputes, requested profiles, and rationale.  Claim ID
must be recomputed from the existing hashing owner; a caller-provided ID is
never trusted.  A lifecycle event codec must preserve claim ID, event kind,
timestamp, producer, old/new status, and reason exactly, while the domain
state machine remains in `project_state`.

The old JSONL reader remains compatible.  A future stream adapter must either
carry an explicit predecessor/generation/request identity around each old event
or remain a claim-domain store; it may not silently infer ordering from file
position as a generic semantic identity.  Rebuilt `states/current` and
`by-kind` projections must be byte/deterministically equivalent to the old
store for the frozen fixture.  Existing append-only behavior and load-time hash
failures remain mandatory.

## NZ source-history codec requirements

The codec must preserve the typed source account: work/unit identity, source
records and coordinates, manifestation/revision IDs, version dates and
observation metadata, deltas, correction records/events, availability, policy,
selection heads, account head roots, expected-universe/checker result, and all
residuals.  Raw XML remains an immutable referenced object; a text diff must
not be reinterpreted as an official correction or legal effect.

The archive adapter must retain the independently supplied expected universe
and expected head.  Missing/surplus/duplicate/reordered rows and digest
mismatch are typed checker failures.  Historical selection, currentness,
keeper status, correction classification, and legal effect remain source-owner
outputs; the generic envelope stores none of those meanings.

The frozen NZ fixture must rebuild the five-manifestation/four-transition
account and its committed head exactly, including evidence-only correction
events and `replay_authorized=False`.  A missing archive span, corrupt XML, or
foreign expected universe must produce a typed blocked/uncheckable report, not
an empty account.

## Shared envelope fit and incompatibilities

The two consumers share only immutable content addressing, typed codec/schema
labels, explicit references, predecessor/head linkage, monotonic generations,
CAS, request idempotency, reopen/rebuild, and corruption diagnostics.  They do
not share event meaning or ordering:

- manual claims are per-claim lifecycle transitions governed by a claim state
  machine;
- NZ source history is a per-work append-only source-account ledger with
  manifestation/revision/correction relationships and policy-selected heads;
- a manual event cannot be read as a source manifestation, and an NZ source
  correction cannot become a claim status event;
- neither domain may use a store head as legal currentness, replay authority,
  identity continuity, or public-claim truth.

Therefore a future backend may expose opaque `put_object`, `read_object`,
`read_head`, append-CAS, and caller-owned projection rebuild operations.  It
must not expose a generic metadata bag or domain status enum.

## R8b/R8c gates

R8b is conditional on a fresh review of these requirements and two deterministic
domain codecs.  It must prove malformed-input, schema/version, hash/length,
unknown enum, event reorder/duplicate/predecessor, old-reader compatibility,
and byte-identical rebuild tests for both fixtures, with one genuine persisted
consumer.

R8c remains blocked until those codecs and one genuine consumer survive fresh
Sol/human review and a crash/reopen/CAS/ABA/interleaving test matrix.  Existing
manual-claim and NZ stores remain authoritative for their domains until an
explicit migration reader and old-store parity gate exists.
