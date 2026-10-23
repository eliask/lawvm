> **Status (2026-08-24):** Current. Kind: Normative compiler-source-selection
> subowner. Authority: candidate-neutral compiler-source requirements,
> checkpointed candidate-universe closure, total selection, immutable selected
> source sets, exact selected-source reads, currentness separation, and the
> handoff to source compilation under `LAWVM_SEMANTIC_SPINE.md`.
> Owner: LawVM semantic architecture. Review base:
> `10d889094cfd501f17c1de29969b9a7ad0cf4037`. Successor: none.

# LawVM compiler-source selection program

## 0. Owned boundary

This specification owns the first semantic choice in compilation:

> For one exact frontend compilation claim and source-account checkpoint,
> which exact source revisions satisfy every required compiler-input role?

The boundary is:

```text
exact frontend compilation claim
  -> candidate-neutral compiler-source requirement set
  -> exact source-account checkpoint and candidate universe
  -> one disposition per candidate
  -> one outcome per requirement and requirement group
  -> immutable selected compiler-source set or typed frontier
  -> exact read of only the selected revisions
  -> exact immutable selected compiler inputs and consumption bindings
  -> source-compilation plan
```

Selection precedes parsing. Parser success, operation count, replay success,
oracle agreement, rendered text, and target resolution are forbidden selection
inputs. Once a source revision is selected, read or parse failure is a later
typed frontier; it never authorizes trying a different source. Boundary
failover may try another physical replica only when it proves the same selected
revision, manifestation, expected digest, and semantic use. A different
provider is transport redundancy; a different revision is semantic fallback
and is forbidden.

The first implementation remains Finland-local. Shared Core promotion waits
until a second maintained frontend proves the same proposition. This target
creates no serving, timeline, PIT, persistence, public-schema, portable-
authority, or mutation change.

## 1. Decisive rule

A compiler-source requirement names a need, not a candidate:

```text
"select an amendment-instruction source for this exact compilation claim"
```

not:

```text
"declare that revision R should be used"
```

The selector enumerates the complete candidate universe admitted by the exact
claim, checkpoint, and policy. It evaluates every candidate without invoking a
parser or downstream compiler. It then returns exactly one selected revision
for every required use, or a typed non-positive outcome. The resulting source
set is immutable for that compilation claim.

No later reader, parser, compiler, planner, replay phase, oracle comparison, or
materializer may substitute another source because the selected one is absent,
malformed, inconvenient, or produces a worse comparison result.

## 2. Permanent distinctions

```text
logical source
  != observed manifestation
  != exact byte content
  != source-unit coordinate
  != source-unit revision

source revision
  != physical replica
  != work-binding assessment
  != source-function assessment
  != compiler-source requirement
  != source-use candidate
  != selected compiler-source use

source legal function
  != compiler use
  != institutional provenance
  != manifestation format
  != source authority

source account checkpoint
  != candidate universe
  != external universe anchor

designation
  != candidate-metadata closure
  != selected-read availability
  != source-compilation availability
  != currentness
  != historical checkability
  != compiler fitness

selected compiler-source use
  != source read
  != parser result
  != source-unit compilation result

selected compiler-source set
  != source-compilation plan
  != whole-work compiled program

selected compiler-source identity
  != complete selection-decision identity

semantic selected-read value
  != replica/provider-attempt account

requirement grouping
  != source-compilation dependency order
  != legal effective-time order

historically selected source set
  != currently preferred source set
  != latest keeper response

comparison source
  != compiler input

review evidence
  != selected compiler input
  != replay authority
```

The same revision may satisfy two distinct compiler requirements. Those are
two selected-use relations over one revision, not one collapsed use and not a
duplicate source.

## 3. Five proposition owners

Compiler-source selection is not one generic resolver object. It contains
five exact propositions joined by references.

### 3.1 Requirement-set owner

Answers:

> What compiler-source uses are required for this exact frontend compilation
> claim?

The owner enumerates the complete requirement population and all exact
cross-role relations before candidate selection.

### 3.2 Candidate-universe and selection owner

Answers:

> Which source revisions are candidates for each requirement at this exact
> checkpoint, and what is every candidate's disposition?

