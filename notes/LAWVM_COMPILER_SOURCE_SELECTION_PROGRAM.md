> **Status (2026-08-24):** Current. Kind: Normative compiler-source-selection
> subowner. Authority: candidate-neutral compiler-source requirements,
> checkpointed candidate-universe closure, total selection, immutable selected
> source sets, exact selected-source reads, currentness separation, and the
> handoff to source compilation under `LAWVM_SEMANTIC_SPINE.md`.
> Owner: LawVM semantic architecture. Review base:
> `286ef17940b665587373336771363d0e96210977`. Successor: none.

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
  -> source-compilation plan
```

Selection precedes parsing. Parser success, operation count, replay success,
oracle agreement, rendered text, and target resolution are forbidden selection
inputs. Once a source revision is selected, read or parse failure is a later
typed frontier; it never authorizes trying a different source.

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
  != availability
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

## 3. Three proposition owners

Compiler-source selection is not one generic resolver object. It contains
three exact propositions joined by references.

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
qualification profile
intrinsic requirement identity
```

Candidate revision, account list position, source-compilation plan root, legal
state, parser output, producer identity, and current time do not enter the
requirement.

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
  availability evidence reference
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
CandidateBytesUnavailable
CandidateRevisionUnavailable
CandidateCorrectionClosureUnavailable
CandidateReviewRequirementUnsatisfied
CandidateUniverseEntryUnavailable
CandidateContradicted
```

There is no `OTHER`, `UNKNOWN`, `FAILED`, or silent `SKIPPED` terminal. Missing
bytes do not remove the candidate row.

Candidate evaluation may inspect exact source identities and roots, work
binding, source function, language/expression metadata, designation,
supersession, availability, correction/review closure, and the selection
policy. It may not invoke parsing, compilation, replay, oracle comparison, or
materialization.

## 9. Per-requirement outcomes

Every required use receives exactly one outcome:

```text
CompilerSourceSelected
CompilerSourceNoEligibleCandidate
CompilerSourceAmbiguous
CompilerSourceUniverseIncomplete
CompilerSourceUnavailable
CompilerSourceContradicted
```

When two candidates remain eligible, source/account sequence, fetch time, URL,
parser success, and oracle agreement cannot break the tie. The outcome is
ambiguous unless an exact designation, withdrawal, correction, supersession,
or other policy-owned fact makes one candidate ineligible.

A pinned policy does not rank candidates. It checks whether the exact named
revision exists and is fit at the selected checkpoint.

## 10. Immutable selected compiler-source set

Logical selected use:

```text
FinlandSelectedCompilerSourceUse
  requirement reference
  source-revision reference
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
   + unavailable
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
variant, work/instrument subject, required source function, source-unit scope,
language/expression role, and qualification profile. It excludes candidate,
checkpoint, policy, producer, clock, and ordinal.

```text
selection_claim_root = H(
  requirement_set_root,
  source_account_checkpoint_root,
  candidate_universe_root,
  selection_policy_root,
)

selected_use_id = H(
  selection_claim_root,
  requirement_id,
  source_unit_revision_id,
)

selected_set_root = H(
  selection_claim_root,
  requirement_set_root,
  canonically ordered selected-use values,
  exact group-relation values,
)
```

Canonical serialization order is `(requirement_id, source_unit_revision_id)`.
Order is encoding-only. A key collision is a contradiction; no ordinal or hash
tie-breaker is invented. No root includes itself or its enclosing artifact.

Operational actors/timestamps belong to producer/run or attestation records,
not semantic requirement/selection identity. Fixed authority booleans are
absent because these types contain no plan-bound attempt, prestate, admission,
transaction, or mutation capability.

## 13. Exact selected-source read and no fallback

Selection identifies a source; it performs no dynamic I/O:

```text
selected source use
  -> SelectedSourceReadRequest
  -> boundary read
  -> SourceReadComputation
       SourceReadProduced(owned bytes)
       | SourceReadUnavailable
       | SourceReadBoundaryFailure
```

The read validates the exact selected use, revision, manifestation, and byte
commitment. A mismatch fails closed. Missing selected bytes are typed
unavailability. The reader cannot choose a substitute, and the selector is not
rerun because reading or parsing fails. An archive or CAS may satisfy the read
only when it proves the exact selected manifestation/content.

