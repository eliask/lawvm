> **Status (2026-08-16):** Current. Normative semantic-integration and release
> contract. It governs current narrative, durable vocabulary, documentation
> placement, commit truth, and the boundary between deterministic checks and
> semantic review.

# Semantic Release Hygiene

Status: current.

Kind: normative process and publication contract.

Authority: `AGENTS.md` §2.11; this document owns the long-form procedure.

Owner: integrating reviewer of record.

Review base: `fda7adddff35fa303c2a8454ebad2282d5709ccb`.

Successor: none.

## 1. Purpose

Semantic release hygiene means that the repository tells one truthful,
present-tense story about the system it actually contains.

“Release” here is broader than publishing a package or tag. A change becomes a
semantic release when it is integrated into canonical history and future
authors may rely on its names, comments, schemas, diagnostics, tests, or docs as
current architecture. Every integration commit therefore receives a bounded
semantic-hygiene review; a public package or milestone additionally receives a
whole-tree release review.

Mechanical cleanliness is necessary but insufficient. A repository can build,
lint, type-check, pass every test, contain no secrets, and still be semantically
unfit because its prose answers a deleted predecessor, its stable identifiers
encode an internal queue coordinate, its commit claims more than its diff, or
its public docs disagree with the canonical owner.

## 2. The canonical-history threshold

Work-in-progress surfaces may use temporary coordination vocabulary. Prompts,
branch names, isolated worktree names, internal queues, model-response
files, review packets, and disposable checkpoint commits may say `X9`, `D3`,
“Packet 0,” or “filter-conservation audit” because those names help people coordinate the work.

An integration-ready change may not require that private context to be
understood. Before the commit enters canonical history, replace orchestration
coordinates with domain meaning or delete the scaffold they named. The final
code and current documentation must read as if a competent maintainer arrived
after the programme ended and never saw its queue.

Private checkpoint commits may retain temporary subjects only when they will be
squashed or reworded before integration. Once a commit is intended to remain in
shared history, its subject and body follow §7.

## 3. Durable vocabulary

A durable name answers “what legal, compiler, evidence, or operational
phenomenon is this?” It does not answer “which roadmap item paid for it?”

The following surfaces use domain names and must not retain an internal task,
packet, lane, agent, prompt, or consultation identifier:

- package, module, class, function, property, enum, constant, and exported API
  names;
- schema IDs and versions, rule IDs, finding/diagnostic codes, residual kinds,
  hash domains, stream IDs, owner names, policy IDs, and normalization-profile
  names;
- CLI commands, flags, output fields, report headings, log/error text, and
  user-visible labels;
- production comments and docstrings;
- test module/function names, fixtures, goldens, snapshots, generated manifests,
  baselines, and ratchet entries that describe the durable contract; and
- current `README.md`, `docs/`, `notes/`, roadmap, changelog, and release text.

The rule is semantic, not a blind regex ban. `X9` may be a genuine provision
label, an externally assigned standard clause, an issue number, or literal
source text. Such a value remains when its external provenance is explicit and
it is not being used as an internal architecture name. Broadly banning every
letter-number token would corrupt legal witnesses and produce false confidence.

A domain name may still state a limitation. Prefer
`EERepealIdentityObservation`, `identity_owner_absent`, or
`replay_authorized=False` to a queue-qualified name such as
`EEX9Report`, `qualifies_for_x9`, or `ee_x9_identity_owner_absent`. The former
survives completion of the task and tells the reader what proposition the value
carries.

If the implementation cannot be named without the queue description, it is not
yet crystallized. Either identify the semantic object and its owner, keep the
work internal, or delete/bank the scaffold in internal notes; do not make
the queue label the architecture.

## 4. Current narrative

Tracked current prose describes the present system, its canonical owners, live
invariants, deliberate limitations, and real residual frontiers. It does not
conduct a conversation with an old implementation.

Production comments and docstrings explain why an invariant or boundary exists,
what the object means, and what it cannot authorize. They do not narrate the
task that introduced it, celebrate a migration, quote a review exchange, or say
“temporary,” “new,” “now,” “still,” “not yet,” or “for the current pilot” when
that wording will become stale merely through the passage of work.