Candidate enumeration and candidate evaluation are separate steps. Candidate
generation proposes the population; a typed evaluator applies the exact
selection policy. A producer-filtered population cannot prove its own
completeness.

### 3.3 Selected-set assembly owner

Answers:

> Does every required use have exactly one selected source satisfying every
> group relation, and if so what immutable set is supplied downstream?

Only positive selected uses appear in the value. Rejected, unavailable,
ambiguous, and contradicted candidates remain in the complete account.

Downstream base-origin role or compartment realization may use the word
"candidate" only for alternatives drawn from this immutable selected set and
its exact read results. It is not another compiler-source candidate universe:
it cannot enumerate ambient sources, choose a replacement revision, or reopen
selection when parsing, elaboration, checking, or a selected read fails.

There is no durable `SourceResolverService`, universal `SourceContext`, or
cross-frontend requirement enum at this stage.

### 3.4 Selected-read owner

Answers:

> Can this already-selected exact revision be materialized as bounded,
> digest-verified, LawVM-owned bytes under one exact replica policy?

The reader sees no alternate semantic candidate. Its outcome cannot rewrite
the selection result. Physical-provider attempts terminate in one semantic
read value or one typed unavailable/contradicted outcome plus a separate
operational account.

### 3.5 Compiler-input binding owner

Answers:

> Did the exact selected read become the exact immutable input consumed by the
> intended source-unit compiler, with no archive/path reopen or substitution?

Every positive selected requirement terminates as consumed by that compiler
or as one typed read/compilation frontier. `SelectedButSilentlyUnused` is not a
terminal.

## 4. Exact source-account checkpoint and universe

Selection never reads ambient `latest`.

Logical checkpoint:

```text
SourceAccountCheckpoint
  exact source-account head
  exact source-account root
  source-history policy/profile reference
  checkpoint root
```

The head identifies an exact append-only prefix. Later source-account events
cannot rewrite a historical selection. Wall-clock time, mutable filesystem
contents, current URL responses, cache state, and database iteration order are
not semantic inputs.

The candidate universe is separately owned:

```text
PinnedCandidateUniverse
  exact revision population supplied by the compilation claim

AccountRelativeCandidateUniverse
  every matching revision retained at one exact account checkpoint
  claim explicitly limited to that retained account

ExternallyAnchoredCandidateUniverse
  exact keeper, corpus, gazette, or distribution-index snapshot
  plus complete account correspondence

CandidateUniverseIncomplete
CandidateUniverseUnavailable
CandidateUniverseContradicted
```

A pinned historical claim proves only its pinned population. An account-
relative claim proves only completeness relative to that account. A global or
keeper-current claim requires an independently owned external universe anchor;
the selector's own discovered rows cannot prove discovery completeness.

Selection policy states which universe strength it requires. Materially
different propositions use nominal policy variants rather than boolean bags
such as `require_current`, `allow_reconstruction`, or `comparison_only`.

## 5. Candidate-neutral requirement model

Each requirement fixes:

```text
frontend compilation claim reference
requirement variant
exact work or instrument subject
required source legal function
exact source-unit scope
language or expression role
required extraction-profile family
manifestation and admissibility policies
currentness requirement
source-universe policy
qualification profile and requirement-group role
intrinsic requirement identity
```

Candidate revision, digest, locator, provider, account list position,
source-compilation plan root, legal state, parser output, producer identity,
and current time do not enter the requirement. Changing a load-bearing source
policy creates a different requirement; current read availability does not.

The initial Finland requirement variants are frontend-local:

```text
FinlandBaseMetadataSourceRequirement
FinlandBaseStructureSourceRequirement
FinlandBasePayloadTextSourceRequirement
FinlandAmendmentInstructionSourceRequirement
FinlandAmendmentPayloadSourceRequirement
FinlandCommencementInstrumentSourceRequirement
FinlandStandaloneCorrigendumSourceRequirement
```

The first vertical needs only the amendment-instruction requirement and, when
parallel expressions are independently selected, an amendment-payload
requirement.

Comparison-oracle, public-display, review-evidence, and derived-artifact
sources are separate selection propositions. They do not enter the compiler-
source requirement set. A missing comparison source may leave legal
compilation valid; perfect oracle agreement cannot qualify an unfit compiler
source.