## 14. Historical selection and currentness

A selected set at checkpoint `H` remains the selected set for that historical
compilation claim. Later events do not rewrite it.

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

## 17. Independent checker

The Finland checker consumes the checked source account at the exact
checkpoint, candidate-universe account, requirement set, work/function/
correction/review facts, and selection computation. It recomputes:

- requirement identities and requirement-set root;
- candidate-universe membership and candidate identities;
- work/source-function/designation/supersession closure;
- availability and correction/review requirements;
- every candidate disposition and requirement outcome;
- selected-candidate uniqueness and group constraints;
- selected-use/set roots and all conservation laws;
- account root.

The checker may share source identity types, canonical scalar/root primitives,
source-account structure, requirement definitions, and the policy
specification. It may not call the selector's candidate enumeration or
eligibility dispatcher. It may not use network/filesystem, current time,
parser, compiler, replay, target resolution, timeline/PIT, oracle, rendered
output, or the producer's filtered candidate list as proof of completeness.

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
| `SourceSelectionResult` | account membership, availability, comparison flag, and currentness share one carrier | split exact selection, selected-read/checkability, and currentness propositions |
| old `SourceUnit` | transport/evidence and semantic-reading identity coexist | migration predecessor; retire only after each real consumer moves |
| `SourceBundleVersion` | pinned-bundle compatibility input | retain until revision-based selected sets serve the consumer |
| `ProcessAcquisitionContext.acquire` | bytes, source witness, and language/expression facts are already chosen before post-hoc source projections | initial compatibility handoff; it must consume exact selected read and cease choosing/reconstructing source fitness |
| `ReplayPlan.amendment_records` and direct corpus/archive lookup | amendment identifier and source-order orchestration still choose inputs | derive from selected set and source-compilation plan; delete selected-family chooser/fallback at cutover |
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
unanchored `latest`, FI/SV role swap, and historical checkpoint advancement.

## 20. Cutover and predecessor deletion

After the direct source-unit consumer is qualified, delete for the selected
family in the same reviewed cutover:

- direct corpus/archive lookup chosen solely from amendment id;
- fallback to another manifestation/revision after read or parse failure;
- source fitness inferred from staged-read or parser success;
- source fitness inferred from `SourceRole.AMENDMENT`;
- old `SourceUnit` as the selected-family semantic reading identity;
- candidate-specific `SourceUseDeclaration` and duplicate assessment carriage;
- plan-bound `SourceUseOccurrence` and its source-use plan account;
- comparison/display and compiler-source selection sharing one outcome;
- post-hoc source witnesses treated as selection;
- scaffold-only tests.

Retain source account/history, acquisition evidence, source corrections and
deltas, unrelated predecessor consumers, comparison-source selection, report
projections with real consumers, current Finland parser/compiler, compatibility
orchestration, and current B/B+ timelines and PIT.

## 21. Implementation order and stop gates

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
   account/selection/currentness consumer, and post-hoc witness;
2. land the Finland-local candidate-neutral requirement and total-selection
   shadow for both witnesses, with independent checking and no consumer change;
3. add exact selected-source read and prove that failure cannot reselect;
4. make the real amendment source-unit compiler consume that read and delete
   the selected-family predecessor chooser/fallback;
5. make the source-compilation plan consume the immutable selected set;
6. add exact base metadata/structure/payload requirements for the base-origin
   owner;
7. add FI/SV source requirements and alignment without merged identity;
8. migrate correction/review/currentness and dependency invalidation;
9. run a materially different maintained frontend falsifier;
10. promote only the proven common mechanics and retire predecessor consumers.

Stop for review if any implementation:

- names a candidate revision in the requirement;
- needs parser, replay, oracle, materializer, or mutable legal state to select;
- treats a provenance/role label as authority;
- lets an incomplete universe yield a clean set;
- retries another candidate after selected read/parse failure;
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
and no fallback. B/B+ history and PIT remain unchanged. No selected-source
value, source evidence, review attestation, or source-selection result grants
mutation authority.
