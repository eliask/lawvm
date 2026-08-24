> **Status (2026-08-23):** Current. Kind: Normative computation-lifecycle
> subowner. Authority: proposition claim, producer, computation, independent
> check, assurance seal, retained-artifact, reuse, and summary-projection
> boundaries under `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM semantic
> architecture. Review base:
> `286ef17940b665587373336771363d0e96210977`. Successor: none.

# LawVM proposition-computation lifecycle

## 0. Owned proposition

LawVM has one common lifecycle for a semantic computation, not one universal
runtime result bag:

```text
exact claim + exact producer
  -> proposition-specific closed outcome
  + proposition-specific complete account
  -> independent proposition-specific check
  -> proposition-specific checked computation
  -> optional assurance seal
  -> optional retained artifact under a named consumer lifecycle
  -> optional exact-context reuse
  -> one-way consumer/report projection
```

The common law supplies claim identity, producer identity, computation
references, check subjects, root separation, and lifecycle rules. Each
proposition supplies its own nominal computation class, outcome algebra,
account, terminal population, evidence and residual species, coverage law,
assessments, and independent checker.

A generic runtime class with `value`, `evidence`, `residuals`, `findings`,
`coverage`, and `authority` fields cannot prove that a source-read value is
paired with a source-read account, distinguish every stage's unavailability
law, or prevent authority-shaped fields from being consumed at the wrong
boundary. Generic reports may project those columns after computation. They do
not own semantics.

This lifecycle never grants legal-state mutation. A reused compiled outcome
still requires current planning, exact-state binding, and fresh process-local
admission at the transition boundary.

## 1. Common mechanics and proposition-specific types

The shared semantic primitives are conceptually:

```text
StageClaimIdentity
StageDependencyBinding
StageProducerRecord
StageComputationHeader
StageComputationRef
StageCheckSubject
```

Their names describe roles, not a mandate to force all stages through one
base class or runtime registry. A stage result is a nominal proposition type:

```text
SourceReadComputation
  header: StageComputationHeader
  outcome: SourceReadOutcome
  account: SourceReadAccount

FinlandCompilerSourceSelectionComputation
  header: StageComputationHeader
  outcome: FinlandCompilerSourceSelectionOutcome
  account: FinlandCompilerSourceSelectionAccount

MaterializationComputation
  header: StageComputationHeader
  outcome: MaterializationOutcome
  account: MaterializationAccount
```

Each constructor validates the expected proposition specification, outcome
class, account class, claim/account relation, producer/account relation, and
outcome/account relation. Cross-proposition result/account substitution is
constructor-invalid without runtime generic introspection, reflection, or a
dynamic pairing registry.

The compiler-source-selection example is nominal because its requirement,
candidate, group, selected-set, and frontier laws differ from source read and
materialization. Its detailed owner is
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).

`PropositionResult` and `StageComputation` may remain useful specification
terms. They are not target universal runtime containers.

## 2. Exact stage claim

`StageClaimIdentity` answers one question:

> What exact semantic proposition is this computation attempting to answer?

It binds:

```text
proposition_spec_ref
claim_recipe_id
subject_root
input_population_root
policy_binding
profile_binding
dependency_bindings
claim_root
```

The proposition reference is an internal semantic identifier, not a Python
module path, queue coordinate, public schema name, or blanket waist label.
`claim_recipe_id` versions the claim-identity recipe without silently becoming
an artifact codec or public-schema version.

Policy and profile absence are explicit closed variants:

```text
BoundStagePolicy(root) | NoStagePolicy
BoundStageProfile(root) | NoStageProfile
```

An empty string cannot mean both “not applicable” and “not captured.”

Each `StageDependencyBinding` has one closed role and one exact root. Roles are
unique, canonical ordering is defined by the claim specification, mapping
insertion order is not semantic, and an unknown or absent required role blocks
claim construction.

Those bindings identify the semantic question; they do not by themselves
prove that every dependency was declared or that a prior answer is current.
Each reusable stage owns a qualified dependency contract, complete current
closure account, and freshness obligations under
[LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md). Semantic claim
dependencies, present-time freshness, and mechanical artifact dependencies
remain separate propositions.

The claim root commits the proposition reference and recipe, exact subject,
declared input population, policy/profile bindings, and canonical dependency
bindings. It excludes:

- implementation or runtime identity;
- checker or assurance-seal identity;
- artifact codec or retention policy;
- cache state or projection destination;
- wall-clock time, process/thread identity, worker order, and invocation UUID;
  and
- mutation admission or serving status.

Two implementations may compute the same claim.

## 3. Producer footing

`StageProducerRecord` answers:

> Which implementation and declared execution footing produced this
> computation?

It binds:

```text
producer_id
implementation_root
execution_profile_root
implementation_dependency_bindings
producer_root
```

The execution profile may commit the declared Python/runtime profile,
determinism mode, semantically relevant native-kernel identity, and bounded
resource profile. Implementation dependencies use closed unique roles.

Operational telemetry—start/end time, process/thread id, worker completion
order, cache warmth, and random invocation identity—does not enter semantic
producer identity. It belongs in a separate run/telemetry record.

Claim and producer remain independent:

```text
same claim + different producer
  -> comparable computations with equal claim roots