## 6. Requirement groups

Multi-source instruments use exact requirement groups:

```text
FinlandSourceRequirementGroup
  group subject
  member requirement references
  relation kind
  exact cardinality
  cross-role constraints
  group root
```

Local relation kinds may include:

```text
SAME_LEGAL_INSTRUMENT
SAME_WORK_BINDING
PAIRED_EXPRESSION
STRUCTURE_PAYLOAD_ALIGNMENT
DISTINCT_LANGUAGE_ROLES
EXACT_COMPARTMENT_COVERAGE
```

The group owns neither source-compilation execution order nor legal effective-
time order.

The first amendment-instruction vertical uses one nominal
`ExactlyOneCompilerSourceRequirementGroup`. A later
`EquivalentAlternativeCompilerSource` group requires a prior checked
equivalence relation and one deterministic semantic policy; it never means
"try alternatives until one reads or parses." Base metadata, structure,
payload, and operative attachments generally form an all-required group, not
fallback alternatives.

## 7. Source function, compiler use, and provenance

Source legal function is descriptive:

```text
EnactmentInstrument
AmendmentInstrument
CommencementInstrument
ConsolidatedText
PreparatoryMaterial
```

Unresolved and contradicted classifications are typed outcomes, not a positive
`Other` member. Official corrigenda retain exact correction/event semantics
where their legal-effect timing matters.

Compiler use is requirement-specific: base metadata, base legal structure,
base payload, amendment instruction, amendment payload, or temporal
instrument. Correcting compiler use does not mint a new source revision.

Keeper, publisher, publication series, issuing institution, publication event,
and production method are evidence assessed under the exact selection policy.
No `official`, `trusted`, `human reviewed`, or institutional label directly
authorizes source selection or mutation.

The transitional `SourceRole` vocabulary must split by consumer:

```text
source legal function -> source-function assessment
compiler use          -> frontend requirement variant
comparison/display    -> separate selection proposition
implicit authority    -> deleted
```

Source function/use leaves mature source-coordinate identity.

## 8. Candidate population and dispositions

Candidate identity commits the requirement and source revision:

```text
candidate_id = H(requirement_id, source_unit_revision_id)
```

It excludes candidate ordinal, account/database row position, fetch or URL
order, parser success, selection disposition, and Python identity.

Logical candidate row:

```text
FinlandCompilerSourceCandidateRow
  candidate id
  requirement reference
  source-revision reference
  source-account-checkpoint reference
  work-binding assessment reference
  source-function assessment reference
  designation/supersession evidence reference
  candidate-metadata-closure evidence reference
  correction-closure reference
  review-attestation reference where required
  language/expression assessment reference
  exact disposition
  row root
```

Rows reference existing facts rather than copying their bodies. Constructor-
distinct candidate terminals include:

```text
EligibleCompilerSourceCandidate
CandidateWrongWork
CandidateWrongSourceFunction
CandidateWrongLanguageOrExpression
CandidateOutsideRequiredUnitScope
CandidateNotDesignatedAtCheckpoint
CandidateSupersededAtCheckpoint
CandidateWithdrawn
CandidateComparisonOnly
CandidateMetadataUnavailable
CandidateCorrectionClosureUnavailable
CandidateReviewRequirementUnsatisfied
CandidateUniverseEntryUnavailable
CandidateCurrentnessUnproved
CandidateContradicted
```

There is no `OTHER`, `UNKNOWN`, `FAILED`, or silent `SKIPPED` terminal. Missing
bytes do not remove the candidate row.

Candidate evaluation may inspect exact source identities and roots, work
binding, source function, language/expression metadata, designation,
supersession, checkpointed metadata closure, correction/review closure,
frozen currentness when the requirement demands it, and the selection policy.
It may not inspect current byte readability or invoke parsing, compilation,
replay, oracle comparison, or materialization. `CandidateMetadataUnavailable`,
`SelectedSourceReadUnavailable`, and `SourceCompilationUnavailable` are three
different proposition outcomes; a generic `availability` field must not span
them.

## 9. Per-requirement outcomes

Every required use receives exactly one outcome:

```text
CompilerSourceSelected
CompilerSourceNoEligibleCandidate
CompilerSourceAmbiguous
CompilerSourceUniverseIncomplete
CompilerSourceUniverseUnavailable
CompilerSourceAssessmentUnavailable
CompilerSourceCurrentnessUnproved
CompilerSourcePolicyUnavailable
CompilerSourceContradicted
```

When two candidates remain eligible, source/account sequence, fetch time, URL,
parser success, and oracle agreement cannot break the tie. The outcome is
ambiguous unless an exact designation, withdrawal, correction, supersession,
or other policy-owned fact makes one candidate ineligible.

A pinned policy does not rank candidates. It checks whether the exact named
revision exists and is fit at the selected checkpoint.

If a selected revision is later unreadable, `CompilerSourceSelected` remains
the historical selection outcome. The separate read computation becomes
unavailable; no candidate row or requirement outcome is rewritten.

## 10. Immutable selected compiler-source set

Logical selected use:

```text
FinlandSelectedCompilerSourceUse
  requirement reference
  source-revision reference
  compiler-use profile reference
  work-binding reference
  source-function-assessment reference
  selection-claim reference
  selected-use identity and root
```

It contains no raw bytes, live file/database handles, fetch callbacks, parser
objects, source trees, compiler results, plan coordinates, legal state, or
authority flag.

Logical selected set:

```text
FinlandSelectedCompilerSourceSet
  frontend compilation claim reference
  requirement-set reference
  source-account-checkpoint reference
  selection-policy reference
  selected uses
  requirement-group relations
  complete selection-decision root
  selected-set root
```

A positive set exists only when every required use has exactly one selection,
every group is complete, every cross-role constraint passes, all selections
close over the same exact claim, and all roots recompute. Product scope is part
of the claim: excluding attachments or a language expression creates a
different requirement set, not an optional silent drop.

## 11. Computation and complete account

Use the common computation lifecycle without a universal result carrier:

```text
FinlandCompilerSourceSelectionComputation
  header: exact claim + exact producer
  outcome:
    CompilerSourceSetProduced
    | CompilerSourceSetWithheld
    | CompilerSourceSetUnavailable
    | CompilerSourceSetContradicted
  account: FinlandCompilerSourceSelectionAccount
```

The account owns:

```text
selection claim
source-account checkpoint
candidate-universe account
requirement and requirement-group populations
candidate population per requirement
all candidate-evaluation rows
one outcome per requirement
all group-relation outcomes
selection-decision root
selected-set root or exact typed absence
findings, residuals, and coverage
account root
```

Conservation laws:

```text
declared requirements
  == selected
   + no eligible
   + ambiguous
   + universe incomplete
   + universe unavailable
   + assessment unavailable
   + currentness unproved
   + policy unavailable
   + contradicted

declared candidates
  == eligible
   + every exact rejected-candidate terminal
   + unavailable
   + contradicted

declared requirement groups
  == satisfied
   + withheld
   + unavailable
   + contradicted
```

Early stopping, resource exhaustion, worker failure, or enumeration truncation
cannot yield a smaller successful population.

## 12. Identity and roots

Requirement identity commits the exact compilation subject, requirement
variant, work/instrument subject, required source function and compiler use,
source-unit scope, language/expression role, manifestation/admissibility/
currentness/universe policies, qualification profile, and group role. It
excludes candidate, checkpoint, producer, clock, ordinal, provider, locator,
digest, and current read result.

```text
selection_subject_root = H(
  requirement_set_root,
  source_account_checkpoint_root,
  source_universe_policy_root,
  selection_policy_root,
)

selected_source_ref = H(
  requirement_ref,
  source_unit_revision_ref,
  compiler_use_profile_ref,
)

selection_decision_root = H(
  selection_subject_root,
  candidate_universe_root,
  all candidate-assessment rows,
  all requirement and group outcomes,
  selected_source_refs,
)

selected_set_root = H(
  selection_subject_root,
  canonically ordered requirement-to-selected-source relations,
  exact group-relation values,
  selection_decision_root,
)
```

The selected-source reference answers whether the same revision satisfies the
same exact compiler requirement. It deliberately excludes the whole candidate
universe and checker/provider state. Adding a clearly excluded candidate
changes the universe, decision, account, and selected-set roots but not that
reference. Adding an equally admissible candidate changes the requirement to
ambiguity and prevents a positive set.