Temporal wording is allowed when time is part of the proposition and an owner
keeps it current—for example a descriptive maturity ledger with a review date,
an explicitly historical release note, or a residual whose missing owner is a
live typed fact. The review question is not whether a tense word appears; it is
whether the statement remains true and owned after the change is complete.

A useful current comment is self-contained. A fresh reader should not need the
deleted class, the original bug report, the implementation plan, or a model
conversation to understand it. Historical rationale that remains important
belongs in the commit body, an issue/reference trailer, or an explicitly
historical record.

## 5. Canonical owners and cutover closure

Each durable contract has one normative owner. Other documents and code
surfaces state only their local implication and link to that owner; they do not
fork the definition.

A canonical cutover is one semantic proposition. Its production change, tests,
schema/diagnostic updates, generated artifacts, public/current prose repair,
predecessor deletion, exports, and ratchets land together whenever separating
them would leave a false intermediate state.

The same change must disposition every predecessor reference in its semantic
cone:

- delete prose and examples that describe only the predecessor;
- rewrite retained prose from the new owner's point of view;
- replace old stable names rather than preserving aliases without a real
  compatibility owner;
- reject obsolete envelopes at ingress when compatibility is not warranted;
- migrate or explicitly discard genuinely retained artifacts; and
- preserve only historical records that are labelled and located as history.

No backwards-compatibility requirement exists merely because a name or schema
was once committed. Compatibility is a product contract with a named consumer,
not sediment. Conversely, deleting compatibility does not permit reusing an old
schema version for a different body: a changed serialized proposition receives
an honest new schema identity even when old readers are intentionally rejected.

## 6. Documentation placement and promotion

Use internal notes for deliberation, audits, consultations, lane queues,
ambitions, blocked-owner dossiers, temporary names, and implementation plans.
These files may preserve the full historical route because they are not the
public current-state contract.

Use `notes/` for mature current architecture, specification, and carefully
labelled descriptive ledgers. Register every new public note in
`notes/SPEC_INDEX.md`. Promotion from internal notes is a rewrite from the
canonical system's point of view, not a file move or lightly edited transcript.
The promoted document states its status, kind, authority, owner, review base,
and successor.

Use `docs/` and `README.md` for the user-facing present system. Use
`CHANGELOG.md`, `RELEASE_*.md`, and explicitly historical case studies for
chronology. A roadmap may name future outcomes but must not masquerade as
implemented architecture.

Model outputs, review reports, benchmark projections, evidence packets, and
internal plans are inputs to judgment. They do not become normative because
they are detailed, checked in, or cited repeatedly.

## 7. Commit narrative

An integration commit subject states one imperative semantic proposition. It
names the outcome a future maintainer can verify from the diff, such as `Bind EE
repeal observations to exact source locators`; it does not say `Implement X9`,
`Finish filter-conservation audit`, `Address review`, or `Continue the roadmap`.

Conventional-Commit `type(scope):` prefixes are optional. Use them only when the
prefix adds real retrieval value; do not let a bucket replace the proposition.

One commit establishes one reviewable proposition. Keep code, tests, generated
metadata, current-doc repair, schema changes, and predecessor deletion together
when they jointly make that proposition true. Split genuinely independent
propositions, not cosmetically different file types.

Add a concise body when the change affects semantic ownership,
parsing/replay/materialization, conservation, identity, authority,
persistence/public schema, canonical cutover/deletion, measured
performance/parity/coverage, or an important nonclaim. Record only facts the
subject, diff, and tests would not reliably preserve:

- why the change is safe or why the previous owner was insufficient;
- what object or phase is now canonical;
- what input/evidence/residual state was conserved;
- what predecessor or compatibility surface was deleted;
- meaningful verification or measured bounds; and
- what the change deliberately does not prove or authorize.

Omit a body for a self-evident mechanical change. Do not fill a template with
ritual headings or paste a test transcript. Task/issue references, when worth
preserving, follow the semantic account as a `Refs:` trailer or link; they do
not substitute for it.

Write the message the way a human reads `git log`, not as a single dumped
paragraph. The subject is one unwrapped line: the proposition, preferably not
much past 72 characters. A slightly longer subject is allowed when an
unbreakable identifier would otherwise be worse truncated; do not wrap the
subject onto a second line.