different claim + same producer
  -> not the same semantic question
```

## 4. Proposition-specific computation

`StageComputationHeader` contains only the claim and producer. It contains no
outcome, account, checker result, artifact commitment, authority field,
serving flag, or mutable workspace.

Every stage owns a closed outcome algebra. There is no global `T | None`,
`status: str`, `blocking: bool`, or universal produced/unavailable enum. For
example, a source-read proposition may distinguish produced bytes, source not
present, revision unavailable, provider unavailable, policy rejection, and
resource exhaustion. Materialization distinguishes completed, withheld, and
unavailable under its own contract.

The outcome rule distinguishes two levels:

```text
stage subject exists but declared members have adverse terminals
  -> a valid proposition-specific computation with a non-clean account

the exact stage subject itself cannot be constructed
  -> that proposition's unavailable outcome
```

Programming defects and malformed Python objects remain exceptions. Valid
adverse domain conditions are closed outcomes or account terminals.

After the nominal computation validates, an external
`StageComputationRef` may bind:

```text
claim_root
producer_root
outcome_root
account_root
computation_root
```

The computation root commits those four roots under a domain-separated recipe.
It is not a cache key by itself, checker verdict, artifact root, mutation
capability, or serving release. The proposition-specific result/account do not
contain their enclosing computation root; the external reference avoids a
self-commitment cycle.

## 5. Proposition-specific complete account

Every stage owns an exact account type. The lifecycle requires that type to
bind:

- claim and producer roots;
- the declared denominator before positive derivation;
- one terminal per declared member, preserving multiplicity;
- the outcome root or an exact non-positive relation;
- stage-specific evidence, residuals, findings, and assessments;
- the proposition-specific conservation/coverage equation; and
- the account root.

The account's fields remain nominal and stage-specific. A source witness,
target-binding ambiguity, temporal dependency, transition refusal, history
index residual, and materialization conflict do not become one semantic type
because a viewer wants a common table.

Shared primitives are allowed where their exact algebra genuinely matches,
such as registered findings, source witnesses, universe-enumeration receipts,
and domain-separated root functions.

The following generic carriers have only bounded long-term roles:

- `EvidenceBundle`: narrow witness collection or diagnostic projection;
- `Residual`: coarse one-way diagnostic projection from a stage-specific
  residual;
- `Finding`: registered classification/report row backed by exact account
  facts;
- `CoverageCertificate`: compatibility or summary projection unless its exact
  partition algebra is the proposition's real completeness law;
- `AuthoritySurface`: no role in the common computation contract; source
  admission and execution assessments belong to the exact accounts that own
  them, while process-local admission belongs only to the transition.

The anonymous-zero correction remains: an absent denominator cannot appear as
complete merely because aggregate counts are zero.

No consumer reconstructs stage semantics from a generic summary projection.

## 6. Independent checking

Construction and checking are separate computations. Construction guarantees
nominal shape, deep ownership, constructor invariants, root sensitivity, and
accounting form. It does not independently prove that the producer implemented
the proposition correctly.

`StageCheckSubject` binds exactly:

```text
claim_root
producer_root
outcome_root
account_root
```

Each stage owns a nominal check result with constructor-distinct outcomes:

```text
StageCheckPassed
StageCheckContradicted
StageCheckUnavailable
```

No `checked: bool`, `valid: bool`, confidence score, or producer-authored
status substitutes for those outcomes. A checker infrastructure crash is an
operational failure outside the semantic check result; it cannot be converted
to a pass or erase the original computation.

A pass binds checker identity and implementation, checker policy, independently
recomputed outcome/account/population roots, exact passed disposition, and
check root. A contradiction retains exact mismatch rows. Unavailable names the
missing checker input or capability and is not a pass.

The checker consumes the frozen computation and cannot rewrite it. It may
claim independent semantic recomputation only when its declared dependency
boundary excludes the producer's semantic decision implementation. Shared
nominal types, canonical codecs, hash primitives, and invariant
specifications are allowed only when declared by the check profile.

A solver, model checker, exhaustive search, or theorem prover may contribute
to this check only through the typed formal-problem projection and proof-
strength discipline in `LAWVM_PYTHON_VERIFICATION_EXTENSION.md`. Concrete-
instance validation, bounded-model qualification, and universal theorem are
different claims. `unknown`, unsupported input, and checker defects are never
passes and never authorize the checker to rewrite or reinterpret the nominal
computation.

Each proposition defines its own checked wrapper, such as
`CheckedMaterializationComputation`. Nominal pairing prevents a check for one
proposition from being attached to another.

## 7. Assurance seal, retention, and identity domains

Three identity domains never collapse:

```text
claim_root        exact semantic question
computation_root  exact claim + producer + outcome + account
artifact_root     exact retained bytes and retention lifecycle
```

Outcome, account, and check roots remain separately addressable within those
domains.

An optional assurance seal is external to the computation. It binds the exact
claim/computation, required checker population and outcomes, seal profile, and
limitations. It does not itself imply byte retention, public schema,
currentness, legal authority, serving selection, or mutation permission.

Retained bytes are a further boundary object. A target
`RetainedStageArtifactManifest` binds:

```text
artifact contract id/version
claim_root
producer_root
outcome_root
account_root
check_root
codec id/version
payload digest/length
artifact_root
```

A retention policy may additionally require an assurance-seal root. The
manifest and payload are not part of the domain outcome or account. The
computation/account cannot contain their enclosing artifact root.

Only a checked computation can be retained as a semantic artifact. A real
maintained consumer and lifecycle must justify retention. If the retained-
consumer census is empty, bank useful tests and delete unadopted storage/reuse
scaffolding instead of manufacturing a consumer.

## 8. Storage boundary

Semantic Core owns the proposition for whether an exact retained computation
may be reused. Filesystem, database, object-store, locking, atomic publication,
byte decoding, and storage-failure mechanics belong to a boundary profile.

A storage reader returns only a boundary outcome:

```text
StoredArtifactFound
StoredArtifactNotFound
StoredArtifactRejected
StoredArtifactReadUnavailable
```

File existence, an outer digest, or a parseable manifest is never a semantic
cache hit. A stage-specific loader still performs strict codec decode,
constructs the nominal computation/check objects, validates every root and
lifecycle relation, and applies the exact reuse decision.

Any retained writer uses a named exact codec, strict decoder, atomic
publication, corruption tests, old-version reader/migrator/unavailable
terminal, and a retention owner. Storage mechanics do not live in a semantic
Core module merely because their payload is semantic.

## 9. Exact-context reuse

The target reuse sequence is:

```text
current exact request
  -> current StageClaimIdentity
  -> current stage-owned dependency closure
  -> current freshness evaluation
  -> optional exact lookup key
  -> optional boundary read and integrity check
  -> proposition-specific strict decode when retained
  -> reconstruct exact prior computation and check
  -> exact prior/current comparison
  -> checked reuse, recomputation, or typed blocked terminal
  -> return the exact outcome and complete account