Canonical serialization order is `(requirement_id, source_unit_revision_id)`.
Order is encoding-only. A key collision is a contradiction; no ordinal or hash
tie-breaker is invented. No root includes itself or its enclosing artifact.

Operational actors/timestamps belong to producer/run or attestation records,
not semantic requirement/selection identity. Fixed authority booleans are
absent because these types contain no plan-bound attempt, prestate, admission,
transaction, or mutation capability.

Named comparisons distinguish same revision, candidate occurrence, candidate
assessment, selected compiler source, positive selected set, complete
selection decision, semantic read value, read account, and compiler input.
Default dataclass equality must not silently stand in for all of them.

## 13. Exact selected-source read and no fallback

Selection identifies a source; it performs no dynamic I/O:

```text
selected source use
  -> SelectedSourceReadRequest
  -> boundary read
  -> SelectedSourceReadComputation
       SelectedSourceReadProduced(owned bytes)
       | SelectedSourceReadUnavailable
       | SelectedSourceReadContradicted
  -> SelectedCompilerSourceInput
  -> source-unit compiler consumption or typed compilation frontier
```

### 13.1 Semantic read request and physical replicas

The semantic request fixes:

```text
selected-source reference
source-unit revision and manifestation references
expected content digest
media/encoding profile
maximum byte count
exact replica-read policy
```

It contains no alternate semantic candidate. A boundary-owned replica plan may
name an archive member, content-addressed object, or verified mirror only when
each purports to supply that same selected revision and expected digest.
Provider order is operational provenance, never legal-source precedence.

Every physical attempt receives one exact terminal such as exact match,
unavailable, digest mismatch, truncation, resource blocked, unexpected
boundary failure, or not attempted after an exact match. One unavailable
replica followed by another exact replica may be allowed by policy. Revision
`A` becoming unreadable can never cause revision `B` to be tried.

### 13.2 Read value and read account

`SelectedSourceReadProduced` contains the selected-source/revision references,
LawVM-owned immutable `bytes`, actual digest, byte count, media profile, and a
semantic read-value root. Live `memoryview`, `mmap`, `bytearray`, archive
cursor, file handle, generator, or provider object cannot cross the semantic
waist.

The separate read account commits the replica plan, every attempt row,
expected and observed digest facts, bounds, findings/residuals, and aggregate
outcome. Provider identity and failure do not enter the semantic bytes value.
Two providers returning the same exact selected bytes therefore produce the
same semantic read value and may produce different operational accounts.

The read validates the exact selected use, revision, manifestation, and byte
commitment. A mismatch is contradicted; missing selected bytes are unavailable.
The reader cannot choose a substitute, and the selector is not rerun because
reading or parsing fails.

### 13.3 Exact compiler input and consumption binding

The Finland amendment compiler receives one nominal immutable input containing
the requirement and selected-source references, source record/manifestation/
revision references, selected-read reference, expected digest, owned bytes,
language/expression/media profile, and compiler policy. Its input root commits
those semantic values but not provider attempts.

It contains no archive path, URL, provider, candidate universe, fallback
candidate, reader callback, currentness callback, oracle, or live handle. A
parser failure is a source-compilation terminal and cannot initiate another
read or selection.

Every positive selected requirement receives exactly one handoff outcome:

```text
SelectedSourceConsumedByCompiler
SelectedSourceReadUnavailable
SelectedSourceReadContradicted
SelectedSourceCompilationWithheld
SelectedSourceCompilationUnavailable
SelectedSourceCompilationContradicted
```

The source-unit account commits the requirement, selected-source, read-value,
compiler-input, parser/elaboration policy, complete source-occurrence
population, and compilation outcome. A selected source that is silently
unused, independently reread, or replaced by different bytes fails handoff
conservation.

## 14. Historical selection and currentness

A selected set at checkpoint `H` remains the selected set for that historical
compilation claim. Later events do not rewrite it.

Each requirement declares one nominal currentness axis:

```text
CurrentnessNotRequired
FrozenCurrentnessAssessmentRequired
ExactAsOfCheckpointRequired
```