Separate the subject from the body with a blank line. Wrap body prose at 72
columns. `git log`'s default pretty format indents the body four spaces, so 72
fits an 80-column terminal; that is the Git convention this repository follows.
Do not wrap URLs, commit hashes, or other tokens that become unusable when
broken. A line that exists only to carry such a token may exceed 72.

Use real paragraphs when the body carries more than one kind of fact. A short
single-topic body may be one wrapped paragraph. Why-the-change-is-safe,
verification bounds, and nonclaims are separate paragraphs when they are all
present. Optional labels such as `Verification:` and `Nonclaims:` may introduce
those paragraphs; they are not a required template and must not be filled with
empty prose. Do not glue those facts into one unwrapped wall of text.

This wrapping and paragraphing rule is authoring and semantic-review
hygiene. It is not a wrap-width CI ratchet: line length of English is not an
exact registered token, and a mechanical 72-column gate would punish legitimate
unbreakable identifiers. Reviewers still treat an unwrapped wall as a
changes-required presentation defect on an integration-ready commit.

Example of a body that already has several facts:

```text
Keep compile PhaseResult from acting as a serving owner

Compile still emits generic PhaseResult[list[ResolvedOp]]. That
retained compile artifact is not executable serving authority.

Verification: selected-family deletion, parity, and serving suites
passed.

Nonclaims: those retained surfaces are not deleted; serving stays
withheld.
```

## 8. The semantic review cone

Semantic review covers the exact commit range plus the bounded cone whose truth
the change can affect. Reviewing only changed prose is insufficient.

The cone includes:

1. changed production code, tests, fixtures, schemas, manifests, and docs;
2. definitions and all direct producers/consumers of renamed, deleted, or
   re-owned objects;
3. controlling normative specs and all current docs that name the changed
   contract;
4. ingresses, codecs, stores, projections, and generated artifacts for a changed
   durable shape;
5. predecessor names and task vocabulary across tracked current surfaces; and
6. the proposed commit subject/body against the actual diff and verification.

Expand the cone when a finding shows that ownership or terminology propagates
farther. Do not turn every change into an unbounded full-repository prose audit;
record unrelated pre-existing findings in the relevant ledger and keep the
current proposition honest.

## 9. Semantic review questions

The reviewer answers, with evidence:

1. **Present-system test:** Would a fresh maintainer understand every changed
   current surface without the task queue or predecessor?
2. **Vocabulary test:** Does every durable name describe a domain proposition,
   and have internal lane/packet/task coordinates been scrubbed?
3. **Owner test:** Is there one canonical owner, and do dependants cite rather
   than redefine it?
4. **Plane/authority test:** Does any wording, type, status, or name promote
   evidence, projection, confidence, or a report into legal-state authority?
5. **Accounting test:** Do prose and commit narrative preserve residuals,
   rejected inputs, uncertainty, and meaningful nonclaims?
6. **Cutover test:** Were stale aliases, docs, tests, schemas, examples,
   fixtures, baselines, and generated names deleted or explicitly dispositioned?
7. **Schema test:** Does each changed serialized proposition have an honest
   identity/version and a stated compatibility or rejection policy?
8. **Metric test:** Are performance, parity, coverage, and correctness claims
   scoped to their population, denominator, environment, and evidence?
9. **Commit-truth test:** Does the subject state the actual proposition, and
   does the body preserve the non-obvious reliance facts without overclaiming?
   Is the subject one unwrapped line, and is the body wrapped at 72 columns and
   paragraphed for a human `git log` reader rather than one unwrapped wall?
10. **Negative-space test:** Does the final narrative say what remains absent or
    unauthorized where omission could mislead a consumer?

## 10. Review evidence and dispositions

For a trivial mechanical change, reviewer sign-off in the normal merge record is
enough. For a semantic cutover, public schema/identity change, reliance-sensitive
change, or multi-lane integration wave, record the compact review disposition
and material reliance facts in the implementation or merge commit body. Keep
the working review report and gate output in gitignored `.tmp/reports/`.
Independent review is still required; its outcome alone does not warrant a
tracked report or a separate documentation commit. Track a record only for a
controlling decision, STOP, adjudication, active design, or otherwise
unrecoverable evidence required by a live claim or supported historical root;
name that dependency, following root `AGENTS.md` §2.11.