```

Initial reuse requires the same claim, qualified producer and lifecycle
footing, complete current dependency closure, exact outcome/account, and usable
independent check. Retained reuse additionally requires the same codec and
artifact lifecycle. Cross-producer and value-only reuse stay disabled until
separate proposition-specific policies are qualified.

A cache key merely locates a candidate. Artifact integrity proves retained
bytes, not semantic reusability. Previous freshness is historical evidence,
not a current verdict; current freshness obligations are evaluated on every
reuse request. Request- or process-local exact reuse does not require a
retained artifact.

A reuse decision is exact-request-local, non-portable, and non-authorizing. It
does not authorize replay, mutation, publication, or institutional reliance.

Cold/warm parity covers outcome, complete account, every terminal row,
findings, residuals, coverage, assessments, check result, roots, ordering, and
multiplicity—not merely the primary value.

Population incrementality freshly enumerates the current universe, matches
units only through intrinsic identity or an explicit checked crosswalk,
accounts for reused/recomputed/new/withheld/unavailable current units and
removed prior units, and always rebuilds the current aggregate account and
root. Its reconstruction plan cannot decide legal precedence, history-plan
membership, target binding, lineage, transition order, or admission. Exact
closure, qualification, invalidation, and population laws are owned by the
dependency-closure subowner linked above.

## 10. Phase chaining and one-way projections

Stages depend explicitly:

```text
stage B claim/request
  references stage A value, account, claim, and required roots