The first two pinned historical Finland witnesses use
`CurrentnessNotRequired`; a currentness observation cannot affect their
choice. A present-day requirement that cannot obtain its required frozen
assessment yields `CompilerSourceCurrentnessUnproved`, never "pick what looks
newest."

Currentness is a distinct computation over the historical set, a new exact
checkpoint/universe anchor, and an exact currentness policy:

```text
SourceSetExactlyCurrent
SourceSetMembershipEquivalentHistoryAdvanced
SourceSetSuperseded
SourceSetUniverseExpanded
SourceSetPolicyChanged
SourceSetCurrentnessUnavailable
SourceSetCurrentnessContradicted
```

Currentness may invalidate reuse, require recompilation, or block an outward
`current` claim. It may not rewrite the historical set, choose a source inside
the compiler, admit a transition, or grant mutation authority.

The dependency-closure owner consumes currentness for invalidation and
reconstruction. Valid `latest` means latest-designated within exact universe
`U`, at checkpoint `H`, under policy `P`; never largest timestamp, last row,
most recent fetch, or whatever URL responds.

## 15. Corrections, republications, and review

A candidate affected by source change references an exact source-history
relation: old/new manifestation or revision, delta account, correction event
where applicable, legal-effect classification, and review attestation where
required.

An official corrigendum can change candidate fitness and may carry a legal-
effect relation. Selection consumes the checked relation; it does not infer
relation-back timing. Keeper republication is not automatically a legal
correction. Unclassified semantic change blocks clean selection.

Extraction correction review is an exact attestation binding old/new revision,
manifestation, correction assertion, protocol, reviewer, result, and evidence;
`reviewed=True` is insufficient. A positive attestation is evidence for the
selection policy, never replay authority.

## 16. Multilingual selected sets

Parallel expressions remain distinct selected uses. A Finland compile may
select Finnish instruction/structure sources and a Swedish payload source,
even when two roles happen to use one revision. It must not mint a synthetic
merged source identity.

An exact expression-source relation binds selected-use references, affected/
amending work correspondence, source-unit correspondence, language roles,
alignment policy, and alignment account. Outcomes are aligned, partially
aligned, ambiguous, unavailable, or contradicted. A missing Swedish expression
cannot silently fall back to Finnish payload text.

This local design admits later n-ary multilingual selection without claiming
that different expressions are one manifestation or revision.

## 17. Independent checkers

Four trust cuts stay separate.

The universe checker verifies the exact account head and universe policy,
candidate population completeness, intrinsic identities and multiplicity,
canonical encoding order, metadata closure, no silent truncation/query limit,
counts, and roots. It performs no acquisition.

The selection checker consumes requirements, checkpointed candidate facts,
policy, and the produced computation/account. It independently recomputes
every candidate disposition, requirement and group outcome, selected-source
reference, selection-decision and selected-set root, and conservation law. It
may share source identity types, canonical scalar/root primitives,
source-account structure, requirement definitions, and policy specification;
it may not call the producer's candidate enumeration or eligibility
dispatcher, or use the producer's filtered population as completeness proof.

The read-binding checker consumes the immutable supplied bytes and read
computation. Without I/O it verifies selected-source/revision binding,
expected and actual digests, bounds, replica-attempt conservation, semantic
read-value root, and operational account root. It cannot try another source.

The compiler-input checker verifies the selected-source and read-value
references, owned-byte digest, compiler-input root, and exact source-unit
computation input binding. It does not call the parser or compiler. Parser
correctness remains a distinct trust boundary rather than being falsely
checked by running the same parser twice.

None of these checkers may use network/filesystem, current time, parser,
compiler, replay, target resolution, timeline/PIT, oracle, or rendered output.

Where an external keeper universe cannot be independently reconstructed, the
checker validates the supplied anchor and records that limitation rather than
claiming keeper-global completeness.

## 18. Current predecessor census and disposition

The current tree contains useful but non-canonical predecessors:

| Current surface | Current fact | Target disposition |
| --- | --- | --- |
| `lawvm.substrate.source` | four-object logical/manifestation/acquired/unit spine; `SourceRole` mixes function and use | keep identity facts; split function/use and remove role from mature identity/authority |
| `lawvm.substrate.source_history` | append-only account, designation, correction, selection, availability, and currentness | keep and qualify at exact checkpoints; split selected compiler uses from availability/currentness |
| `lawvm.substrate.source_use` | candidate-specific declaration, duplicated assessment, plan-bound occurrence, plan account | correspondence predecessor; replace family by family with candidate-neutral requirement/selection/account |
| `SourceSelectionResult` and `SourceHistoryPolicy.require_available_bytes` | account membership, selection, byte availability, comparison flag, and currentness share carriers/policy | split checkpoint metadata/selection, selected-read/checkability, and currentness propositions; current read availability cannot select |
| old `SourceUnit` | transport/evidence and semantic-reading identity coexist | migration predecessor; retire only after each real consumer moves |
| `SourceBundleVersion` | pinned-bundle compatibility input | retain until revision-based selected sets serve the consumer |
| `ProcessAcquisitionContext.acquire` | bytes, source witness, and language/expression facts are already chosen before post-hoc source projections | initial compatibility handoff; it must consume one nominal selected compiler input and cease choosing, rereading, or reconstructing source fitness |
| `ReplayPlan.amendment_records` and direct corpus/archive lookup | amendment identifier and source-order orchestration still choose inputs | derive from selected set and source-compilation plan; delete selected-family chooser/fallback at cutover |
| archive/CAS/provider readers | physical acquisition infrastructure may expose more than one source revision | retain only behind a request/replica plan for one already-selected revision; alternate-revision visibility is forbidden at the semantic read seam |
| `FiSourceWitnessProjection` and source admissions | evidence/projection surfaces | retain for real report consumers; never selection or mutation authority |

This specification ratifies no current carrier as canonical and authorizes no
code deletion by itself. A current-head producer/consumer/fallback census is
required before implementation.

## 19. First Finland vertical

Primary witness:

```text
amending work: 2026/87
affected work: 2023/127
required use: amendment instruction source
downstream family: whole-section Replace sections 3 and 4
```

Replication witness:

```text
amending work: 2026/100
affected work: 2024/716
required use: amendment instruction source
downstream family: whole-section Replace section 1
```

The requirement is defined by the amendment-instruction compiler need, work
binding, expression language, source-unit scope, checkpoint, and qualification
profile. It does not mention sections 3, 4, or 1; those are later source-unit
compilation facts.

The first candidate universe is a pinned exact farchive/source-account
population. It makes no keeper-global-current claim. The first maintained
consumer is the Finland amendment source-unit computation through an exact
selected-source read and, temporarily, the existing acquisition/parser seam.

Required negative witnesses include ambiguity from two unresolved designated
manifestations, missing selected bytes with no substitute, comparison source
that parses but has the wrong function, unclosed correction, wrong work
binding, selected-source parse failure while an unselected candidate succeeds,
unanchored `latest`, FI/SV role swap, historical checkpoint advancement,
digest-equal but occurrence-distinct candidates, and a readable alternate
revision after selected-read failure. Replica tests separately prove that one
unavailable provider may fall through only to another exact copy of the same
selected revision; a different revision is never a replica.

## 20. Cutover and predecessor deletion

**Current tip (2026-10-23):** selected-family maintained-caller cutover
landed Packet 6 (`83af01b4d`, CLEAR):
`replay_pipeline::execute_replay_plan` constructs the selected compiler
handoff for qualified W3A pairs; unbound invocations retain incumbent
WAIST #1. Remaining deletion work is scope-preserving scaffold
contraction (Packet 7) plus unbound/global choosers and emission/parent
paths — out of the selected-family bound lane. Not SERVING.

After the direct source-unit consumer is qualified, delete for the selected
family in the same reviewed cutover:

- direct corpus/archive lookup chosen solely from amendment id;
- fallback to another manifestation/revision after read or parse failure;
- source fitness inferred from staged-read or parser success;
- source fitness inferred from `SourceRole.AMENDMENT`;
- mixed selection/read-availability/currentness ownership;
- old `SourceUnit` as the selected-family semantic reading identity;
- candidate-specific `SourceUseDeclaration` and duplicate assessment carriage;
- plan-bound `SourceUseOccurrence` and its source-use plan account;
- comparison/display and compiler-source selection sharing one outcome;
- post-hoc source witnesses treated as selection;
- raw path/archive choice or independent reread inside the compiler;
- duplicate selection/read/compiler-input roots;
- scaffold-only tests.