The review account covers:

```text
Base / head:
Semantic proposition:
Canonical owner:
Reviewed cone:
Task/predecessor vocabulary disposition:
Current-doc and generated-artifact disposition:
Schema/diagnostic/compatibility disposition:
Verification:
Nonclaims and residuals:
Reviewer disposition: clear | changes-required | blocked
```

Findings have three dispositions:

- **changes-required:** the integrated proposition would be false or misleading;
  fix before merge;
- **blocked:** a real owner, compatibility, authority, or publication decision is
  missing; do not improvise it; or
- **advisory:** clarity or style improvement that does not make the current
  proposition false; bank or fix without inflating it into a semantic gate.

Task identifiers in stable machine vocabulary, stale predecessor narration,
contradictory owners, false authority/completeness claims, dishonest schema
reuse, materially false commit narratives, and unwrapped wall-of-text commit
bodies on integration-ready commits are changes-required findings.

## 11. Deterministic checks versus semantic judgment

Deterministic tooling may enforce only exact, mechanically decidable
propositions: valid links, spec-index registration, generated-manifest parity,
known forbidden paths, exact stale-symbol absence, registered schema/rule
vocabularies, package contents, clean history markers, and explicit
no-growth/zero-consumer ratchets.

Do not install a broad `X\d+` ban: legal text, provision labels, standards, and
fixtures can legitimately contain that shape. A task-vocabulary gate is sound
only when it checks an exact registered token in exact stable namespaces or a
known deletion receipt.

General questions—whether prose answers a predecessor, a comment remains true,
a name expresses the right domain concept, two specs contradict each other, a
commit body overclaims, or a commit body is an unwrapped wall rather than
72-column paragraphed prose—require semantic review. An LLM can inspect the bounded
cone and produce useful evidence, but the integrating reviewer remains
accountable for the disposition. LLM output is not a theorem, a CI oracle, a
publication permit, or replay authority.

`scripts/release_hygiene.sh` is deliberately deterministic and offline. Green
output means its mechanical release-safety stages passed; it does not mean the
semantic review in this document passed. Stage 7 additionally validates the
committed distribution/licensing/privacy manifest and checks that the required
semantic-gate inventory needles remain present in CI/release owner files, so a
mandatory gate cannot be deleted while repository checks stay green. Host
branch protection remains an external ops control; it is not simulated by
in-repo GitHub settings.

## 12. Integration and public-release gates

Before an implementation lane returns a commit intended for integration:

1. run the target reproduction and affected mechanical gates;
2. scrub queue/task vocabulary from durable surfaces;
3. repair current prose and generated artifacts in the semantic cone;
4. prepare a truthful semantic subject and any warranted body, wrapped at 72
   columns and paragraphed when it carries more than one kind of fact; and
5. report residuals and nonclaims rather than declaring the programme complete.

Before integrating the commit, the reviewer repeats the bounded-cone review
independently. Self-review and a green lane report are evidence, not sufficient
disposition for reliance-sensitive work.

Before a public package, milestone, or canonical API/schema publication, review
the whole current trust surface: `README.md`, `docs/`, normative/descriptive
`notes/`, public schemas and diagnostics, CLI/API help, generated examples,
release/changelog text, and the integrated commit range since the last public
baseline. Historical ledgers need accurate labels, not present-tense rewriting.

## 13. Definition of done

A change is semantically release-hygienic when:

- its durable vocabulary is domain-owned and free of internal orchestration
  coordinates;
- code, tests, schemas, generated artifacts, and current prose describe the same
  canonical system;
- predecessors and temporary scaffolds are deleted or explicitly retained by a
  named owner;
- compatibility and schema identity are honest;
- the commit states one true proposition, preserves material nonclaims, and is
  written as wrapped, paragraphed `git log` prose rather than an unwrapped wall;
- deterministic gates pass; and
- the semantic reviewer has no unresolved changes-required or blocked finding
  within the change's bounded cone.

Passing this contract says the repository truthfully describes the change. It
does not by itself prove legal correctness, corpus completeness, public
reliability, currentness, or replay authority.