stage B constructs its own nominal computation
```

A generic `merge` in which a later output wins while findings, temporal events,
migration events, source effects, relations, and lifecycle events accumulate is
not a target semantic relation. Those streams belong in the proposition-
specific compiled-program or domain value and account that owns them.

Source compilation specializes this law into three checked relations:
source-compilation plan, proposition-specific source-unit computations, and
whole-work program assembly. Their values/accounts are joined by exact
references; a broad `PhaseResult.merge`, operation-list aggregate, or replay
product cannot substitute for the nominal whole-work program. Detailed owner:
[LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md).

Report and compatibility consumers receive explicit one-way functions such as:

```text
project_stage_summary(...)
project_findings(...)
project_coverage_summary(...)
project_legacy_stage_result(...)
```

Projection happens after the computation exists. Projection failure does not
erase the computation/check, and no summary is parsed back to reconstruct
semantics or authority.

## 11. Current predecessor disposition

The target is family-by-family vertical replacement, not a flag-day rewrite:

- `StageResult[T]` remains a transitional carrier for current consumers but
  receives no new claim of universal semantic ownership;
- `PhaseResult[T]` remains a predecessor wherever semantic side streams and
  later-output-wins merge are live;
- `PartitionResult` remains only where it exactly composes a real partition;
- generic evidence/residual/coverage types remain useful as bounded primitives
  or projections;
- generic `AuthoritySurface` is retired from semantic control family by family;
- artifact identity is split before retained adoption; and
- unadopted store/reuse scaffolding is moved to a boundary or deleted after an
  exact consumer census.

The concrete implementation status belongs to
[LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md).

## 12. Qualification and cutover

Before introducing shared lifecycle code, a read-only census enumerates every
constructor, field consumer, `None` convention, generic authority/coverage
reader, phase merge/side stream, artifact reader/writer, retained consumer,
reuse decision, and cache path. Each use is classified as semantic value,
semantic account, diagnostic projection, assessment, authority-shaped defect,
retained artifact, cache, or dead.

The first shared primitives remain internal, nonpersistent, and nonpublic.
They require root-sensitivity, duplicate dependency-role rejection, explicit
no-policy/no-profile variants, hash-seed determinism, deep immutability, and no
ambient input tests.

A family qualifies only through a real maintained producer and consumer. Its
cutover includes:

1. one exact nominal outcome and account;
2. exact claim and producer roots;
3. total denominator and terminal accounting;
4. an independent checker and nominal checked wrapper;
5. production reachability and adverse-outcome tests;
6. one-way compatibility projections where retained consumers require them;
7. cold/warm parity only if a real retained consumer exists; and
8. deletion of the predecessor semantic path in the same family cutover.

Useful first-family candidates include a non-mutating exact source read and a
bounded compiled-operation family, but the census and real consumer determine
the pilot. No report/cache consumer is invented merely to justify the
abstraction.

Adversarial tests include claim/producer independence, policy/dependency root
sensitivity, cross-proposition account substitution, positive/negative account
mismatch, anonymous zero, duplicates/multiplicity, stale or tampered roots,
checker contradiction/unavailability, projection failure, retained-byte and
manifest corruption, stale dependencies, cold/warm parity, hash-seed changes,
nested caller mutation, resource exhaustion, and a cache hit attempting to
bypass fresh transition admission.

## 13. Nonclaims

This contract does not authorize:

- a serving history or PIT cutover;
- a state-history architecture choice;
- a universal runtime result class or dossier;
- a public API/schema or persistence format;
- storage/cache adoption without a maintained consumer;
- cross-producer reuse;
- legal-state mutation, portable admission, or publication authority; or
- compatibility for unretained historical internal objects.

## 14. Normative owner links

- Overall semantic proposition spine:
  [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md)
- Pipeline planes, waists, and authority firewall:
  [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md)
- Python semantic/boundary profiles and atomic retention:
  [LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md)
- Process-local mutation admission:
  [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md)
- Dependency closure, freshness, invalidation, and incremental reconstruction:
  [LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md)
- Source-compilation plan, source-unit, and whole-work program lifecycle:
  [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- Base-origin nominal computations and independent checks:
  [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md)
- Materialization proposition-specific computation/account:
  [LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md)
- Public and retained schema-plane rules:
  [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md)
- Current implementation status:
  [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)