Retain source account/history, acquisition evidence, source corrections and
deltas, unrelated predecessor consumers, comparison-source selection, report
projections with real consumers, current Finland parser/compiler, compatibility
orchestration, and current B/B+ timelines and PIT.

## 21. Implementation order and stop gates

**Current tip (2026-10-23):** steps through the selected-family maintained
caller (item 5 below for the W3A witnesses) are landed through Packet 6
CLEAR; Packet 7 is integrated acceptance + scaffold contraction only —
emission BANK; parent OPEN; unbound WAIST #1 retained. Do not read the
future-tense cutover sentences below as “handoff absent.”

The initial shadow has one primary seam: exact Finland amendment-instruction
selection -> exact selected-source read -> the existing source-unit compiler.
Its parity question is only whether the positive shadow selects the same exact
revision the incumbent path used on the two predeclared witnesses; parity does
not prove the incumbent or the shadow legally correct. The shadow stops after
those witnesses and the required negatives. Bank it without consumer cutover
if the candidate universe cannot be independently closed, if selection needs
parser/replay/oracle facts, or if the work expands into a generic ontology or
durable schema. Replacement is triggered only by independent checking plus a
green real-consumer selected-read handoff; that cutover deletes the displaced
chooser and fallback in the same change. Once the maintained consumer serves,
delete the shadow adapter and retain only fixtures and independent checks that
exercise the real owner.

The implementation order is:

1. census every current source chooser, fallback, role branch, identity owner,
   account/selection/currentness consumer, physical-replica reader, raw-bytes
   consumer, and post-hoc witness;
2. land the Finland-local candidate-neutral requirement and complete frozen
   universe observation for both witnesses, with a universe checker and no
   selection or consumer change;
3. land pure total selection plus its independent checker without reading
   bytes;
4. add exact selected-source read, replica-attempt accounting, and read-binding
   checking; prove that failure cannot reselect and that exact-replica failover
   cannot change the semantic read value;
5. make the real amendment source-unit compiler consume one nominal immutable
   compiler input, check the handoff, and delete the selected-family
   predecessor chooser/fallback/reread;
6. make the source-compilation plan consume the immutable selected set;
7. add exact base metadata/structure/payload requirements for the base-origin
   owner;
8. add FI/SV source requirements and alignment without merged identity;
9. migrate correction/review/currentness and dependency invalidation;
10. run a materially different maintained frontend falsifier;
11. promote only the proven common mechanics and retire predecessor consumers.

Stop for review if any implementation:

- names a candidate revision in the requirement;
- needs parser, replay, oracle, materializer, or mutable legal state to select;
- treats a provenance/role label as authority;
- lets an incomplete universe yield a clean set;
- retries another candidate after selected read/parse failure;
- lets the reader see alternate semantic revisions;
- treats a different revision as a physical replica;
- lets the compiler reopen a path/archive or independently reread bytes;
- puts comparison sources in the compiler set;
- binds source use to source-compilation plan identity;
- collapses two requirements using the same revision;
- uses URL, order, label, ordinal, or Python identity for candidate identity;
- needs a generic Core requirement ontology before a second frontend;
- creates a public/persistent contract for the internal pilot;
- cuts over without deleting the displaced semantic owner.

## 22. Completion criterion

The first Finland family is complete only when:

```text
one exact compilation claim
  -> one complete source requirement population
  -> one exact source-account checkpoint
  -> one complete candidate universe
  -> one disposition per candidate
  -> one outcome per requirement
  -> one immutable selected compiler-source set
  -> one exact selected-source read
  -> one maintained source-unit compiler consumer
  -> predecessor deletion
```

and the checker proves totality, unique selection, cross-role relations, roots,
and no fallback. A clearly excluded new candidate leaves the selected-source
reference stable while changing the decision/account roots; an equally
admissible candidate yields ambiguity. Universe, selection, read-binding, and
compiler-input checkers remain I/O/parser-independent. The selected read owns
immutable digest-verified bytes, exact-replica failover cannot change semantic
value, and the compiler cannot reopen acquisition. B/B+ history and PIT remain
unchanged. No selected-source value, source evidence, review attestation, or
source-selection result grants mutation authority.
