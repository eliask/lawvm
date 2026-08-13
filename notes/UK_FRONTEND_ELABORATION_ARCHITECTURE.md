> **Status (2026-06-22):** Current. Kind: Normative (UK target/phase-ownership contract). All 6 companion specs and named CLI families (uk-effects/uk-candidates/uk-manual-frontier) exist; no stale path/§-ref/PEG3 drift.

# UK Frontend / Elaboration Architecture

Status: target architecture for the UK replay frontend.
Kind: frontend contract.

Purpose:

- make UK phase boundaries explicit;
- prevent UK replay work from accumulating as unowned effect-lowering special
  cases;
- preserve the separation between source-only replay, manual-claim replay,
  oracle comparison, and source-pathology adjudication.

Companion specs:

- [SPEC_INDEX.md](SPEC_INDEX.md)
- [CANONICAL_OP_SEMANTICS.md](CANONICAL_OP_SEMANTICS.md)
- MANUAL_COMPILATION_CLAIMS.md
- UK_REPLAY_LIVING_SPEC.md
- [UK_REPLAY_REGIME_CONTRACT.md](UK_REPLAY_REGIME_CONTRACT.md)
- [SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md](SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md)
- [CROSS_JURISDICTION_ARCHITECTURE.md](CROSS_JURISDICTION_ARCHITECTURE.md)

## 1. Problem Statement

UK replay is difficult because legal amendment meaning is distributed across
several source surfaces:

- official effect metadata;
- affecting-act or affecting-SI XML;
- source-parent context around the extracted provision;
- table, schedule, definition, heading, crossheading, and note structures;
- commencement and extent metadata;
- current/oracle publication shape;
- live target statute state.

The architectural mistake to avoid is treating any one of these surfaces as
the whole instruction.

Examples of bad shape:

- effect metadata names a broad target and replay mutates the whole branch even
  though the affecting source only authorizes a table-row or word-level change;
- source payload is flat `BlockAmendment` text but replay treats it as a whole
  schedule replacement;
- oracle overlap improves because replay over-deletes a branch;
- manual or LLM-assisted interpretation is folded into parser fallback instead
  of entering through a validated claim ledger;
- replay recovers target meaning after canonical operations should already have
  been typed.

## 2. Layered UK Architecture

The UK frontend uses the same phase discipline as the cross-jurisdiction
architecture, but its source regime starts from official effect metadata plus
affecting-source XML rather than Finnish-style johtolause.

The intended UK pipeline has five layers:

1. Effect / Metadata Frontend
2. Affecting-Source Payload Extraction
3. Typed Elaboration
4. Canonical Operation Compilation
5. Replay Execution + Invariants

Each layer has a distinct contract.

### 2.1 Effect / Metadata Frontend

Input:

- official effect feed row;
- affected provision metadata;
- affecting provision metadata;
- effect type;
- extent, territorial, prospective, applied, and date metadata.

Output:

- typed effect metadata facts;
- parsed candidate affected targets;
- parsed candidate affecting-source locators;
- explicit uncertainty, staleness, or conflict records.

This layer owns:

- effect-type normalization;
- affected-target metadata parsing;
- affecting-source locator parsing;
- commencement/prospective metadata capture;
- extent/application metadata capture;
- detection of stale, broad, missing, or internally conflicting metadata.

This layer must not decide that broad metadata authorizes broad mutation where
the affecting source is narrower.

### 2.2 Affecting-Source Payload Extraction

Input:

- typed affecting-source locator;
- archived affecting-act or affecting-SI XML;
- bounded source-parent context.

Output:

- source witness;
- typed payload shape;
- source-parent instruction context;
- source-pathology or extraction-frontier records.

This layer preserves, not erases:

- repeal tables;
- schedule tables and list entries;
- definition entries and definition children;
- headings, crossheadings, sidenotes, and notes;
- `BlockAmendment` / `InlineAmendment` carrier shape;
- parent instructions that supply action, anchor, or text-pair context;
- shell/dot-leader/current-vs-enacted source differences;
- missing, reused, overbroad, or insufficient source fragments.

This layer should never smuggle source carrier text into legal payload just to
make replay executable.

### 2.3 Typed Elaboration

Input:

- effect metadata facts;
- affecting-source payload shape;
- source-parent context;
- live target tree;
- current replay/oracle diagnostics where relevant.

Output:

- elaborated typed amendment intents;
- target-resolution certificates;
- mutation-boundary evidence;
- blocking frontier records where evidence is insufficient.

This is the only phase where UK-specific reconciliation belongs.

Examples:

- metadata says `repealed in part`, but the matched repeal-table row authorizes
  only a word-range omission;
- metadata names a broad schedule, but source-owned descendants identify a
  bounded child replacement;
- source substitutes a labelled series and requires `replace + trailing repeal`;
- pseudo-definition metadata needs a definition-entry or child-boundary proof;
- an `appropriate place` insertion needs a non-executable placement claim;
- prospective metadata is stale and needs affecting-provision
  `RestrictStartDate` evidence for PIT replay;
- oracle retains a repealed branch and the correct result is a compare/oracle
  pathology rather than replay mutation.

This phase is allowed to be heuristic only when:

- the heuristic is typed;
- the source witness is explicit;
- the target boundary is declared;
- the mutation boundary is constrained;
- the result emits evidence or an adjudication;
- strict mode can block rather than guess.

### 2.4 Canonical Operation Compilation

Input:

- elaborated typed amendment intents.

Output:

- canonical `LegalOperation` objects;
- non-executable claim templates where proof is insufficient;
- lowering rejection records where no canonical op may be emitted.

By this point, the compiler must have resolved:

- source surface used as authority;
- action family;
- target family;
- payload shape;
- target-resolution certificate where recovery was needed;
- mutation boundary;
- temporal/PIT applicability if the workload is dated.

If those are not resolved, the row belongs in a deterministic-frontier,
manual-frontier, source-pathology, or compare/oracle bucket rather than replay.

### 2.5 Replay Execution + Invariants

Input:

- canonical operations;
- authoritative live tree;
- replay regime and PIT settings.

Output:

- replayed tree;
- invariant failures;
- replay adjudications;
- mutation events;
- compare/oracle classification.

Replay should be boring.

Replay may:

- apply typed ops deterministically;
- enforce target identity and mutation boundaries;
- reject impossible transformations;
- preserve safe over-retention when evidence is insufficient;
- emit replay-visible diagnostics.

Replay must not:

- discover amendment meaning from broad textual fallback;
- widen a child operation into a parent mutation;
- search across strict target roots after a miss;
- use oracle overlap as authority;
- execute manual/LLM claims that have not passed a validator.

## 3. Regime Separation

UK has several related but distinct regimes.

### 3.1 Source-Only Replay

Source-only replay is the default correctness claim.

It may compile executable operations only from:

- official effect metadata;
- archived public source XML;
- deterministic frontend and elaboration rules;
- explicit temporal and extent evidence.

Its score answers:

> What legal state can LawVM prove from public machine-readable source surfaces?

### 3.2 Manual-Claim Replay

Manual or LLM-assisted work may propose a semantic compile claim, but the claim
must enter through an explicit ledger and validator.

Before execution, a claim must prove:

- source witness;
- target witness;
- action family;
- payload identity;
- placement or text-boundary rule;
- mutation boundary;
- temporal and extent applicability where relevant.

Unvalidated claim templates are non-executable review scaffolds.

### 3.3 Compare / Oracle Classification

Oracle shape is a comparison surface, not legal authority.

Oracle overlap may identify:

- retained repeal branches;
- projection-only descendants;
- wrapper differences;
- stale or missing current-state branches;
- presentation or EID-shape artifacts.

Improving oracle overlap is not a sufficient reason to replay a mutation.

### 3.4 Source Pathology

If source evidence is absent, malformed, shell-only, reused as payload, or
insufficient to prove placement, the row belongs in a typed source-pathology or
frontier class.

Typed non-execution is a correct product.

## 4. Phase Ownership For Common UK Failures

Use this table when assigning UK bugs.

| Failure shape | Owning phase |
| --- | --- |
| Effect type is stale, broad, or misleading | Effect / Metadata Frontend |
| Affected target string parses to the wrong legal address | Effect / Metadata Frontend |
| Affecting source locator resolves to a shell or wrong source row | Affecting-Source Payload Extraction |
| Parent instruction supplies the action but the payload row is anonymous | Affecting-Source Payload Extraction + Typed Elaboration |
| Repeal table row authorizes narrower omission than feed type suggests | Typed Elaboration |
| Broad schedule target has flat payload and no descendant coverage | Typed Elaboration |
| Definition entry placement lacks anchor proof | Typed Elaboration / Manual Claim |
| `appropriate place` lacks ordering proof | Manual Claim |
| Canonical op mutates the wrong sibling or parent | Canonical Operation Compilation or Replay, depending on op correctness |
| Correct op targets a missing strict root | Replay / Source Pathology |
| Oracle retains a source-repealed branch | Compare / Oracle Classification |
| Benchmark score drops after removing over-replay | Measurement, not regression |

## 5. Required Evidence Objects

UK frontend work should converge on these reusable evidence objects:

- source witness;
- affecting-source witness;
- source-parent instruction witness;
- payload-shape record;
- target-resolution certificate;
- mutation-boundary proof;
- temporal/PIT applicability proof;
- extent/application proof;
- source-pathology class;
- compare/oracle pathology class;
- manual-claim template with `executable=false`;
- validated claim ledger entry before manual replay.

## 6. Immediate Work Items

The first UK frontend priority is not another replay fix. It is to make existing
UK behavior phase-owned and auditable.

Near-term work:

1. Annotate the major UK lowering/replay diagnostic families with an owning
   phase from this spec.
2. Add a phase-owner field to UK frontend/lowering rejection records where it is
   not already implicit.
3. Ensure `uk-effects`, `uk-candidates`, `uk-manual-frontier`, and broad
   baseline summaries can group residuals by phase owner.
4. Keep manual claim templates non-executable until a validator emits canonical
   operations and provenance.
5. Prefer adding source-pathology or manual-frontier classes over speculative
   replay mutation when phase evidence is incomplete.

## 7. Non-Goals

Do not copy Finland's johtolause grammar into UK.

Do not promote UK drafting habits into core without a second consumer.

Do not treat source-only and manual-claim replay as one score.

Do not use oracle overlap to justify replay mutation.

Do not solve missing phase ownership by adding broad executor fallback.

## 8. Practical Summary

The UK target architecture is:

- effect metadata frontend for official feed facts;
- affecting-source extraction for public XML witness and payload shape;
- typed elaboration for source/metadata/live-state reconciliation;
- canonical ops only when target, action, payload, temporal applicability, and
  mutation boundary are proved;
- replay as deterministic execution with invariants;
- non-executable claim templates and typed frontier classes for the rest.

This keeps UK hard cases source-faithful without letting the implementation
become a pile of unowned special cases.

## 9. Frontier snapshot (2026-08-04)

The source-first hard canary (`ukpga/1970/9`, replay with source closure,
effect-accounting, and guard-liveness gates) currently emits 2,255 operations;
1,850 are classified as deterministically frontend-supported, 28 as manual
compile candidates, and 66 as source-insufficient.  The replayed commenced
structural-coverage score is 79.6% (up from 40.8% enacted baseline), with no
regression and 94.8% text similarity on common eIds.  These scores are
diagnostics, not a definition of legal correctness.

The recent grouped repeal-table recognizer and source-owned table-carrier
recovery are source-owned: grouped column-entry clauses lower to bounded
per-entry text repeals, and an explicit ``section … Table`` marker may admit a
unique nested table/cell only after replay proves that shape.  The v27 canary
still has 48 blocking lowering rejections and no score increase (the historical
preimage is the limiting factor, not table geometry).  Its typed replay
residuals are 133 unresolved table-entry inline attempts (96 live-cell
preimage misses, 25 source-deictic preimage misses, and the rest ambiguity), 28
table-row position gaps, 8 genuine table-shape gaps, 487 target
placement/lineage gaps, and 153 missing-root-parent shape gaps.

The next deterministic family is the table-entry inline/row preimage chain:
recover an exact source anchor and live cell/row boundary, emit a witness, and
leave the operation withheld when the preimage is not unique.  The 21
`appropriate place` table inserts remain a manual-claim frontier; they must not
be auto-placed from current text or oracle order.  Placement/lineage and
historical root-parent families follow after the table preimage work.

The v27 migration-wire canary is neutral on replay output (79.6% commenced
structural coverage and 94.8% common-eId text similarity, unchanged from v26).
The normal UK replay and conserved-apply seams now expose the newly emitted
`MigrationEvent` suffix to core timeline/lineage consumers; production tests
cover direct, conserved, and pipeline entry points.  This closes only the
wire/reachability gap.  Dated persisted lineage, same-label repeal/reinsert
pairing, native-versus-migrated collision handling, and no-revive semantics
remain explicit frontier work rather than inferred from addresses.

The v28 target-placement canary remains neutral as well (79.6% commenced
structural coverage, 94.8% common-eId text similarity, 2,255 operations, and
the same 487 placement observations).  The placement probe now compares the
full typed path after case/whitespace normalisation, so presentation-only
spelling differences cannot be misreported as lineage; every surviving v28
witness has a genuinely different enclosing route.  This is an accounting
correction, not replay authority or a score-improvement claim.  The next
source-proved closure remains exact table preimage/row recovery, followed by
historical effect-chain acquisition for missing-root-parent targets.

The v32 source-chain canary (2026-08-04) promoted four authored, source-pinned
claims for the TMA 1970 stream into the ordinary compiler: three one-section
insertions, including one whose effective date is proved by a separate appointed-
day order, and one whole-section substitution carrying the ordered ``8, 8A, 9``
payload.  The primary affecting-act XML remains the mutation authority; a
delegated commencement source is accepted only as a typed date witness.  Claims
whose archived source is unavailable remain withheld and emit the normal source
acquisition rejection rather than silently lowering.

With those claims admitted, the same source-closed hard canary emits 2,261
operations, reaches 80.1% commenced structural coverage (77.8% before filtering)
and 94.9% common-eId text similarity, versus 79.6% / 94.8% at v31.  The
missing-root-parent shape gap falls to 98; the 48 blocking lowering rejections
remain visible.  Source-closure, effect-accounting, and guard-liveness gates all
pass, so the small score increase is evidence of a proved family, not an oracle
alignment shortcut.  The next source census is the 20-series substitution chain
(Finance Act 1976 s.57/Sch.6) and other exact parent insertions (notably the
Finance Act 1989 43A/43B family); the table-entry/row preimage family remains the
largest deterministic replay frontier and must be closed in parallel.

### v33 table-preimage census (2026-08-04)

The v33 table seam now carries source-owned row-anchor normalizations through
the typed selector: an explicitly named ``principal Act`` may bind to the
affected title, ``that Act``/``that Schedule`` may bind only to a preceding
same-container statutory witness, and a distributed row's trailing ``, and``
is stripped only when the source grammar proves a coordinated sibling.  The
normalized anchor, original source spelling, witness, and rule id are retained;
replay still requires one exact live row/cell and emits a nonblocking
observation only after a unique splice.  Inline table-cell aliases use the same
source-deictic witness discipline.  Production-path tests cover principal and
deictic rows, inline deictic cells, duplicate anchors, absent witnesses, and
the full schedule compiler (1,363 tests).

The bounded source-first hard canary remains deliberately neutral at 2,261
operations: 80.1% commenced structural coverage (77.8% unfiltered), 94.9%
common-eId text similarity, 48 blocking lowering rejections, 133 unresolved
inline table-entry attempts, 28 unresolved row inserts, and 8 table-shape gaps.
The three motivating real rows (TMA 1970 s. 98 anchors for section 234,
regulations under section 333, and section 375(5)) now carry exact source
witnesses but remain `entry_not_found`: the enacted 1970 table predates those
ICTA-era rows, and the archived effect stream does not contain the historical
1988 insertions that would create their preimages.  This is a source-closure /
historical-table-row frontier, not permission to fall back to the current
consolidation or to infer a row from an oracle.  The next highest-yield seam is
therefore an authored, source-pinned historical table-row claim family (or
acquisition of the missing 1988 source/effect chain), followed by genuine table
shape and target-placement/lineage gaps.

### v37 historical table-chain claim (2026-08-04)

The first historical-table claim is now source-executable.  The archived
enacted XML for Income and Corporation Taxes Act 1988, Sch. 29 para. 9 is pinned
by SHA-256 and proves that a complete structural ``Table`` was substituted for
the table in TMA 1970 s. 98; s. 844(1) and the Act date are retained as the
commencement witness.  Validation requires the exact source provision,
instruction snippet, table shape, target ``section:98/subsection:table``, and
the separate commencement-source bytes.  A failed or duplicate claim remains
withheld with a typed receipt.

The ordinary effect compiler still emits the claim's logical target.  A
lowering seam then carries the exact parsed ``IRNodeKind.TABLE`` payload and a
source-pinned selector, including the original rewrite witness, so
``source_text_only`` authority does not mistake the prepared operation for an
unwitnessed fallback.  Replay resolves only the uniquely existing physical
descendant table under section 98, replaces it in place, preserves its
subsection/paragraph carriers and eId, and declares the physical table and
parent paths.  Zero or multiple descendant tables are blocking unresolved
receipts; replay never inserts a pseudo ``subsection:table`` sibling.

The v37 source-closed canary therefore emits 2,262 operations and passes source
closure, effect accounting, and guard-liveness.  It remains 80.1% commenced
structural coverage (77.8% unfiltered) and 94.9% common-eId text similarity:
the claim closes a source-faithful historical replay gap without claiming an
oracle-alignment improvement.  The residual frontier is still explicit—125
unresolved inline table-entry preimages, 28 row-position gaps, 8 table-shape
gaps, 510 target-placement/lineage observations, and 98 missing-root-parent
shape gaps.  The next totality work should repeat this promotion chain for the
remaining source-proved table preimages and historical parent chains, then
separate deterministic parser/replay gaps from manual-compilation and
oracle-suspect classifications.

### v46 historical parent-chain closure (2026-08-04)

The next four source-pinned parent-chain claims are now admitted through the
ordinary compiler, not replay-side patches.  Primary enacted XML proves
Finance Act 1984 Sch. 22 para. 1 (the ordered ``4, 4A`` substitution), Finance
Act 1986 Sch. 9 para. 22 (``47B`` insertion), Debtors (Scotland) Act 1987 Sch.
4 para. 2 (the ordered ``63, 63A`` substitution), and Finance Act 1988 s. 129
(``97A`` insertion).  The two substitutions retain their source action family;
the normal lowering emits only the necessary missing-parent insert alongside
the source-prescribed replacement.  Each claim carries its enacted-date and
content hash witness, and validation remains strict-rejectable.

With the six historical claims added across v45/v46, the source-first hard
canary emits 2,286 typed operations.  Commenced replay structural coverage is
80.7% and raw all-effects replay is 81.5%; common-eId text similarity is
95.1%.  Source-closure, effect-accounting, and guard-liveness all pass.  The
five remaining root-parent gaps in v45 are now zero, which is a source-chain
closure result for this canary, not an oracle-alignment or whole-jurisdiction
completion claim.

The residual ledger is still the roadmap: 48 blocking lowerings; 125 table
inline preimage gaps, 28 table-row preimage gaps, and 8 table-shape gaps; 546
target-placement/lineage observations; 43 missing-parent/grandparent gaps and
67 absent-sibling-range gaps; 28 manual-compilation candidates; 80
source-insufficient effects; 110 application-by-reference effects outside the
replay scope; and one source/feed target conflict.  The next deterministic
promotion should close exact table preimage/row chains, then physical
placement/lineage and remaining historical parent chains.  Only after those
proof-backed seams are exhausted should the manual frontier (appropriate-place
placement, savings and exceptions, contingent commencement, cross-act
precedence, and genuinely underdetermined table/word boundaries) be compiled
through owned claims.  Non-textual and out-of-scope effects remain explicit
residuals rather than guessed mutations.

### v50 source-owned table citation-prefix preimages (2026-08-04)

The table-cell citation-prefix family is now wired through every production
lowering seam, including the direct column-entry omission and repeal-table
paths that bypass generic selector preparation.  A selector may carry the
prefix only when elaboration has a typed source witness for the named
singular section/paragraph; replay then requires one full-cell match, a
delimiter-safe boundary, and (when the source names a Schedule) the same
Schedule context.  The matcher records the source spelling, live preimage,
stem, context, rule id, and candidate count.  Plural/list citations,
unwitnessed selectors, mismatched labels, and mismatched Schedules remain
unresolved.

The v49 source-first canary closed 12 previously blocking inline preimages
(125 to 113) and emitted 14 nonblocking alias observations (two existing exact
aliases plus 12 citation-prefix matches); v50 repeated the run after the
Schedule-context guard and retained the same source-faithful result without
the previously observed over-broad ``paragraph 7`` cross-Schedule candidate.
The canary remains 2,286 operations, 80.7% commenced / 81.5% raw replay
structural coverage, and 95.1% common-eId text similarity; source closure,
effect accounting, and guard-liveness all pass.  This is a bounded preimage
classification, not an oracle-alignment shortcut or a claim that UK law is
complete.  The next deterministic frontier is the remaining exact inline/row
preimages and their historical table chains, then physical placement/lineage
and missing parent chains; manual savings, exceptions, contingent
commencement, and genuinely underdetermined boundaries remain typed residuals.

### v51 source-owned whitespace-elision preimages (2026-08-04)

The ordinary text-patch lane now has one additional, deliberately narrow
recovery: when XML serialization elides a source whitespace boundary, the
typed selector may match exactly one target-local span whose non-whitespace
characters are identical.  The resolver is boundary-checked and rejects
punctuation changes, case/word changes, non-default occurrence selectors, and
ambiguous candidates; replay emits the registered
``uk_replay_text_match_whitespace_elision_normalized`` observation with
``strict_disposition=record``.  It is therefore a source-surface repair, not a
raw-text semantic fallback.

The real Finance Act 1998 ``section 94(6) above`` → ``section 94(6)above``
operation is covered end-to-end, along with the negative punctuation and
duplicate-candidate witnesses.  On the v51 source-first hard canary this
closed five deterministic text misses (the normalized-preimage residual fell
from four to one); the run remains 2,286 operations, 80.7% commenced / 81.5%
raw replay structural coverage, and 95.2% common-eId text similarity.  Source
closure, effect accounting, and guard-liveness still pass.  The remaining
text drift is not presumed recoverable: exact source chains, placement/lineage,
historical table rows, and manual/frontier claims remain the next promotion
targets.

### v52 source-owned table-row anchor preimages (2026-08-04)

The table-row insertion resolver now preserves one more source-proved
distinction in the ``column_entry`` family.  When elaboration carries an
explicit table/column payload and a source anchor, a cell whose surface begins
with that anchor at a legal delimiter is preferred over an explanatory cell
that merely contains the same citation.  Exact-cell and bounded-prefix matches
share the same source-owned rank; two preferred cells remain ambiguous and
blocking.  The preference is target-local, cached, and emits
``uk_replay_table_entry_row_anchor_prefix_exact_resolved`` with the selector,
match mode, and insertion index.  It never broadens a target, converts an
action family, or authorizes a duplicate.

The synthetic suite covers the explanatory-cell collision and the duplicate
preferred-anchor negative witness.  The real ``ukpga/1994/9`` effects for the
TMA 1970 s. 98 table now replay after the exact ``regulations under section
602`` entry rather than blocking on the longer explanatory cell.  In the v52
source-first hard canary, unresolved table-row insertions fell from 26 to 24;
the run emitted seven bounded-anchor observations and two additional typed row
effects.  Source closure, effect accounting, and guard-liveness remain PASS;
coverage is unchanged at 80.7% commenced / 81.5% raw replay and 95.2%
common-eId text similarity.  Remaining row misses are mostly historical
preimage chains, absent table carriers, or source-insufficient placement
claims, so the next deterministic promotion is to classify those witnesses
before considering any further resolver recovery.

### v53 qualified ``regulations under`` row preimages (2026-08-04)

The same source-owned alias seam now recognizes the qualified regulatory-row
form ``regulations under section N of [Act]``.  Older enacted tables commonly
retain only ``regulations under section N;``; the parser carries the bounded
``regulations under section N`` stem only when the source-parent conjunction
witness is present.  Replay still requires a delimiter-safe, unique physical
row, records the stem and match mode in the alias observation, and rejects
near labels such as ``section 333A``.

The real Finance Act 1995 s. 98 row now resolves against the enacted TMA row.
The v53 hard canary reduces unresolved table-row insertions from 24 to 23 and
raises source-alias observations from two to three, with no score change or
new blocking diagnostic.  Source closure, effect accounting, and guard-
liveness remain PASS (80.7% commenced / 81.5% raw replay; 95.2% common-eId
text similarity).  The remaining row residuals are still dominated by absent
historical preimages/carriers and underdetermined placement, not evidence for
a broader text search.

### v54–v57 source-owned table geometry and historical citation preimages (2026-08-04)

The next table-chain seam stayed source-owned at every phase boundary.  v54
recovered a unique descendant table and an explicit first/second-column
witness from the source-parent instruction; v55 converted only the
`entry_group_heading`/whole-row payloads that carried that witness, preserving
the original mode and emitting a typed conversion finding.  This closed the
1998 first/second-column rows whose live table cells are ordinary two-column
entries rather than headings.  v56 then admitted the exact affected-title
deictic correspondence `Part III of the Taxes Management Act 1970` → `Part III
of this Act`, and v57 added the delimiter-safe `Schedule 13` citation stem for
the 1996 instruction naming `Schedule 13 to the Taxes Act 1988` while the
1988 table preimage is `Schedule 13;`.  A stem is only a typed source witness;
replay still requires one unique target-local cell and rejects `Schedule 13A`
or duplicate preferred cells.

The source-first hard canary remains source-closed, effect-accounting-clean,
and guard-live: 2,286 typed operations, 80.7% commenced / 81.5% raw
structural replay coverage, 95.2% common-eId text similarity, and 64.8s wall
time at ~2.5GB RSS.  The deterministic table-row residual fell from 16 to 13
and source-alias observations rose to 18; the headline score did not move,
which is expected because these closures repair a small historical chain in a
large amended statute.  The remaining row residuals are chiefly absent
historical preimages, duplicate/ambiguous table carriers, and genuinely
unresolved source references; no oracle text was used to authorize replay.

v58 propagated the same parent-table witness when the child selector had
already been recognized as a `relating_entry`.  The unique descendant carrier
is now admitted only when the source-parent section witness is present; zero
or multiple descendant tables remain blocking.  The real 2010 `section 647`
row closes through this seam.  The hard canary remains at 2,286 operations and
80.7% commenced / 81.5% raw structural replay (~58.7s wall at ~2.5GB RSS), while unresolved row inserts
fall from 13 to 12 and all source-closure, effect-accounting, and guard-liveness
gates stay PASS.

### v60 physical timeline projection and adjudication ownership (2026-08-04)

The UK fold already records a replay-owned physical snapshot when a source
target is uniquely resolved below an enacted transparent wrapper such as
`part:PART I`.  The timeline-invariant probe now consumes that evidence only
when one snapshot matches one source operation and its physical path is a
strict wrapper extension whose suffix is the typed source path.  Wrapper-root
snapshots and ambiguous matches remain on the original operation stream, so
the probe never broadens a target or chooses by iteration order.  This is a
projection repair: the replayed IR and source operation authority are
unchanged.  A wrapped-Part synthetic regression and the production physical
snapshot suite pin the seam.

The source-adjudication ledger also now owns the timeline-invariant and
per-operation mutation-boundary probe kinds explicitly.  They are classified
as replay-bug evidence (real core invariant debt), rather than disappearing in
`unknown`; commencement-totality and flattened-sublist lint observations are
owned as nonblocking observations.  The v60 source-first hard canary remains
source-closed, effect-accounting-clean, and guard-live: 2,286 typed operations,
80.7% commenced / 81.5% raw structural replay coverage, and 95.2% common-eId
text similarity.  Robust timeline findings fell from 1,566 to 1,466
(timeline-without-IR 474→406, IR-without-timeline 214→180,
active-descendant materialization 778→757); the remaining findings stay
visible, including content mismatches and precedence overlaps.  The run has
zero unknown replay adjudication kinds, with 2,373 replay-bug, 390
source-shape, 99 text-surface, and 3,143 nonblocking observations.

### v61/v62 source-owned split-reference table substitutions (2026-08-04)

The UK table parser now owns the source grammar ``for the references to A and
B ... substitute C`` when the enacted table stores A and B as separate
physical cells.  A validated reference-group selector preserves the
Act-qualified source wording as evidence, carries the singular citation stems
and exact target column as typed scope, and lowers one all-or-nothing
``unique_relating_cells`` text operation.  Replay must resolve every named
cell in that column and verify the non-empty whole-cell preimage before any
mutation; a missing or duplicate anchor leaves every cell unchanged with the
original typed operation and a blocking residual.  The source/manual-frontier
classifier recognizes the new lowering rule as deterministic support only after
the typed op exists and no blocking lowering record remains.

The real Finance Act 1995 Sch. 17 para. 23 operation on TMA 1970 s. 98 now
replaces both ``section 669;`` and ``section 680;`` with ``section 660F`` while
leaving the second column untouched.  Synthetic positive, missing-anchor, and
full-column-scope regressions plus the archive-backed real witness cover the
promotion.  The v62 source-first hard canary remains source-closure-,
effect-accounting-, and guard-liveness-clean: 2,286 typed operations, 80.7%
commenced / 81.5% raw structural replay coverage, and 95.2% common-eId text
similarity.  The split-reference residual closes one table inline gap (112 →
111) and one source-shape row (390 → 389); all remaining observations stay
typed, including 2,374 replay-bug, 389 source-shape, 99 text-surface, and 3,144
nonblocking adjudications.  This is a bounded source-family closure, not an
oracle-alignment or whole-UK completion claim.  The next high-value seam is
the missing historical table-effect chain (especially early row insertions),
followed by physical placement/lineage and the still-observed timeline and
mutation-boundary invariants.

### v63 source-pinned omitted historical table effects (2026-08-04)

The historical-table frontier now has a separate ``historical_table_effect``
claim family for affecting Acts whose enacted XML is archived but whose
``changes`` feed rows are absent.  The claim validator requires the exact
source hash and document identity, one explicit ``s. N Table`` target, an
owned source provision, a construction-specific witness (one structural row
payload or one quoted inline substitution), and a dated commencement snippet.
Only the admission gate emits a normal ``UKEffectRecord``; the existing table
lowerer, authority filter, replay conservation, and physical table resolver
remain unchanged.  Invalid hashes, targets, source shapes, dates, and
duplicates are retained as typed receipts and cannot mutate replay.

The first authored real witnesses are Finance (No. 2) Act 1992 s. 28(4) (an
omitted second-column row insertion) and Sch. 11 para. 4 (an omitted
second-column cell substitution) against TMA 1970 s. 98.  Both validate from
the local enacted archive and enter the ordinary compiler; the synthetic suite
also pins instruction/payload separation, negative target/hash witnesses,
strict withholding, and no instruction-text leakage into the inserted row.

The v63 source-first hard canary is source-closure-, effect-accounting-, and
guard-liveness-clean with 2,288 operations (up from 2,286), 80.7% commenced /
81.5% raw structural replay coverage, and 95.2% common-eId text similarity.
The two admitted effects close two table-inline residuals (111 → 109) and
reduce source-shape adjudications (389 → 387); all remaining residuals stay
typed, including 2,377 replay-bug, 387 source-shape, 99 text-surface, and
3,150 nonblocking observations.  This is a source-witnessed feed-gap repair,
not permission to infer other missing rows; the next table frontier is to
catalog additional omitted source provisions and promote them only when this
same proof shape holds.

### v65 historical table-row lowering seam (2026-08-04)

The historical-table family now carries typed witnesses for direct-text
``BlockAmendment`` payloads as well as structural rows and inline patches.  A
bounded source-parent production covers the common older drafting form
``in the second column in the Table ... there shall be added at the end``;
the row selector preserves the column and final-entry scope and emits a
normal row operation.  A second production covers ``in each column, before
“anchor” there shall be inserted``.  Both are source-parent recoveries: the
parent wording supplies placement, while the child payload supplies only the
cell text.  The synthetic full-pipeline regression and the real Finance Act
1990 s. 28(2) witness prove the seam; no instruction text is admitted as
payload, and unsupported multi-column or word-append forms remain residuals.

The authored dossier now contains twelve exact historical table claims across
Finance Acts 1988–1992.  Ten lower to ordinary typed operations; after the v66
promotion, eleven lower and one remains a source-valid lowerer-frontier claim
(the first/second-column shared-anchor form).  Its effect is conserved and its
non-execution is visible rather than guessed.  The v65 hard canary is
source-closure-, effect-accounting-, and guard-liveness-clean with 2,296
operations, 80.7% commenced / 81.5% raw structural replay coverage, and 95.2%
common-eId text similarity.  Blocking lowerings fall 55 → 50 and table
instruction rejections 32 → 28; the headline score is unchanged because
these rows affect table content rather than provision identity.  The remaining
table residuals and the one source-valid frontier claim are the next bounded
promotion targets; this is not an oracle-alignment or whole-UK completion
claim.

### v66 historical each-column final-words lowering (2026-08-04)

The exact historical wording ``The words “X” shall be added at the end of
each column`` is now admitted through a named source construction,
``uk_effect_table_each_column_final_words_row_insert``.  It is deliberately
not a generic word-append fallback: the enacted clause must carry one quoted
payload, name the affected table, and use the final-entry/every-column
construction.  The selector lowers it to the existing typed each-column row
operation, whose replay geometry expands one source cell to every physical
table column only after resolving one unique table carrier.  The source
instruction remains evidence; only the quoted words become payload.

The Finance Act 1989 s. 57(2) archive witness now compiles and replays, with
synthetic positive, strict/negative claim, and no-leak coverage.  The v66
source-first hard canary remains source-closure-, effect-accounting-, and
guard-liveness-clean: 2,297 operations, 80.7% commenced / 81.5% raw
structural replay coverage, and 95.2% common-eId text similarity.  Blocking
lowerings fall 50 → 49; the table-target unsupported pathology falls 31 → 30
and the manual table-entry frontier 9 → 8.  The headline score is unchanged,
as expected for a table-content mutation.  The first/second-column shared
anchor claim remains withheld until its multi-column cell scope is proven;
this seam does not authorize that broader construction.

### v67 historical first/second-column shared-anchor lowering (2026-08-04)

The remaining authored historical-table witness is now admitted through the
named source construction
``uk_effect_table_first_second_columns_row_insert``.  The enacted wording
``there shall be inserted in the first and second columns, after the entry
relating to A`` is joined to its owned ``UnorderedList`` child payload; the
parent supplies placement and the child supplies only the new entry text.
The lowered carrier records the exact selected column set ``(1, 2)`` rather
than widening to ``each_column``.  Replay requires one table carrier whose
first and second cells both contain the typed anchor, then expands the row to
the table's physical width: selected cells receive the payload and every
unselected cell is blank.  A missing or mismatched selected anchor blocks the
operation atomically, so a third column cannot be changed by coincidence.

The Finance Act 1990 Sch. 5 para. 15 archive witness now compiles through the
ordinary source-authorized path, and synthetic replay proves the selected
scope.  The hard canary still records a typed ``entry_not_found`` residual for
this historical operation because the replay-time table preimage does not
contain the two-cell anchor; that is a replay-state/preimage frontier, not a
reason to widen the selector.  Synthetic positive, selected-scope/no-widening,
anchor-mismatch, and archive-backed real lowering regressions cover the seam;
the official consolidation is not used as authority (it does not contain the
historically inserted ``477A`` text).  The v67 source-first hard canary is
source-closure-, effect-accounting-, and guard-liveness-clean with
2,298 operations, 80.7% commenced / 81.5% raw structural replay coverage,
and 95.2% common-eId text similarity.  Blocking lowerings fall 49 → 48 and
the table-target unsupported pathology falls 30 → 29; the headline score is
unchanged, as expected for a table-content mutation.  The twelve authored
historical table claims are now all either lowered or explicitly rejected by
their typed proof gates; one remains replay-preimage-blocked in the hard
canary, and remaining table residuals are broader corpus source families, not
an unowned dossier claim.

### v68 independent selected-column table placement (2026-08-04)

The v67 replay residual was a geometry error, not a missing source witness.
Finance Act 1990 Sch. 5 para. 15 names the first and second columns, but the
``regulations under section 476(1)`` anchor occupies different physical rows
in those columns after the Finance Act 1988 table substitution.  A single
shared-anchor row would therefore be an invented scope.  The typed replay
carrier now resolves one unique anchor plan per selected column, requires all
plans before applying any mutation, and splices a payload row at each physical
position while blanking every unselected cell.  Equal positions are grouped;
distinct positions remain distinct rows.  Missing or duplicate anchors block
the whole operation.

The archive-backed 1988→1990 chain now replays the ``477A`` entry in exactly
the two independently named columns, with no oracle alignment.  Synthetic
positive, selected-scope/no-widening, and missing-anchor regressions plus the
real chain witness cover the seam.  The v68 source-first hard canary remains
source-closure-, effect-accounting-, and guard-liveness-clean: 2,298 typed
operations, 80.7% commenced / 81.5% raw structural replay coverage, and 95.2%
common-eId text similarity.  The row-insert residual falls 14 → 13 and
source-shape adjudications 387 → 386; the headline is unchanged because this
is table-content placement.  The authored historical claim is no longer
replay-preimage-blocked; the remaining 13 row residuals are independent
corpus families.

### v69 source-owned regulations citation-prefix preimages (2026-08-04)

The existing typed statutory-prefix resolver now also admits the singular
``regulations under section/paragraph N`` form for source-owned table-cell
omissions and substitutions.  The source selector must carry a table/source
witness and a legal action; replay still requires one unique live cell and a
delimiter-safe stem, so plural citation lists and near labels such as
``section 42AA`` remain unresolved.  No raw prose is consulted after the
selector waist, and the source Act suffix is retained as evidence rather than
treated as payload.

The real Income Tax Act 2007 Sch. 1 para. 260(8)(a) witness now compiles and
replays ``regulations under section 42A of ICTA`` against the live table's
``regulations under section 42A;`` cell.  Synthetic positive, near-label
negative, binding, and blocking/unresolved coverage accompany the archive
witness.  The v69 hard canary remains source-closure-, effect-accounting-, and
guard-liveness-clean with the same 2,298 operations and 80.7% / 81.5% / 95.2%
fidelity metrics.  Inline table-cell residuals fall 107 → 76 and source-shape
adjudications 386 → 355; the score is unchanged, as expected for table text.
Resolving those 31 formerly blocked operations also exposes 31 pre-existing
physical-target mutation-boundary observations (wrapper paths such as
``part:PART X``); they remain visible replay-bug evidence and are the next
core target-path/lineage seam, not a reason to widen the cell selector.

### v70 stable descendant identity for UK mutation-boundary accounting (2026-08-04)

The physical-path seam is now owned in the shared changed-path accountant.  A
duplicate anonymous wrapper (the common enacted ``p1group`` shape) may be
paired across persistent IR snapshots only when its direct shape is unchanged
and its nearest explicit ``id``/``eId`` sequence is unique and unchanged.
The IDs are accounting evidence, not a new legal address or replay selector;
missing, malformed, repeated, reordered, or suffix-ambiguous identity keeps
the conservative parent-path finding.  This removes the temptation to declare
the whole ``Part`` as a recovery region merely because a source-owned table
cell sits below a transparent wrapper.

The production UK replay regression drives the source-owned statutory-prefix
table-cell deletion through two anonymous ``p1group`` siblings and confirms
that the mutation remains accounted at the physical section path.  A matching
no-ID regression still emits the typed per-op boundary finding, and core tests
cover both ``id`` and ``eId`` plus repeated-ID rejection.  The v70 hard canary
is source-closure-, effect-accounting-, and guard-liveness-clean with 2,298
operations, 80.7% commenced replay coverage / 81.5% raw structural replay
coverage, and 95.2% common-eId text similarity.  The typed physical-target
binding count remains 1,755, while conservative per-op mutation-boundary
findings fall 945 → 267 (678 false parent-path reports removed).  Legal
operation admission and all fidelity metrics are unchanged; this is an
accounting-only correction that makes existing evidence precise, not a widening
of replay authority.

### v71/v72 replay-owned physical leaf timeline projection (2026-08-04)

The UK replay snapshot projection now follows the exact mutation-site path
through repeated anonymous ``p1group``/crossheading carriers instead of
rejecting it at the first ambiguous intermediate wrapper.  The projection
admits a leaf only when the replay-owned path yields exactly one terminal IR
node; duplicate terminal leaves remain unresolved.  This is a proof-carrying
projection repair, not a target resolver or a replay mutation.

The snapshot target is then reduced to the core timeline address waist by
dropping only *unlabeled* transparent wrappers.  The physical payload and the
full path remain in the replay evidence/op-id, while the timeline key matches
the canonical ``part/section`` (or descendant) address emitted by
``core.timeline_addresses``.  Labeled wrappers and every legal node remain
explicit; no ambiguous terminal path is selected by iteration order.

Synthetic production-path tests cover repeated anonymous carriers, duplicate
terminal rejection, canonical timeline projection, and the existing flat/
wrapped insert lanes.  On the v72 hard source-first canary, legal replay and
effect admission are byte-stable: 2,298 operations, 80.7% commenced / 81.5%
raw replay structural coverage, 95.2% common-eId text similarity, and
source-closure, effect-accounting, and guard-liveness all PASS.  Timeline
invariant observations fall 1,466 (v70) → 1,050 (v72), including
``timeline_without_ir`` 406 → 51 and ``ir_without_timeline`` 180 → 95;
the remaining active-descendant, shadow, content, and precedence findings stay
typed and visible.  The 546 target-placement witnesses and 267 conservative
mutation-boundary findings remain evidence frontiers, not silently widened
authority.  No official-consolidation text is used to authorize this
projection.

### v73 independent each-column table-entry placement (2026-08-04)

The source construction "in each column, before/after the entry relating to
X" now has an explicit typed placement witness,
uk_effect_table_each_column_entry_independent_anchor. Earlier replay treated
each_column_entry as one physical row whose every cell had to contain the
anchor. That is not the UK table model: each column is an independent ordered
list, and the source may name one anchor in each column at different physical
rows. The resolver now proves exactly one anchor plan per live column, groups
equal insertion positions, and emits separate blank-carried rows for distinct
positions. A missing or duplicate anchor in any column blocks the entire
operation; no sibling column or unmentioned cell is widened by coincidence.

Synthetic production-path tests cover split-row placement, duplicate-anchor
strict blocking, unchanged same-row behavior, and payload/no-instruction
leakage. The archive-backed 1988 table-chain -> Finance Act 1990 s. 28(2)
witness now replays "regulations under section 326C" into the two named
columns at their distinct source-ordered positions. The same seam also closes
the later Finance Act 1998 "section 333B" each-column insertion. The v73
source-first hard canary remains source-closure-, effect-accounting-, and
guard-liveness-clean with 2,298 operations, 80.7% commenced / 81.5% raw
structural replay coverage, and 95.2% common-eId text similarity. Blocking
table-row replay residuals fall 13 -> 11 and source-shape adjudications
355 -> 351; legal operation authority remains source-only and no oracle text
is consulted.

### v74 distinct first/second-column table payload accounting (2026-08-04)

The UK table row lane now carries a typed ``column -> anchor`` witness for the
construction ``after the entry in the first column ... and after the entry in
the second column ..., there shall, in each case, be inserted``. Unlike the
shared-anchor form, each selected column is resolved independently; a single
direct ``Text`` child of a ``BlockAmendment`` is admitted only for this exact
source construction and is lowered into one source-owned row payload. The
replay seam still requires one unique physical anchor per named column,
preserves unmentioned columns as blanks, and blocks the whole op on a missing
or duplicate anchor.

Synthetic production-path tests cover direct-text payload admission, split-row
placement, negative anchor mismatch, and strict blocking. The Finance Act
1995 s. 40(2) source is deliberately retained as an unresolved source/live
column mismatch: its enacted wording names a first-column ``section 42`` entry,
while the source-derived replay table currently contains ``section 42`` and
``section 41(2)`` in the second physical column. No column widening or
oracle-driven correction is authorized without an owned legal adjudication.
The v74 hard source-first canary is source-closure-, effect-accounting-, and
guard-liveness-clean with 2,298 operations, 80.7% commenced / 81.5% raw
structural replay coverage, and 95.2% common-eId text similarity; the 11
blocking table-row residuals and 351 source-shape adjudications are unchanged.

### v75 typed parent-context witnesses and Finance Act 1990 table preimages (2026-08-04)

Historical table-effect claims now admit a child clause whose typed parent
instruction explicitly names the target table section. The child still owns
the source snippet and payload; the parent contributes only a bounded target
context witness. A missing or mismatched parent section remains rejected, so
this is not a live-tree table search or a replay-state fallback.

The archive-backed Finance Act 1990 s. 68(3)(c)/(d) claims are now opt-in,
source-hash-pinned preimages for the two omitted TMA 1970 s. 98 table-cell
insertions. They lower through the normal typed ``TEXT_PATCH`` path and make
the downstream Finance Act 1998 s. 115(2) ``section 767C`` insertion resolve.
The source-derived replay surface intentionally preserves the enacted
insert-after punctuation (including the source semicolon); no oracle text is
used to normalize it.

The v75 hard source-first canary remains source-closure-, effect-accounting-,
and guard-liveness-clean with 2,300 operations, 80.7% commenced / 81.5% raw
structural replay coverage, and 95.2% common-eId text similarity. Blocking
table-row residuals fall 11 → 10, inline table residuals 74 → 73, and
source-shape adjudications 351 → 349. The remaining row frontier is explicit:
1996/8 and 2003/14 historical anchors are absent from the replay preimage,
2000/17 is non-unique, 2006/25 and 2008/9 lack a live final-entry target, and
2013/29 plus 2014/26 retain source-shape/table-carrier gaps. The 1995 source
versus live-column conflict remains deliberately unresolved.

### v76 source-pinned live-column preimage recovery (2026-08-04)

The omitted enacted Finance Act 1995 s. 40(2) table insertion is now admitted
through a hash-pinned historical claim (``db332adb...97f7032``). Its wording
names the first-column ``section 42`` preimage and the second-column
``section 41(2)`` preimage, while the source-derived 1988 table physically
carries both rows in column 2. A typed
``uk_effect_table_source_live_column_recovery`` witness maps source lookup
columns ``(1 → 2, 2 → 2)`` only for resolving those named live preimages;
replay still writes to the source-named destination columns. Missing, duplicate,
or differently shaped mappings remain blocking, and no oracle text is consulted.

Synthetic fail-closed/positive tests and an archive-backed real regression cover
the promotion. The v76 hard source-first canary remains source-closure-,
effect-accounting-, and guard-liveness-clean with 2,301 operations, 80.7%
commenced / 81.5% raw structural replay coverage, and 95.2% common-eId text
similarity. Blocking table-row residuals fall 10 → 8, inline table residuals
73 → 71, and source-shape adjudications 349 → 345. The remaining row frontier
is now limited to the 2000/17 duplicate alias, 2003/14 and 2013/29 missing
preimages, 2006/25 and 2008/9 final-entry target gaps, and the 2014/26 table
carrier/shape gaps; each remains an owned blocking residual rather than a
guessed mutation.

### v77 source-owned Schedule context for row aliases (2026-08-04)

Row citation aliases now carry the typed Schedule context already present in
the source witness. A selector for ``paragraph 4 of Schedule 22`` therefore
requires the live cell to contain both the delimiter-safe ``paragraph 4`` stem
and ``Schedule 22``; a row for ``paragraph 4(3) of Schedule 12`` cannot satisfy
it. Missing or mismatched context remains a blocking row residual. The
observation receipt carries the context so the decision is reconstructible.

Synthetic positive, mismatch, and duplicate-safety tests plus an archive-backed
Finance Act 2000 regression cover the production path. The v77 hard source-first
canary remains source-closure-, effect-accounting-, and guard-liveness-clean
with 2,301 operations, 80.7% commenced / 81.5% raw structural replay coverage,
and 95.2% common-eId text similarity. Blocking table-row residuals fall 8 → 7,
inline table residuals 71 → 70, and source-shape adjudications 345 → 343.

### v78 coordinated first/second-column direct rows (2026-08-04)

The historical table-effect lane now has one canonical typed recognizer for the
older construction ``the entry X shall be inserted — (a) in the first column
after Y and (b) in the second column after Z``. Its source witness proves both
selected columns and lowers one source-owned row payload with explicit blank
carriers for unmentioned columns; malformed or incomplete clauses remain
rejected. A production-path synthetic suite and the archive-backed Finance Act
1995 Schedule 8 paragraph 50 source prove the construction without introducing
a second replay parser.

The first attempted persisted claim was withdrawn after the source-first canary
showed that the normal feed already supplied the same amendment as two canonical
split clauses. Keeping both would have duplicated legal authority and made the
target ambiguous. The capability remains covered by an explicit archive-backed
test claim; production data therefore stays source-closed. This is an evidence
and de-duplication result, not a score optimization.

### v79 typed principal-Act title alias (2026-08-04)

The row selector admits one narrow source-owned alias for ``regulations under
section N ... of the principal Act`` when the typed affected-title carrier
proves the exact principal Act title and reference. The alias rewrites only the
source citation stem to that exact title and records the rule and witness in the
selector receipt. Generic ``section N of the principal Act`` remains blocked;
no live-tree or oracle title is inferred. The alias closes the Finance Act 2003
section 14 row without broadening citation matching.

### v80 source-feed de-duplication and residual accounting (2026-08-04)

After removing the overlapping persisted direct claim, the tight source-first
canary returns to one authority path: 2,301 operations, 80.7% commenced /
81.5% raw structural replay coverage, and 95.2% common-eId text similarity.
Source closure, effect accounting, and guard-liveness all pass. The formerly
ambiguous 2003/14 row is no longer a replay failure. Six table-row residuals
remain explicitly owned (2006/25, 2008/9, 2013/29, and three 2014/26 shapes);
their receipts preserve the source text, selector mode, target, and blocking
reason. A stable score is not treated as proof of completeness.

### v81 unique immediate-parent table carrier (2026-08-04)

When a source row instruction names an explicit subsection that is absent from
the enacted preimage, replay may now recover the *immediate* parent section only
if the source-owned selector proves exactly one descendant table and the parent
address is otherwise unambiguous. The recovery emits the existing typed target-
resolution observation with ``source_owned_table_descendant_parent_insert``;
recursive search, sibling widening, and duplicate tables remain blocking. A
synthetic full-production-path test covers the missing-subsection case and its
negative ambiguity boundary.

The v81 hard source-first canary remains source-closure-, effect-accounting-,
and guard-liveness-clean with 2,301 operations, 80.7% commenced / 81.5% raw
structural replay coverage, and 95.2% common-eId text similarity. The 2006/25
missing-subsection row closes; blocking table-row residuals fall 6 → 5 and
applied row inserts rise 63 → 64. The five remaining rows are deliberately
left as typed blockers: a 2008/9 mixed table/text placement, a 2013/29
statutory preimage alias, two 2014/26 table-carrier cases, and a 2014/26
section-98C table-shape case. No official-consolidation text authorizes these
mutations.

### v82/v83/v84 bounded table context and typed target carriers (2026-08-04)

The table-row elaborator now bounds inherited source context at the nearest
ordinary provision. A broad Part/Body table mention cannot reroute an unrelated
child paragraph into table replay; the boundary is a nonblocking typed
observation and the ordinary source lane remains available. The guard also
recognizes the UK split construction in which the parent supplies the
``the words ... shall be inserted`` lead-in and child paragraphs supply the
column/entry clauses. That parent-plus-child witness is admitted as one source
instruction, so it does not suppress the later source-anchored row.

For an affected target typed as ``s. 98 Table``, the target itself is now a
bounded table-carrier witness when the selector proves exactly one descendant
table. The 2014 construction whose child text omits the word ``table`` is
therefore lowered through the normal row operation, with a second typed
recovery that switches an ``entry_group_heading`` source witness to the
all-cell ``relating_entry`` resolver only for the proved two-cell physical row.
Missing, duplicate, or differently shaped tables remain blocking.

The v82/v83 runs exposed a guard-liveness regression in the first version of
the parent boundary: it hid the Finance Act 1996 parent-led column rows and
made the later ``sub-paragraph (1)(a)`` anchor disappear. The v84 correction
tests the complete parent-plus-child witness before stopping. Synthetic
positive/negative/strict tests, the archive-backed 1996 chain, the 2008 mixed
table/text case, and the 2014 target-carrier rows now all pass.

The v84 hard source-first canary is source-closure-, effect-accounting-, and
guard-liveness-clean: 3,317 effect rows, 2,301 operations, replay coverage
80.7% commenced / 81.5% raw, 95.2% common-eId text similarity, 5,002
adjudications, and no regressions. Lowering receipts include 326 bounded
context observations, two typed target-carrier admissions, and two
entry-group-to-relating-row recoveries. The remaining table-row replay
frontier is three explicit blockers: the 2013/29 ``section 552ZA(6)`` missing
preimage, the 2014/26 ``section 228 of TIOPA 2010`` row whose predecessor is
the still-unplaced 2010 ``at the appropriate place`` insertion, and the
2014/26 section-98C(2ZA) target whose enacted preimage has no table. These are
source-chain/shape frontiers, not permissions to copy the current official
consolidation.

### v85/v86/v87 source-parent table chain completion (2026-08-04)

The historical Finance Act 1995 form
``for the entry relating to section 552 ... there shall be substituted the
following entries`` is now one bounded source-language family. The parent
instruction proves the table section, physical column, and citation stem; its
direct ``Text`` child contributes only the semicolon-preserving replacement
entries. Lowering emits a typed column-only row payload. Replay admits a
unique descendant table when the typed ``s. 98 Table`` target names a logical
wrapper, preserves every non-target cell with an explicit row span, and blocks
non-unit or ambiguous geometry. The generic flat table-fragment guard remains
unchanged for nearby shapes.

The real source chain is covered end-to-end: Finance Act 1995 s. 57(3), the
two Finance Act 2001 s. 98 entry substitutions, and Finance Act 2013 Sch. 9
para. 12 now replay in order. Semicolon preservation is material: it supplies
the exact preimage required by the 2001 text substitutions and lets the 2013
column-row insertion resolve without consulting the consolidation.

The v87 hard source-first canary remains source-closure-, effect-accounting-,
and guard-liveness-clean: 3,317 effect rows, 2,302 operations, 80.7%
commenced / 81.5% raw structural replay coverage, 95.2% common-eId text
similarity, 5,005 adjudications, and no regressions. The focused synthetic,
negative, strict/guard-liveness, nested-table replay, and archive-backed tests
pass. The remaining named table-chain blockers are now two: the 2014/26
``section 228 of TIOPA 2010`` insertion whose predecessor is the still-unplaced
2010 ``at the appropriate place`` insertion, and the 2014/26 section-98C(2ZA)
target whose enacted preimage has no table. The broader table residuals remain
typed preimage/shape findings; none authorize copying current official text.

### v88 embedded-table source-lane completion (2026-08-04)

The remaining section-98C(2ZA) blocker was a deterministic source-shape defect,
not a missing legal placement proof. Current consolidated Finance Act 2010 XML
keeps the operative ``following table`` instruction and its table as siblings
under the enclosing amendment, while the enacted source owns that table under
the inserted 2ZA subsection. A typed source-lane comparison now admits the
enacted provision only when the structural child carrying ``following table``
has no owned table in the current source and the exact enacted provision has
one. It emits
``uk_affecting_act_current_embedded_table_gap_enacted_source_selected``;
nearby current XML whose child already owns its table stays on the current lane.

The synthetic production-path positive/negative tests and the archive-backed
Finance Act 2010 regression pass. The real 2ZA operation now carries the
seven-row table, and an archive-wide 1970 compile/replay fold applies the later
2014 section-98C(2ZA) final-entry insertion as a non-blocking
``table_final_entry`` row operation. The source-chain table blockers therefore
reduce from two to one: the 2014 section-228 row still depends on the 2010
``at the appropriate place`` insertion, whose position remains an explicit
source/manual frontier rather than an oracle-derived guess.

### v89 exact patch preimage recovery for abbreviated relating cells (2026-08-04)

Some older table substitutions say ``for the words X ... substitute Y`` and
name a relating citation whose live row has since been editorially abbreviated
or no longer contains that citation verbatim. The typed fragment parser still
owns the exact ``X`` preimage, so the selector now carries
``uk_effect_table_relating_anchor_exact_patch_preimage``. Replay may use that
marker only after ordinary relating-cell resolution fails, and only when one
declared table and one target-column cell contain the exact source patch. The
write replaces that substring, preserving the live cell's surrounding text;
missing, duplicate, source-parent, or non-unique-table cases remain blocking.

The replay observation is
``uk_replay_table_relating_anchor_exact_patch_preimage_resolved``. Synthetic
positive/duplicate-anchor regressions and an archive-backed Finance Act 1990
Sch. 14 para. 15 substitution cover the production selector, replay witness,
strict negative, and source-hash footing. This is a source-owned preimage
repair, not an official-consolidation alias or a target-widening fallback.

### v90 bounded flat-subsection child-range recovery (2026-08-04)

Historical UK XML can flatten an existing subsection into its section text while
an affecting Act carries a labelled structural child list. Lowering now retains
the typed marker
``uk_effect_source_parent_flattened_child_range_replacement`` only for the
bounded source form ``In subsection (N) of section S ... for the words from
“X” to the end ... substituted the words—`` with a flat, matching payload label
and an exact ``section:S/subsection:N`` target. Replay admits the marker only
when the immediate parent is absent, the host section is uniquely resolved, its
only existing descendants are heading-like, and ``X`` occurs exactly once in
the host text. It then records the host recovery path, preserves the prefix,
and materializes the labelled child under the source-named subsection carrier.
Duplicate anchors, competing structural descendants, mismatched labels, and
missing preimages remain blocking; the rule never copies a consolidated node or
widens the target.

The production-path synthetic positive/duplicate-anchor tests and an
archive-backed Finance Act 1994 regression cover the guard. The real 1994
Finance Act witness carries the marker but its 1970 enacted ancestor has no
``twenty years`` preimage, so replay correctly leaves both operations as
``uk_replay_missing_parent_grandparent_present_gap``. This is a source-chain
frontier, not a permission to invent the absent intermediate amendment; the
marker is evidence for a future acquired-chain claim rather than replay
authority by itself.

The recovery is ordered before generic recursive target fallback, so a typed
source marker cannot be made unreachable by a later, lossy target binding. Its
host lookup remains exact (EID/direct path only); a nested host without an
exact identity is retained as a residual rather than broadened. The full
``replay_uk_ops`` seam test also checks that the declared recovery paths close
the mutation-accounting ledger.

### v91 source-pinned omitted historical text effect (2026-08-04)

The Finance (No. 2) Act 1987 s. 86(1) source is present in the enacted archive,
but its ``changes/affected/ukpga/1970/9`` effect row is absent. The source
provision is an exact, bounded ``at the end of section 69 ... there shall be
added`` construction. The canonical at-end parser now owns the unparenthesized
``section 69`` form and carries the explicit principal-Act citation only
through the same-clause bridge. It emits the exact ``TEXT_END`` payload and
cannot mine a neighbouring instruction.

That missing row is represented by the new ``historical_text_effect`` claim
family. Admission pins the source Act identity and SHA-256, the named source
provision, the exact source snippet and inserted text, the one section target,
and the commencement date. A typed validation receipt and a non-duplicate gate
are emitted before the ordinary effect compiler runs; no claim constructs an
operation directly. The claim remains ``proposed`` and opt-in through
``LAWVM_UK_MANUAL_CLAIMS``, so the default effect feed and no-claims replay are
unchanged. With the claim enabled, the 1987 append enters the same dated chain
as the 1994 s. 69 substitutions, closing the source-backed preimage without
using the current consolidation as authority.

The synthetic parser/claim tests, production compile seam, and real archive
hash/provision witness are green. This closes one deterministic historical gap;
it does not promote the entire manual-claim store or imply that remaining
source-feed omissions are safe to infer. Residual work remains typed in the
manual-frontier ledger and must be promoted claim-by-claim.

### v92 structural-wrapper zombie guard (2026-08-04)

The oracle identity projection now elides a structural wrapper whose legal
children are all repealed/expired shells only when the wrapper's own
non-structural content is label metadata (``Number``, ``Title``,
``Pnumber``, or ``CommentaryRef``) and whitespace. A direct substantive
``Text`` child is retained, even if every nested structural child is a zombie;
this keeps source text from disappearing through a presentation cleanup.
The existing observation ``uk_oracle_all_structural_descendants_zombie_elided``
remains projection-only and grants no replay authority. Positive and negative
synthetic witnesses plus the production ``extract_eid_map_bytes`` seam pin the
guard and its no-elision edge.

### v93 bounded CSV enumeration recovery (2026-08-04)

The legislation.gov.uk CSV endpoint can return an HTML 500 for one 500-row
window while serving the same source rows through 100-row pages (the live EUR
feed currently fails at ``results-count=500&page=5``). Enumeration now retries
only that failed primary window through the exact bounded smaller-page interval
and then resumes ordinary pagination. A typed
``UKCorpusEnumerationFallback`` witness records the act type, failed page,
page-size change, fallback pages, and pre-recovery count; a missing or malformed
fallback page remains a blocking ``UKCorpusEnumerationError``. The manifest is
therefore still source-complete or rejected — the recovery never treats a
partial CSV walk as an implicit end of corpus.

Synthetic positive and negative tests cover interval reconstruction and
fail-closed fallback failure. The live endpoint probe confirmed that smaller
EUR pages are served with HTTP 200 while the original page returns HTTP 500;
full archive acquisition remains resumable and can use the same witness in its
enumeration log.

### v94 exhausted HTTP status retention (2026-08-04)

The CSV HTTP client now retains the last retryable status when all bounded
retries are exhausted. A server-side 500 therefore remains a typed
``http_status=500`` acquisition failure (or the input to the smaller-page
recovery) instead of degrading to ``http_status=unknown``. Network failures
without an HTTP response remain explicitly statusless. The client-level
regression drives three retry attempts through the production
``get_with_status`` seam and asserts the preserved status.

### v95 source-named nested table carrier (2026-08-04)

The source-parent table selector already carries a typed witness when the
amendment clause names the affected provision itself (for example, ``In
section 98 ... in the first column of the Table``). The text-patch lowering
seam now consumes that witness when admitting a unique descendant table under
the named provision. Replay still requires exactly one candidate and records
``table_not_unique`` or a source-preimage gap instead of guessing when the
carrier is absent or ambiguous. This closes the carrier-shape gap without
re-scanning source prose or using the current consolidation as authority.

The synthetic compile/replay witness deletes only the named first-column cell
and preserves its sibling; the nearby wrong-carrier regression remains
blocked. A real archive witness from ``ukpga/2009/10`` Sch. 17 para. 2(b)
pins the source parent, section target, and descendant-table carrier. In the
1970/9 broad replay the five former ``table_not_unique`` residuals now resolve
the table geometry and, where their historical preimage is still absent,
remain explicit ``cell_text_not_found`` residuals rather than becoming
unowned mutations.

### v96 explicit column-scoped quoted-word repeal rows (2026-08-04)

Some repeal-table rows use the quoted-word grammar rather than an ``entry
relating to`` grammar, while still naming one physical Table column (for
example, ``In section 98, in the second column of the Table, the words
“Schedule 13;”``). The canonical repeal-table recognizer now carries a typed
``unique_column_text`` selector for exactly one Table phrase, one explicit
column phrase, and one source spelling. Multiple quoted words receive
per-operation selector witnesses; a row with multiple columns, a range, a
duplicate spelling, or no explicit column remains on the ordinary text lane.
Replay still requires one unique descendant table and an exact live preimage;
the selector never broadens a target or consults the consolidated oracle.

The synthetic production-path regression replays two quoted deletions through
a table nested under section 98(3), preserving the other column. Real archive
witnesses from ``uksi/1994/1813`` and ``ukpga/1998/36`` pin the one- and
two-quoted-word forms. On the 1970/9 broad replay, four of eight former
``uk_replay_table_shape_gap`` rows now close their physical carrier; the
remaining four are source rows without an explicit Table-column witness. The
two multi-word operations whose earlier table state lacks the quoted text stay
typed ``cell_text_not_found`` residuals.
### v97 bounded CSV title-quote repair (2026-08-04)

The live EUR CSV feed contains publisher rows with literal quotes inside a
quoted title but without CSV escaping. `csv.DictReader` then shifts the
remaining links and makes YEAR/NUMBER appear absent, which previously stopped
the whole corpus manifest at that page. Enumeration now repairs only the
source-proved shape with one identity, one shifted self-link, one unique
YEAR/NUMBER pair, and extra fields wholly inside TITLE. It reconstructs the
exact title span from the raw source line, emits a typed
``uk_corpus_csv_unescaped_title_quote_repair`` receipt (act type, page, row,
source ID, and shift counts), and leaves every other malformed row blocking.

Synthetic production-page tests cover exact title preservation and a wrong
shifted identity remains rejected. The live EUR page 55 witness contains two
such rows (``eur/2002/1325`` and ``eur/2002/1241``); both now enumerate with
their original titles and explicit receipts. A complete all-types acquisition
is running separately so its terminal manifest/download counts can qualify
the repair without turning an incomplete fetch into a corpus claim.

### v98 flat-schedule numeric column carrier (2026-08-04)

The same source-owned quoted-word selector now covers the flat repeal-schedule
form ``In section 98 in column 1 of the Table ...`` (numeric as well as
ordinal columns). It is admitted only after the flat clause has already
matched the affected enactment and exact section/Table target; the lowering
then carries the same unique-descendant-table proof and per-cell preimage
checks. A real ``ukpga/2001/2`` witness pins the numeric-column form. The
1970/9 replay therefore closes one further table-shape residual; three rows
remain because their source clauses do not provide an explicit physical Table
column or instead name ordinary section text.

### v99 bounded CSV page windows (2026-08-04)

The live legislation.gov.uk CSV service can leave 500-row windows open without
payload even while the same feed responds normally to smaller windows. The
enumerator now uses a 100-row primary window with a 50-row bounded fallback for
all act types. This is transport-only normalization: the page walk still
requires a complete short page, preserves retryable HTTP status, validates
every row, and rejects any unavailable or malformed fallback page. Smaller
windows therefore improve end-to-end liveness without widening, truncating, or
silently dropping the source manifest.

The existing synthetic fallback tests cover the production seam, and live
probes on EUR pages 1--10 confirm the 100-row shape returns complete CSV
payloads where several 500-row windows stall. The acquisition receipt remains
the terminal evidence: no archive download begins until all page windows have
been accounted for.

### v100 explicit empty effects feeds (2026-08-04)

An effects feed can be a complete source result with ``totalPages=0`` and
``totalResults=0`` (the live ``ukpga/2026/27`` feed is a witness). The effects
pager now stores that validated XML and returns zero pages, while emitting a
typed ``uk_effects_feed_explicit_empty`` receipt carrying the statute, locator,
status, page/result counts, and Atom entry count. A zero-page feed containing
entries or nonzero results remains blocking; missing, malformed, negative, or
otherwise inconsistent pagination is not downgraded. This keeps the empty
result source-owned and auditable while allowing the complete corpus walk to
continue.

Synthetic production-path tests cover the accepted empty feed and the
zero-page-with-entry rejection. The live feed probe is the real-corpus
witness; the next end-to-end run will qualify its occurrence count across all
primary types.

### v101 fail-loud HTTP exception boundary (2026-08-05)

The corpus HTTP seam now catches only the named ``HTTPError`` and ``URLError``
transport paths it owns. An unexpected exception from ``urlopen`` is no longer
converted into an indistinguishable statusless missing page; it propagates to
the caller so a programming or integration failure cannot narrow the source
manifest silently. The existing retry/status behavior for HTTP and URL errors
is unchanged. A production-path regression drives an unexpected ``RuntimeError``
through ``_HTTP.get_with_status`` and asserts that it remains visible.

### v102 single-statute effects parse failure (2026-08-05)

The legacy ``lawvm uk-acquire`` single-statute path now parses its first effects
feed page before storing or counting it. A malformed response is reported as a
typed ``malformed_effects_feed`` error and is not cached; it no longer falls
through to the default one-page interpretation. Valid feeds without a
``totalPages`` element retain the existing one-page behavior. The production
``acquire_statute`` regression proves the malformed response remains absent
from the archive and visible in the report.

### v103 single-statute pagination completeness (2026-08-05)

The single-statute effects pager now keeps a declared page walk complete: an
unavailable later page returns a typed ``http_<status>`` or
``transport_error`` report instead of silently returning the first page as a
successful partial feed. Non-integer and negative ``totalPages`` values are
also rejected as ``invalid_effects_page_count``. The page-2 production-path
regression preserves the fetched first page for resumability, records the
blocking error, and proves that the missing page is not fabricated or counted
as fetched.

### v104 single-statute per-page feed validation (2026-08-05)

Every effects page in the legacy single-statute path now has to parse as an
Atom ``feed`` before it is stored or counted. A 200 response containing HTML,
or a later page with malformed XML, remains a typed
``unexpected_effects_feed_root`` or ``malformed_effects_feed`` error rather
than becoming cached source state. The production regression drives a
200/HTML page through the declared page-2 path and proves that only the
validated first page is retained.

### v105 invalid page-count non-persistence (2026-08-05)

The same pager validates ``totalPages`` before persisting page 1. Non-numeric
and negative counts therefore produce ``invalid_effects_page_count`` without
leaving an invalid feed in the archive. Parameterized production-path tests
cover both malformed count shapes and assert zero effects pages were fetched
or stored.

### v106 bootstrap effects payload validation (2026-08-05)

The standalone ``uk bootstrap fetch-effects-pages`` utility now applies the
same feed-root check as the single-statute acquisition path. A malformed or
HTML download is counted as a named failure and is not written to the page
directory; valid Atom feeds retain their existing metadata sidecar behavior.
The bootstrap regression drives a 200/HTML page through the real download seam
and asserts that neither the page nor its digest sidecar is created.

### v107 legacy effects pager validation (2026-08-05)

The older on-disk ``uk_fetch_effects.py`` path now has the same persistence
boundary as the archive-backed and bootstrap pagers: page bytes are parsed and
required to have a ``feed`` root before they are written, and the declared
``totalPages`` value is validated before page 1 is retained. A rejected page
raises a typed ``UKEffectsFeedAcquisitionError`` carrying the statute, page,
URL, stable rule/reason code, and a bounded response witness; the script emits
that carrier as JSON rather than leaving an apparently usable partial file.
The production-path tests cover valid multi-page acquisition, malformed and
wrong-root first pages, invalid counts, and a wrong-root later page whose
validated predecessor remains resumable while the rejected page is absent.

### v108 act XML parse gate at the corpus cache boundary (2026-08-05)

The native ``uk-corpus`` source gate previously treated any sufficiently large
body beginning with ``<`` as an available act XML document. A truncated
``<Legislation>`` response could therefore be stored, and a fresh timestamp on
that malformed locator made later acquisition/refresh skip it indefinitely.
The cache classifier now reuses the typed UK XML-content classifier: an HTML
error body or parse error is non-available for cache decisions, while
metadata-only envelopes remain valid source evidence. Fetches reject the same
shapes before persistence, with ``xml_parse_error`` as the stable parse
source-pathology code.

The production download regression seeds a fresh malformed current locator and
proves that the native path fetches and replaces it; the direct gate witness
proves the malformed response is rejected and never admitted as XML source
state. No replay semantics or source-unproven recovery is introduced.

### v109 single-statute XML cache parity (2026-08-05)

The interactive ``uk-acquire`` surface now uses the same source boundary as
``uk-corpus``. A fetched act body must pass the XML-content parse gate before
it is stored, and an HTML or malformed cached locator is no longer treated as
an available enacted/current source. The stable ``xml_parse_error`` result is
returned to the typed acquisition report, while metadata-only XML remains
cacheable source evidence.

Production regressions cover both a 200/truncated response that is rejected
without persistence and a fresh malformed enacted cache entry that is
re-fetched and replaced. This keeps the two acquisition surfaces aligned
without granting either one replay authority from cache presence alone.

### v110 shared affecting-act XML acquisition gate (2026-08-05)

The native corpus and single-statute fixes now share a typed
``UKStatuteXmlAcquisitionState`` in ``source_state`` rather than maintaining a
third copy of the size/shape/parse decision. The filesystem and archive-backed
affecting-act prefetch lanes consume that carrier: HTML, malformed, too-small,
and multiple-choice responses remain non-admissible, while metadata-only XML
is retained as source evidence. A malformed cached affecting act emits a
nonblocking ``uk_prefetch_*_cached_source_rejected`` receipt and is re-fetched;
the rejected cache never becomes replay input.

Synthetic production-path tests cover legacy-file rejection, archive fetch
rejection, cache replacement, the exact size boundary with valid XML, and
metadata-only acceptance. Existing threshold and source-witness contracts are
preserved; only the unproved body admission was tightened.

### v111 legacy metadata XML writer gate (2026-08-05)

The legacy ``fetch_metadata_for_statute`` writer and the standalone replay
utility now share the same ``UKStatuteXmlAcquisitionState`` admission boundary
as corpus, single-statute, and affecting-act prefetch. ``_download_file``
validates the response before touching its destination, and raises the typed
``UKXmlAcquisitionError`` with the URL and source-status carrier when a 200
response is HTML, too small, a multiple-choice page, or malformed XML. A
rejected response therefore cannot overwrite a previously valid metadata file
or enter a replay utility's cache. Metadata-only envelopes remain admitted
source evidence, preserving the distinction between acquisition validity and
replay-base usability.

Production-path tests cover a valid metadata write and malformed, non-XML, and
too-small responses that preserve the prior file byte-for-byte.

### v112 affected-act table citation slug ownership (2026-08-05)

UK repeal-table matching no longer derives a citation prefix by lower-casing an
unmapped ``AffectedClass``. The matcher now delegates mapped classes to the
shared affecting-class slug owner, prefers the typed affected URI (including
the relative ``/id/<slug>/<year>/<number>`` form carried by effects feeds),
and withholds the generic short-citation prefilter when neither source proves a
slug. The lowering seam emits one nonblocking
``uk_effect_repeal_table_affected_class_unmapped`` observation with the class,
year, number, URI, and concrete mapping/URI hint; title/year evidence may still
prove a row, but a guessed slug can never authorize replay. ``ActOfSeneddCymru``
is registered as the known ``asc`` class mapping, fixing its existing source
fixtures without broadening unknown classes.

Synthetic and production-path regressions cover malformed-slug rejection,
absolute and relative URI ownership, the observation payload, and the complete
UK schedule-compile shard.

### v113 deterministic effect-feed generations (2026-08-05)

The legacy on-disk effects pager now removes only numbered page artifacts that
fall outside a successfully validated refresh; a failed later-page fetch leaves
the prior numbered-page cache intact. This prevents a smaller subsequent
``totalPages`` value from silently mixing obsolete effect pages into the next
load, while unrelated ``*.feed`` artifacts remain outside the cleanup scope.
Local loading orders the page-one feed followed by numerically ordered numbered
pages, and archive-backed effect locators request an explicit ``ORDER BY
locator`` so feed iteration never depends on filesystem or SQLite row order.
Production-path tests cover bounded stale-page cleanup and the
``page-2``/``page-10`` ordering witness.

### v114 native pager Atom-root gate (2026-08-05)

The native ``uk-corpus`` effects pager now requires every fetched page—not
only page one—to have an Atom ``feed`` root before it can be cached. A
well-formed HTML/XHTML document is still XML, but it is not an effects feed and
must remain a typed ``page_root_not_feed`` pagination failure. The gate is
applied after the page-specific HTTP/parse checks and before ``_store_if_new``;
the already validated predecessor remains visible while the invalid page is
absent. A production-path regression covers a 200 wrong-root later page and
asserts the exact failure carrier and cache boundary.

### v115 effect-feed parser root rejection (2026-08-05)

``parse_effects_from_bytes`` now rejects well-formed XML whose root is not an
Atom ``feed`` instead of treating it as an empty feed. This closes the reader
side of the acquisition gate for older archive/local artifacts admitted before
the native pager checked page roots: HTML/XHTML or other XML wrappers produce a
blocking ``uk_effect_feed_unexpected_root_rejected`` receipt with the root name,
locator, and bounded source preview. The parser therefore cannot silently erase
an effect stream merely because a cached error page happens to be XML-shaped.

### v116 archive feed-generation boundary (2026-08-05)

Archive-backed effect loading now treats the current page-one ``totalPages``
declaration as a bounded generation witness. Numbered locators beyond that
declaration remain in the archive as source history but are withheld from
parsing with a nonblocking ``uk_effect_feed_stale_page_ignored_recorded``
receipt. The filter is conservative: it activates only for one unambiguous,
well-formed page-one declaration and leaves ambiguous or malformed rows on the
existing parser path, so no effect is silently discarded without an owned
receipt. The page-one witness is retained even for the source-proved
``totalPages=0`` empty-feed shape. This prevents a refresh that shrinks the
feed from replaying obsolete historical pages without erasing the explicit
empty-feed observation.

### v117 atomic native effect-feed generations (2026-08-05)

The native ``uk-corpus`` effects pager now stages newly fetched pages for a
non-empty feed and publishes them only after every declared page has passed the
HTTP, XML, and Atom-root gates. A later-page failure therefore cannot overwrite
a previously valid page-one cache with an incomplete new generation; a
successful refresh still stores the validated pages in page order. Source-proved
zero-page feeds remain the immediate, explicit empty-feed publication path.
The pagination failure retains the fetched-page receipt, while the archive
remains at its prior complete generation (or has no new generation at all).
Regression tests cover both a first-generation later-page failure and
preservation of an existing prior generation.

### v118 acquisition-frontier feed-root ownership (2026-08-05)

The read-only acquisition-frontier classifier now applies the same Atom
``feed`` root gate as live effects parsing. A well-formed XML/HTML wrapper that
contains namespaced ``entry`` descendants is classified as
``feed_unparseable`` with an ``unexpected_effects_feed_root:<name>`` witness;
it cannot inflate the cached effect-feed coverage denominator. This keeps the
frontier sensor from disagreeing with the parser merely because a non-feed
projection happens to contain Atom-looking descendants.

### v119 broad refresh uses the complete effects pager (2026-08-05)

The archive-wide ``uk-corpus refresh`` path no longer re-fetches each cached
``data.feed`` page independently. It derives distinct statute ids from the
cached feed locators and delegates each one to the validated pagination seam,
so ``--force`` is honored and the same HTTP, page-count, root, atomic-generation,
and explicit-empty-feed rules apply whether a refresh is targeted or broad.
Malformed/non-feed responses are therefore blocking typed pagination failures,
not silently cached or counted as partial effects successes. The regression
drives a forced archive-wide refresh through a two-page feed and asserts the
complete pager call/store sequence.

### v120 cached effects pages remain page-level witnesses (2026-08-05)

The native effects pager now validates every fresh cached later page before
counting it toward the page-one ``totalPages`` generation. A missing cached
payload or a well-formed non-Atom document is a typed pagination failure even
when its history row is within the effects TTL; only validated cached pages may
join the complete generation, and cached pages are not redundantly rewritten.
This closes the reader-side hole where a prior malformed/evicted page could be
trusted as a complete feed merely because its locator was fresh. The
production-path regression seeds a valid page one plus a cached HTML page two,
asserts the exact failure witness, and verifies that the prior generation is
left byte-for-byte untouched.

### v121 legacy effects generations publish atomically (2026-08-05)

The legacy on-disk effects pager now stages page one and every declared later
page for a non-empty feed, publishing them only after all page payloads pass the
feed-root gate. A failed page-two fetch therefore cannot expose a fresh page-one
prefix or overwrite a previously complete generation; stale numbered-page
cleanup still runs only after successful publication. Single-page and
source-proved no-pagination feeds retain their existing immediate page-one
witness path. Production-path regressions cover both first-generation failure
and byte-for-byte preservation of an existing prior generation.

### v122 legacy effects page counts are completeness witnesses (2026-08-05)

The legacy effects pager no longer interprets a missing ``totalPages`` element
as an implicit one-page feed. Without a declared page count, completeness is
unproven, so the source-root-valid payload is withheld and a typed
``uk_legacy_effects_feed_page_count_rejected`` failure records the bounded
preview and ``missing_effects_page_count`` reason. This matches the native
pager's no-silent-narrowing rule and keeps a malformed first page from entering
the local source lane. A production-path regression asserts the failure and
the no-publication boundary.

### v123 affecting-act scan is total and regnal-aware (2026-08-05)

The affecting-act acquisition sensor now applies the effects-feed root gate
before scanning cached pages and emits typed scan receipts for missing payloads,
XML/root failures, unowned ``AffectingURI`` types, and unresolved effect rows;
these rows are no longer silently absent from the acquisition account. URI
extraction accepts both calendar-year and the already-supported regnal-year
forms (for example ``ukpga/Vict/45-46/61``), so pre-1963 affecting acts can enter
the enacted-source worklist. The normal ``affecting --events-jsonl`` lane carries
the receipts; stats mode keeps them audible on stderr when no sink is present.
Production-path coverage proves regnal extraction, root rejection, malformed
XML rejection, and nonblocking unknown-type accounting together.

### v124 legacy pager owns the explicit empty-feed boundary (2026-08-05)

The legacy on-disk effects pager now treats a validated ``totalPages=0``
declaration as an explicit empty generation, matching the archive-backed
acquisition seam: it publishes the page-one witness, removes only superseded
numbered pages, and returns zero rather than misreporting one page. A zero-page
payload that contains an entry or a nonzero/invalid OpenSearch result count is
rejected with a typed ``uk_legacy_effects_feed_page_count_rejected`` failure and
the prior local generation remains untouched. Production-path tests cover the
valid empty publication, contradictory source shapes, and bounded stale-page
cleanup.

### v125 cached Multiple Choices manifests retain residuals (2026-08-05)

The Multiple Choices candidate summary no longer treats a missing, corrupt, or
wrongly shaped cached manifest as an unremarkable absence of candidate URLs.
Manifest JSON decoding, root/field shape, and individual candidate URL failures
now emit nonblocking acquisition receipts with bounded source evidence while
valid candidate strings remain usable only as leaf-source witnesses. Stats
reports the residual count, and no manifest condition can select replay truth.
Production-path tests cover invalid JSON plus a mixed valid/invalid candidate
list and assert that the valid witness survives without hiding the rejected
entries.

### v126 ordered-list table carriers retain metadata failures (2026-08-05)

The table-cell child-list replay seam now distinguishes a missing, empty,
malformed-JSON, non-list, or malformed-item ``source_ordered_list_units_json``
carrier from a valid carrier whose named anchor simply does not resolve. The
operation remains fail-closed and no text is changed, but the blocking
``uk_replay_table_cell_child_list_insert_unresolved`` adjudication now carries
the metadata status and bounded carrier preview, making the source residual
actionable without re-running extraction. Full replay-path regressions cover
all five malformed/absent shapes; existing valid table-child and schedule
compile suites remain green.

### v127 selector provenance decoding is fail-closed (2026-08-05)

Replay now distinguishes an absent selector note from a recognized selector
carrier whose JSON is malformed or is not an object. The latter is a blocking
``uk_replay_malformed_provenance_selector`` adjudication with the selector
prefix, reason, and bounded raw-note witness; the generic target path is not
allowed to reinterpret the operation. The conserved replay wrapper therefore
rejects the operation under its normal ``uk_apply_no_write`` receipt while the
specific decode residual remains available for diagnosis. Production-path
regressions cover invalid JSON and a JSON array, and retain the existing valid
table-row selector as the negative control.

### v128 table-row replacement validates numeric selector fields (2026-08-05)

The source-owned table-row replacement resolver now treats a non-numeric
``column_index`` as an ``invalid_selector`` residual instead of raising during
geometry resolution. Replay emits the existing blocking row-replacement
adjudication with the bounded raw field witness and leaves the table unchanged.
A full replay regression covers the JSON-valid malformed carrier, while the
existing two-row replacement remains the valid control.

### v129 fragment-substitution provenance is fail-closed (2026-08-05)

The legacy ``fragment_substitution`` carrier now validates its complete
non-empty list-of-objects shape before replay. Invalid JSON, empty/non-list
payloads, and malformed entries emit a blocking
``uk_replay_malformed_fragment_substitution_provenance`` adjudication with a
bounded raw-note witness; the primary text selector cannot silently proceed
after its typed recovery evidence disappears. A valid carrier still reaches
the existing source-owned fallback lane, preserving the positive replay path.

### v130 rewrite-witness provenance is fail-closed (2026-08-05)

Replay now validates the ``rewrite_witness:`` sidecar before dispatch. Invalid
JSON, non-object payloads, missing required witness sections, and typed-shape
conversion failures emit a blocking
``uk_replay_malformed_rewrite_witness_provenance`` adjudication with the
carrier kind, bounded raw witness, and missing-key detail. A malformed witness
cannot disappear into a primary text selector or a less authoritative
provenance tag; the conserved replay wrapper records the normal
``uk_apply_no_write`` rejection. Valid sidecars remain on the existing typed
witness path.

### v131 fragment-substitution indices are typed (2026-08-05)

The fail-closed fragment-substitution validator now checks optional
``occurrence`` and ``end_occurrence`` fields for non-negative integer values.
Malformed indices emit the existing blocking
``uk_replay_malformed_fragment_substitution_provenance`` adjudication with
the item index, rather than reaching a later ``int(...)`` conversion and
raising or silently losing the recovery lane. Valid numeric indices retain the
existing fallback behavior.

### v132 manual-claim store shapes retain residuals (2026-08-05)

The opt-in manual-claim loader now accounts for every persisted store unit.
Malformed JSON, a non-object root, a missing/non-list ``claims`` field, and
non-object rows remain typed ``ManualClaimStoreResidual`` records with a
bounded raw preview and source path; unknown claim kinds retain their existing
compatibility bucket and also receive a typed residual. The loader no longer
turns malformed content into an empty claim set or filters rows before the
accounting seam. Residuals are projected into replay/bench diagnostics, while
only deserialized claims can reach the per-kind validator gates, so a malformed
optional overlay cannot acquire replay authority or change the no-claim path.

### v133 bootstrap effects metadata is fail-closed (2026-08-05)

The legacy effects-feed bootstrap now treats missing, malformed, or
out-of-range ``page``, ``totalPages``, and ``totalResults`` metadata as
blocking source diagnostics (with a distinct missing-vs-rejected rule). The
page fetcher refuses to fetch or publish a generation when ``totalPages`` is
not a valid non-negative integer; graph coverage carries the metadata residual
and marks the feed partial instead of presenting an apparently complete count.
Valid ``totalPages=0`` remains accepted as the publisher's empty-feed shape.

### v134 bootstrap manifest rows are conserved (2026-08-05)

The legacy manifest fetcher now accounts for malformed source and artifact
rows instead of raising on dynamic ``.get``/index access. Non-object sources,
non-list artifact collections, missing or non-string URLs/paths, unsafe
repository-relative paths, and transport failures emit named blocking
acquisition diagnostics; valid sibling artifacts still download, and dry-run
validation performs no writes. Top-level manifest/root-shape errors remain
explicitly rejected rather than defaulted, including a missing ``sources``
field or source-level ``artifacts`` field.

### v135 table-group column witnesses fail closed in replay (2026-08-05)

Replay now validates the numeric field carried by the typed
``source_table_entry_group_column_rule_id`` witness before mutating the table.
A malformed or non-positive ``source_table_entry_group_column_index`` emits
the blocking ``uk_replay_table_entry_row_insert_unresolved`` adjudication with
the bounded raw field and leaves the table unchanged; valid witnesses retain
the existing non-blocking resolution observation.

### v136 table-row lowering validates numeric selector witnesses (2026-08-05)

The lowering waist now validates source-group column, single-column, and
selected-column geometry before payload extraction or provenance construction.
Malformed, empty, non-positive, or non-integral selector values emit the
blocking ``uk_effect_table_entry_row_selector_numeric_witness_rejected``
residual with a bounded raw witness; the lowering path carries normalized
integers forward and cannot fall through to an unsafe ``int(...)`` conversion.
The full schedule compiler and adjacent effect/replay shards cover the
production-path rejection and a valid source-column list as the negative
control.

### v137 appropriate-place table claims retain malformed column witnesses (2026-08-05)

Manual ``table_row`` appropriate-place claims no longer coerce a missing,
non-integral, boolean, or non-positive ``relating_column_index`` to column 1.
The deserializer carries a bounded ``relating_column_index_raw`` witness and
sets the executable index to a non-authorizing sentinel; validation emits the
distinct ``uk_appropriate_place_claim_rejected_numeric_witness`` diagnostic,
and the claim remains visible to the loader/compile evidence path without
reaching the table-row gate. Existing non-table claims retain their historical
column default because that field is not semantically consumed for their
container shape.

### v138 rewrite-witness shape coercion is rejected (2026-08-05)

The rewrite-witness decoder now checks present typed fields before rehydration:
numeric sequence/occurrence values must remain integers, applicability flags
must remain booleans, nested witness objects must remain objects, and list/pair
carriers may not collapse into defaults or character-wise coercions. A
malformed sidecar emits the existing blocking
``uk_replay_malformed_rewrite_witness_provenance`` adjudication with a stable
field-specific reason, so the generic operation path cannot acquire authority
from a shape that lost its typed evidence. Omitted legacy optional fields retain
their established defaults; valid serialized witnesses remain unchanged.

### v139 table-column boundary indices retain malformed witnesses (2026-08-05)

Replay table-column insertion no longer converts malformed or boolean
``after_column_index``/``before_column_index`` selector fields to zero and
loses the source witness. The selector decoder accepts only explicit integer
values (or digit strings from the legacy JSON carrier), emits the existing
``uk_replay_table_column_insert_unresolved`` residual with bounded raw fields,
and leaves the table unchanged. A valid between-columns insertion remains on
the existing source-owned mutation path.

### v140 table-cell child-list indices retain malformed witnesses (2026-08-05)

The table-cell child-list replay lane now validates its source row and column
indices before row/cell lookup. Missing, boolean, non-numeric, and non-positive
values emit ``uk_replay_table_cell_child_list_insert_unresolved`` with bounded
raw selector fields and the ``invalid_numeric_selector_witness`` reason; the
ordered-list text is left unchanged. Valid legacy digit strings retain the
existing source-owned child insertion path.

### v141 table-row group column rejects boolean coercion (2026-08-05)

The source-group column witness on table-row insertion now uses the same
strict selector integer decoder as the adjacent table lanes. A JSON boolean no
longer becomes column 1 through Python's ``int(bool)`` behavior; replay emits
the existing ``invalid_source_table_entry_group_column_index`` residual with a
bounded raw witness and leaves the operation unapplied. Digit strings and
ordinary positive integers retain the existing valid path.

### v142 table geometry selectors retain typed numeric witnesses (2026-08-05)

The shared table-geometry resolver now uses one strict selector decoder for
column, entry, row, and source/live-column correspondence fields. Booleans and
truncating numeric values can no longer acquire a table position through
Python's ``int(...)`` coercion; legacy digit strings remain accepted. Invalid
fields return ``invalid_selector`` with bounded raw witnesses, so the replay
adjudication preserves the malformed source carrier and performs no table
mutation. The existing apply lanes reuse the same decoder, while valid
source-owned table-cell, row, and column paths remain unchanged.

### v143 table selector booleans retain typed witnesses (2026-08-05)

The replay provenance boundary now validates selector fields that are emitted
as JSON booleans, including source-table ownership, unique-descendant recovery,
implicit-subsection recovery, source-target alias, and source-reference flags.
Present strings/numbers such as ``"false"`` no longer become legal authority
through downstream ``bool(...)`` coercion. Replay emits the blocking
``uk_replay_malformed_provenance_selector`` residual with the field name and
bounded raw witness, and the conserved lane records no write; valid boolean
selectors retain their existing table resolution and alias behavior.

### v144 selected-column anchor carriers do not silently fall back (2026-08-05)

Selected-column table replay now treats a present ``selected_column_anchor_texts``
or ``selected_column_anchor_match_texts`` carrier as authoritative evidence,
including when its list is empty. An explicit empty list therefore reaches the
existing blocking ``invalid_selector`` residual instead of becoming falsey and
silently falling back to a shared ``relating_text`` anchor. Omitted legacy
fields retain the existing fallback; valid per-column anchor lists remain
unchanged.

### v145 parser-owned EUR metadata remains typed at replay (2026-08-05)

UK replay now validates the parser-owned ``IRStatute.metadata["is_eur"]``
marker before dispatch. A present string/number cannot silently choose the
non-EUR or EUR target grammar through truthiness; replay emits the blocking
``uk_replay_malformed_statute_metadata`` residual with the field and bounded
raw witness, and performs no operation. Missing legacy metadata remains the
non-EUR shape, while the grafter's valid boolean marker and all ordinary UK
target/replay paths are unchanged.

### v146 table geometry attributes are fail-closed at replay (2026-08-05)

The replay boundary now scans every explicitly present ``rowspan``,
``morerows``, and ``colspan`` attribute in a typed table operation's target and
payload before dispatch. Empty, boolean, fractional, negative, and otherwise
non-numeric values no longer reach the historical unit-span defaults and
silently influence row/column placement. The blocking
``uk_replay_malformed_table_geometry`` adjudication carries the relative cell
path, attribute name, bounded raw value, scope (target or payload), and all
observed issues. Valid table operations remain unchanged, and ordinary
non-table text edits are not widened into a geometry check merely because an
unrelated descendant table is malformed.

### v147 source table geometry is fail-closed before payload construction (2026-08-05)

The source-table lowering seam now validates explicit ``rowspan``,
``morerows``, and ``colspan`` attributes on the extracted XML before building
row, column, or row-replacement payloads. A malformed value is retained as a
typed source path (and publisher id when present) in the blocking
``uk_effect_malformed_table_geometry`` rejection; the lowering lane emits no
operation and does not let the historical unit-span defaults decide selector
or payload shape. Replay keeps its independent IR-side
``uk_replay_malformed_table_geometry`` guard for already-materialized
operations, while valid source table payloads retain their existing path.

### v148 mutation-boundary findings carry the repair context (2026-08-05)

The core per-operation mutation-boundary finding now carries the operation
action, canonical target, operation source statute, complete allowed mutation
regions, and each declared migration/recovery/editorial prefix. The UK
observation projector preserves that context verbatim. A boundary escape can
therefore be triaged from one finding row: the changed path, the path that was
allowed, and the recovery witness that was (or was not) declared are visible
together. This is evidence-only; it does not widen a mutation boundary,
authorize replay, or suppress the existing conservative finding. The synthetic
core and UK seam tests assert the full production path and keep the default-off
replay output unchanged.

### v149 authored manual-claim rows retain typed deserialization residuals (2026-08-05)

The opt-in manual-claim store now treats recognized-but-malformed claim rows as
evidence-plane residuals instead of allowing a deserializer exception to abort
the whole statute load. A bad row remains parked with its row index, bounded
raw preview, exception type, and field-specific reason; valid neighbouring rows
still reach their ordinary claim validators. Historical table source/live
column correspondences also require JSON integers at deserialization: numeric
strings, booleans, floats, and nulls no longer become columns through
``int(...)`` coercion. No residual row is placed in a compile bucket, so this
change grants no replay authority and preserves the existing opt-in/default-off
semantics.

### v150 appropriate-place claims retain malformed ordering witnesses (2026-08-05)

Persisted ``appropriate_place`` claims now carry a bounded
``alphabetical_index_raw`` witness when the ordering slot is not a JSON integer.
Booleans, floats, numeric strings, and other malformed values remain on the
non-authorizing ``-1`` sentinel and the existing
``uk_appropriate_place_claim_rejected_numeric_witness`` diagnostic identifies
the field; a named-sibling claim can no longer hide an extra malformed ordering
claim by relying on the sentinel. The witness survives claim-store
serialization/deserialization, while valid integer positions and the existing
table-row column witness path remain unchanged.

### v151 range claims reject coercive member carriers (2026-08-05)

The persisted ``range_to_container_resolution`` deserializer now requires
``resolved_member_eids`` to be an explicit list/tuple whose entries are strings.
A scalar string, mapping, boolean, or numeric member can no longer be iterated
or stringified into a different claimed member set. The malformed row is parked
by the manual-claim store's typed deserialization residual with its row index and
bounded preview; valid neighbouring claims remain loadable, and the safe
non-replayable range-resolution gate is unchanged.

### v152 same-moment claims reject coercive act carriers (2026-08-05)

Persisted ``same_moment_precedence`` claims now require every member of a
list/tuple ``conflicting_affecting_acts`` carrier to already be a string. A
numeric, boolean, or mapping member can no longer be stringified into a
different conflict set before the exact-conflict validator runs. The documented
single-act string compatibility shape remains normalized to a one-element
tuple so the validator can issue its ordinary insufficient-conflict finding;
malformed collection rows are instead parked as typed manual-store residuals,
with valid neighbouring claims still available and no replay authority granted.

### v153 rewrite-witness collections reject coercive members (2026-08-05)

The replay rewrite-witness shape gate now requires each persisted
``in_force_dates`` and ``expanded_refs`` member to already be a string. A
numeric, boolean, or mapping member can no longer become a different witness
through the sidecar rehydrator's ``str(...)`` conversion. The full replay path
blocks the operation with a typed ``uk_replay_malformed_rewrite_witness_provenance``
adjudication; valid witness sidecars and their source-anchored recovery lanes
remain unchanged.

### v154 proposed-law import rejects coercive structured carriers (2026-08-05)

The UK proposed-law branch import boundary now requires target-path pair
members and present optional text/branch metadata to already be strings. A
numeric or boolean label can no longer be stringified into a different graph
target, and an explicitly present malformed ``proposed_node`` can no longer
vanish through a truthiness default. Omitted optional fields retain their prior
defaults; present malformed carriers fail closed before any branch graph or
proposal operation is built.

### v155 oracle-suspect compare-store rows retain typed residuals (2026-08-05)

The compare-only ``oracle_suspect`` claim loader now accounts for malformed
JSON, malformed store roots, missing/non-list ``claims`` fields, unknown claim
kinds, malformed rows, and coercive ``suspect_eids`` carriers as bounded
evidence diagnostics. A valid neighbouring claim is still validated and can
produce its comparison-only presence drop; a malformed row cannot become a
different claim through scalar/list/member ``str(...)`` coercion. Store
residuals never enter replay or authorize legal state, and the default
comparison result is unchanged when no valid authored claim is admitted.

### v156 replay witness scalar carriers retain typed shape (2026-08-05)

The rewrite-witness boundary now rejects present non-string target-path labels,
text preimages/replacements, rewrite-source labels, and insertion-anchor eIds
before rehydration. Those fields previously crossed the JSON sidecar through
``str(...)`` (or remained as an untyped value), allowing a malformed witness to
name a different target or preimage. The existing blocking malformed-witness
adjudication retains the bounded carrier evidence; valid source witnesses and
their replay lanes remain byte-identical.

### v157 selected-column table anchors retain typed provenance (2026-08-05)

Selected-column table-row insertion selectors now validate each persisted
``[column, anchor]`` pair at the provenance boundary. A numeric, boolean, or
object anchor can no longer cross through ``str(...)`` and name a different
live table preimage; malformed pairs produce the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication with the field and
shape witness. Empty typed lists remain the table resolver's ordinary semantic
``invalid_selector`` case, and valid source-owned anchors are unchanged.

### v158 table-child selector strings retain typed provenance (2026-08-05)

Table-cell child-list insertion selectors now require their present anchor kind,
anchor label, and insertion direction fields to remain strings at the
provenance boundary. Numeric or boolean carriers can no longer cross through
``str(...)`` and select a different child or action direction; the existing
blocking ``uk_replay_malformed_provenance_selector`` adjudication retains the
field witness. Valid ordered-list child insertions remain unchanged.

### v159 statutory table-alias witnesses retain typed provenance (2026-08-05)

Source-owned table-alias selectors now require their present rule id, match
mode, citation stem, and context carriers to remain strings before replay. A
numeric or boolean alias witness can no longer cross through ``str(...)`` and
authorize a different qualified live preimage; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the offending
field and bounded note. Valid source-pinned statutory aliases remain unchanged.

### v160 table source-context markers retain typed provenance (2026-08-05)

Table selectors now also require present parent, deictic, and exact-preimage
marker fields to remain strings before replay. A numeric or boolean source
context marker can no longer cross through ``str(...)`` and alter a
source-owned table gate; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded note. Valid source-context witnesses remain unchanged.

### v161 table selector routing retains typed provenance (2026-08-05)

Table selector routing fields now require their present mode, payload-mode,
direction, scope, and action carriers to remain strings before replay. A
numeric or boolean routing value can no longer cross through ``str(...)`` and
fall into a different table lane; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded note. Valid selector routing remains unchanged.

### v162 table preimage text retains typed provenance (2026-08-05)

Table-cell selectors now require present match, relation, deictic, and
source-witness text carriers to remain strings before replay. A numeric or
boolean preimage witness can no longer cross through ``str(...)`` and name a
different live cell; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded note. Valid source-owned preimage text remains unchanged.

### v163 schedule-list selectors retain typed scalar and list provenance (2026-08-05)

Schedule-list insertion, repeal, and replacement selectors now require their
present action, anchor, placement, source-context, and payload-text carriers to
remain strings at the provenance boundary. Plural ``anchors`` and
``replacement_texts`` carriers must also be lists of strings. Numeric, boolean,
or scalar/list-member values can no longer cross through ``str(...)`` and name
a different schedule entry, insertion lane, or replacement payload; the
existing blocking ``uk_replay_malformed_provenance_selector`` adjudication
retains the field and bounded shape witness. Valid schedule-list and
table-backed schedule selectors remain unchanged.

### v164 table geometry selectors retain typed anchor and context collections (2026-08-05)

Table-row geometry selectors now require present entry labels, source-anchor and
source-context markers, carrier metadata, and payload-shape witnesses to remain
strings at the provenance boundary. ``relating_texts``, ``row_anchor_texts``,
and ``source_payload_entries`` must also be lists of strings. Numeric, boolean,
or malformed collection members can no longer cross through ``str(...)`` and
select a different live row/table; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded shape witness. Valid table-row insert/replace and source-context lanes
remain unchanged.

### v165 historical table selectors retain typed claim identity (2026-08-05)

Source-pinned historical-table replacement selectors now require their claim
identity, section label, source statute/provision/hash, and logical-target
carriers to remain strings at the provenance boundary. A numeric or boolean
identity value can no longer cross through ``str(...)`` and authorize a
different physical table replacement; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the offending
field and bounded witness. Valid historical table-chain claims and their
unique-descendant replay lane remain unchanged.

### v166 schedule anchor ordinals retain integer provenance (2026-08-05)

Schedule-list selectors now require a present ``anchor_ordinal`` to remain a
JSON integer at the provenance boundary. A boolean, float, or string carrier
can no longer cross Python's ``bool``/``int`` boundary and select one member of
an otherwise ambiguous duplicate-anchor set; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded witness. Valid source-emitted ordinal disambiguation remains unchanged.

### v167 table recovery rule IDs retain string provenance (2026-08-05)

Table-row selectors now require the optional live-column recovery and
entry-group-column rule IDs to remain strings at the provenance boundary. A
false or numeric marker can no longer disappear through ``or \"\"`` and widen
the ordinary table-row lane or suppress a source-column gate; the existing
blocking ``uk_replay_malformed_provenance_selector`` adjudication retains the
offending field and bounded witness. Valid source-owned recovery markers remain
unchanged.

### v168 historical table counts retain integer provenance (2026-08-05)

Historical-table replacement selectors now reject boolean and other malformed
``expected_table_count`` carriers before the physical-table uniqueness check;
the legacy literal ``"1"`` remains accepted for compatibility. This prevents
Python's ``True == 1`` behavior from treating a malformed claim witness as an
authorized count, while the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded witness. Valid source-emitted count claims remain unchanged.

### v169 table entry-label collections retain string provenance (2026-08-05)

Table geometry selectors now require present ``entry_labels`` collections to
be lists of strings before replay. A numeric or boolean member can no longer
cross through ``str(...)`` and match a different live table cell; the existing
blocking ``uk_replay_malformed_provenance_selector`` adjudication retains the
field and bounded shape witness. Valid source-owned entry-label collections
remain unchanged.

### v170 table row replacement consumes the typed source column (2026-08-05)

The source-column table-row replacement lane now carries its resolved column
index on ``UKTableRowReplaceSpanResolution`` and replay consumes that typed
carrier. The executor no longer re-decodes ``selector["column_index"]`` with a
coercive ``int(...)`` after the source-owned row span has been authorized. A
missing typed column is a blocking ``missing_typed_source_column`` residual
with the raw selector witness; valid legacy digit-string columns still resolve
once in the table geometry resolver and preserve non-target cells unchanged.

### v171 selected-column integer carriers retain nested shape (2026-08-05)

Selected-column table selectors now validate their explicit ``column_indices``
collection and source→live ``selected_column_live_anchor_indices`` pairs at the
provenance boundary. A boolean, malformed pair, or non-integer member can no
longer become an empty/default recovery scope in the table resolver; the
existing blocking ``uk_replay_malformed_provenance_selector`` adjudication
retains the field and bounded shape witness. Legacy comma-separated digit
strings for ``column_indices`` remain accepted, and valid source/live pairs are
unchanged.

### v172 selector identity and alias-kind carriers retain string shape (2026-08-05)

The provenance boundary now validates the selector ``rule_id`` and the
source-table alias-kind collection. A numeric or boolean rule marker can no
longer be stringified into an unrelated selector identity, and a scalar alias
kind can no longer be expanded into character witnesses in replay evidence;
the existing blocking ``uk_replay_malformed_provenance_selector`` adjudication
retains the offending field and bounded shape witness. Valid selector rule IDs
and source-owned alias-kind lists remain unchanged.

### v173 remaining table/schedule index carriers retain integer shape (2026-08-05)

The provenance boundary now validates the remaining scalar table and schedule
indices: column/row/entry positions, column-insertion boundaries, beginning
insertion positions, and source-table row/column witnesses. Boolean, float,
collection, and other malformed values can no longer reach a phase-local
``int``/range guard as if they were legal coordinates; the existing blocking
``uk_replay_malformed_provenance_selector`` adjudication retains the field and
bounded witness. Legacy unsigned digit-string carriers remain accepted and
are still interpreted only by the owning resolver; valid selectors and their
replay outcomes remain unchanged.

### v174 provision-search caches obey source-root eviction (2026-08-05)

The optimized first-component provision number index and its filtered match
sets now use root-scoped caches and participate in ``evict_source_root_caches``.
They retain source ``_Element`` descendants, so leaving them on process-wide
``lru_cache`` keys could keep completed affecting-act trees alive after the
compile loop had evicted every other source context. The cache values and
document-order matching are unchanged; lifecycle tests now prove that evicting
one root leaves an unrelated root warm while releasing both provision-search
entries for the completed root.

### v175 table payloads consume normalized integer carriers (2026-08-05)

The post-validation table-row payload builders no longer re-coerce selector
indices with ``int(...)``. They now require the exact positive integer carriers
emitted by the table-selector lowering boundary and raise a typed local error
if a future or direct caller bypasses that boundary. Legacy digit-string
selectors remain accepted and normalized at their owning lowering gate; the
payload seam cannot turn a boolean, float, or arbitrary string into a column
coordinate after authorization.

The source-column list payload helper now enforces the same exact integer
carrier when it consumes a validated ``column_indices`` tuple; it no longer
uses ``int(...)`` to repair a late string witness.

### v176 table expansion width stays on the typed resolver waist (2026-08-05)

The table-row geometry resolver now carries the expanded physical column width
as ``UKTableRowInsertResolution.table_column_count``.  The two replay payload
expansion lanes (``each_column_entry_text`` and
``selected_columns_entry_list_rows``) consume that exact integer carrier;
``detail`` remains an evidence projection and is no longer re-decoded with
``int(...)`` after target resolution.  A direct/bypassing caller that omits or
malforms the carrier receives the existing blocking row-insert adjudication
with ``missing_typed_table_column_count`` and the bounded detail witness; no
row or sibling cell is mutated.  The valid resolver witness, full replay
guard-liveness path, and the existing 1,712-test schedule/replay shard cover
the production and negative paths.  Source-generated operations are
byte-identical; this closes a representation-regression seam rather than
changing table placement semantics.

### v177 copy-on-write table payloads retain identity stripping (2026-08-05)

The table-row insertion, table-row replacement, and anchored schedule-table
insertion lanes now retain the ``IRNode`` returned by
``strip_uk_identity_attrs_recursive``.  The helper is copy-on-write after the
mutable-IR migration, so discarding its return value let source ``eId``/``id``
attributes cross into replayed rows and risk duplicate identity.  Replay now
inserts/replaces sanitized clones while preserving the operation payload as
evidence.  Synthetic full-path regressions cover all three lanes and assert
that non-identity payload metadata and source payload immutability remain
unchanged; placement and geometry semantics are otherwise byte-identical.

### v178 source/live table-column recovery rejects coercive list members (2026-08-05)

The source/live table-column recovery binder now validates each
``column_indices`` member before constructing its typed source→live mapping.
Boolean, float, null, and other malformed list members remain an invalid
selector instead of being converted by ``int(...)`` into an executable column
number.  The established comma-separated digit-string carrier remains
accepted for compatibility.  Direct binder regressions cover the malformed and
legacy forms; the existing historical table recovery pipeline continues to
exercise the valid production path.

### v179 rewrite-witness enums and extraction flags retain typed shape (2026-08-05)

The rewrite-witness provenance decoder now validates the closed-world action and
target-facet vocabularies before rehydration, while retaining the shared legacy
``text_replace``/``text_repeal`` action aliases.  It also rejects present
extraction boolean fields whose JSON shape would otherwise be collapsed by
``bool(...)``.  Unknown action/facet values and coercive flags remain visible as
the blocking ``uk_replay_malformed_rewrite_witness_provenance`` finding with a
stable field-specific reason; no primary text or structural path can consume a
partially rehydrated witness.  The decoder now uses the common action codec so
valid legacy aliases continue to round-trip.

### v180 contingent-commencement claim scalars remain typed (2026-08-05)

The opt-in contingent-commencement claim deserializer no longer stringifies
present authored scalars.  Identifiers, source snippets, dates, resolutions,
and witness fields must already be strings; missing fields retain the existing
validator-facing defaults, while a present boolean/list/number/null is rejected
at the manual-claim store boundary.  The store keeps the row as
``uk_manual_claim_store_deserialization_error`` evidence and does not pass it to
the conditional-repeal gate.  This prevents a malformed authored carrier from
becoming an apparently valid claim that can authorize a PIT repeal.

### v181 source/feed reconciliation scalars remain typed (2026-08-05)

The replayable source/feed reconciliation claim now rejects present non-string
authored scalars before its validator and child-target resolution gate run.
Identifiers, source/effect surfaces, basis names, and lifecycle fields no longer
pass through ``str(...)`` coercion; omitted optional fields retain their existing
defaults.  The manual-claim loader accounts a malformed row as a typed
deserialization residual, so a boolean/list/number/null cannot become a
replayable source-named child target.

### v182 shared manual-claim scalar decoder covers historical table-chain replay (2026-08-05)

The repeated authored-claim scalar guard is now a frontend-local typed helper,
used by contingent-commencement, source/feed reconciliation, and the
source-pinned historical table-chain claim.  The latter can prepare a physical
table replacement for replay, so its source identities, hashes, dates, and
payload witnesses now reject present non-string carriers before validation or
operation preparation.  The manual store retains malformed rows as
deserialization residuals; valid claim round-trips and the source-pinned table
replay path are unchanged.

### v183 all remaining manual-claim scalars retain typed shape (2026-08-05)

The shared ``uk_claim_string_field`` decoder now covers the remaining manual
claim deserializers: application overlays, application deixis, savings
omissions, range-to-container resolutions, same-moment precedence,
appropriate-place insertions, historical source-chain insertion/substitution,
and historical table/text effects.  Present non-string identifiers, targets,
surfaces, bases, and witness fields are rejected before validators and replay
preparation; the manual store records each malformed row as a typed
deserialization residual.  Valid claim round-trips, non-string collection and
numeric witness handling owned by their local validators, and replayable
physical preparation remain unchanged.

### v184 lowered witness sidecars retain nested typed shape (2026-08-05)

The replay provenance guard now validates the nested source, effect,
applicability, extraction, expansion, rewrite, and insertion-anchor scalar
fields before ``witness_sidecars`` rehydrates them.  Present non-string or
non-optional values can no longer be collapsed by ``str(...)`` (or by a
defaulting ``None`` path) into a different witness that influences replay
adjudication, source-anchored placement, or lifecycle evidence.  Legacy omitted
optional fields and the valid JSON sidecar shape remain compatible; malformed
carriers are retained as the existing blocking
``uk_replay_malformed_rewrite_witness_provenance`` finding with the stable
field-specific reason.

### v185 source-context selector scalars retain typed shape (2026-08-05)

The selector provenance registry now covers the remaining source-context
carriers used by table and structural recovery: source anchor child labels,
source-parent range/section labels and recovery rules, and source-table context
parent/rule/section witnesses.  A present non-string value in any of these
fields is rejected at the existing selector waist before a lowerer can
``str(...)`` it into a different table or structural target.  Valid legacy
selectors remain unchanged; the full replay path records the blocking
``uk_replay_malformed_provenance_selector`` receipt with the field witness.

### v186 remaining source-deictic selector witnesses retain typed shape (2026-08-05)

The selector registry now also covers the source-deictic and table-context
strings consumed by table preimage and target recovery: deictic antecedent,
resolution, sibling/source identifiers and titles, source target-title
witnesses, principal-act witnesses, and the inherited table-context
instruction.  The deictic source-id witness collection is validated as a
string list.  Malformed present carriers remain blocking
``uk_replay_malformed_provenance_selector`` residuals instead of being
stringified into a different preimage or source-owned recovery lane; valid
selectors are unchanged.

### v187 replay adjudications retain their owning phase (2026-08-05)

The shared UK replay-adjudication constructor now stamps every replay residual
with the owning frontend phase using the existing phase-discipline classifier.
Replay findings can therefore be grouped alongside lowering and manual-frontier
records without each executor call site inventing (or omitting) an owner.  This
is evidence-only: the field does not filter operations, grant authority, or
change materialized legal state.  The prepare-filter production path and the
non-real replay/schedule shards retain their prior replay outcomes.

### v188 replay-lint projections retain their owning phase (2026-08-05)

The adapter that projects generic replay-fold lint findings into UK
adjudications now applies the same owner-phase stamp as direct replay
adjudications.  Text-duplication and flattened-sublist residuals therefore
remain attributable to ``replay_invariants`` after crossing the compatibility
bag, including schedule findings; the adapter still changes neither replay
authority nor legal state.

### v189 replay-product receipts retain invariant ownership (2026-08-05)

The guard-liveness receipt and strict fold-exit dossier admission record now
carry the existing ``replay_invariants`` owner explicitly.  Their public
``phase`` values still describe the replay/replay-products emission lane, but
downstream residual reports can attribute the evidence to the invariant owner
without re-deriving it from a kind or phase string.  This remains
classification-only: strict admission and liveness receipts do not authorize
or rewrite materialized legal state.

### v190 UK fold-exit probes retain their invariant owner (2026-08-05)

The UK ``probe_base`` shim now wraps the shared core probe envelopes and stamps
``owner_phase=replay_invariants`` on both observed and skipped probe records.
The core factory remains jurisdiction-neutral and keeps its emission phase;
the UK-owned shim is the phase boundary for the UK fold-exit probes and
per-operation invariant observations.  This makes every UK probe residual
explicitly groupable without kind/phase re-derivation, while preserving the
observation-only authority firewall.

### v191 connector-sibling payload kinds fail closed (2026-08-05)

The connector-sibling lowerer no longer defaults a missing or malformed source
payload ``kind`` to ``paragraph``.  The source-owned payload boundary now
requires a mapping with string ``kind``, ``label``, ``text``, and ``target``;
missing fields, unknown IR kinds, and non-mapping carriers remain a blocking
``uk_effect_after_paragraph_insert_connector_payload_shape_rejected`` record
with the bounded carrier witness.  Valid paragraph/item/schedule sibling
inserts are byte-stable, while malformed carriers cannot invent a structural
payload or replay target.

### v192 structured-tail payload kinds fail closed (2026-08-05)

The source-carried structured-tail lowerer now validates its proved
``paragraph``/``item`` payload-kind carrier before constructing child replace
operations.  A missing or unknown kind remains a blocking
``uk_effect_source_carried_structured_tail_payload_kind_rejected`` residual
with the bounded value witness; it can no longer be coerced into a paragraph
and thereby cross a parent/child granularity boundary.  Existing subsection
paragraph and schedule item source forms retain their prior operations.

### v193 labelled-series anchor patch kinds fail closed (2026-08-05)

The labelled-series source parser now carries an explicit
``append_text_end`` or ``replace_final_full_stop`` anchor-patch kind.  The
lowerer rejects a missing or unknown kind as a blocking
``uk_effect_after_paragraph_insert_labelled_series_anchor_patch_kind_rejected``
residual before emitting either the punctuation patch or structural siblings;
it no longer silently selects append semantics for a malformed carrier.

### v194 single-label paragraph payloads fail closed (2026-08-05)

The source parser now states the single-label inserter's root payload kind as
``paragraph``.  Its lowerer validates the payload mapping, required string
fields, target conversion, recursive node shape, and paragraph granularity;
missing/unknown/wrong-granularity carriers remain blocking
``uk_effect_after_paragraph_insert_single_label_payload_shape_rejected``
residuals instead of inheriting a paragraph default or raising after partial
lowering.

### v195 subsection-range insertion payloads fail closed (2026-08-05)

The subsection-range/at-end insertion lowerer now owns malformed source
carriers explicitly.  Missing extracted payloads, missing ``BlockAmendment``
containers, malformed label sequences, and source/payload label disagreement
produce blocking
``uk_effect_after_section_subsection_range_insert_payload_shape_rejected``
residuals rather than disappearing as an empty operation list.

### v196 UK rule catalog closes the post-hardening accounting gap (2026-08-05)

The believed-spec catalog now covers the 104 static UK rule IDs introduced by
the source-owned table recoveries, historical/manual claim gates, malformed
provenance receipts, replay invariant dossiers, and recent payload-shape
guards.  The catalog entries are descriptive evidence only: they do not grant
replay authority, alter lowering, or convert a manual/source frontier into an
operation.  The static discovery gate therefore returns to a complete
cataloged population while dynamic rule-id families remain explicitly
excluded by their named prefix/suffix policy.

### v197 labelled-series payload carriers fail closed (2026-08-05)

The labelled-series lowerer now validates the source-owned carrier before it
constructs either the semicolon patch or labelled paragraph siblings.  A
non-mapping carrier, missing structural field, empty/non-sequence payload list,
non-mapping payload, or missing/non-string payload field produces a blocking
``uk_effect_after_paragraph_insert_labelled_series_payload_shape_rejected``
residual with a bounded witness.  Payload target references are parsed at the
same boundary before replay authority is emitted.  The existing anchor-patch
kind rejection remains distinct, and valid P2/P3/P4 source forms are
byte-stable; malformed compatibility carriers can no longer crash, coerce an
address, or emit a partial patch-and-sibling operation set.

### v198 structured-tail payload carriers fail closed (2026-08-05)

The source-carried structured-tail lowerer now validates the carrier and its
ordered child payload sequence after the existing payload-kind gate.  A
non-mapping carrier, empty/non-sequence payload list, non-mapping child, or
missing/non-string label, text, or target reference produces a blocking
``uk_effect_source_carried_structured_tail_payload_shape_rejected`` residual
with a bounded witness.  Target references are parsed before any child
replacement is emitted, so malformed compatibility carriers cannot crash, turn
non-string values into legal addresses, or leave a partially emitted replace
set.  Existing paragraph/item source forms and the distinct unknown-kind
residual remain unchanged.

### v199 definition-child substitution carriers fail closed (2026-08-05)

The source-owned definition-child structural substitution lowerer now validates
its carrier, replacement payload, and nested roman-child sequence before
constructing the replacement item.  Missing/non-string identity fields,
non-mapping or missing payloads, malformed child sequences, and malformed child
labels/texts produce a blocking
``uk_effect_definition_child_structural_substitution_payload_shape_rejected``
residual with a bounded witness.  The valid source grammar remains byte-stable;
malformed compatibility carriers can no longer become a guessed item or
subparagraph tree through ``str`` coercion or tuple iteration.

### v200 definition-child sibling carriers fail closed (2026-08-05)

The source-owned definition-child sibling inserter now validates its carrier,
optional subsection/connector context, and ordered payload sequence before
constructing connector patches or item inserts.  Missing/non-string identity
fields, malformed optional context, an empty/non-sequence payload list, a
non-mapping payload, or missing/non-string label/text/target reference produces
a blocking
``uk_effect_definition_child_structural_sibling_insert_payload_shape_rejected``
residual with a bounded witness.  Valid parent-context and block-amendment
forms remain unchanged; malformed carriers can no longer synthesize a
definition path or partially emit sibling operations.

### v201 parent quoted-child carriers fail closed (2026-08-05)

The source-carried parent quoted-child lowerer now validates its carrier,
target reference, replacement text, and source-anchor preimage before emitting
the parent text patch.  Non-mapping carriers and missing/non-string fields
produce a blocking
``uk_effect_source_carried_parent_quoted_child_substitution_payload_shape_rejected``
residual with a bounded witness; target conversion failures remain typed rather
than being turned into a coerced address.  Valid labelled child source forms
retain their existing parent-scoped patch and evidence.

### v202 inserted-subsection child-range carriers fail closed (2026-08-05)

The source-carried inserted-subsection child-range lowerer now validates its
replacement payload sequence and trailing repeal-target sequence before
emitting any replace or repeal operation.  Non-mapping carriers, malformed
payload fields/targets, and missing/non-string trailing targets produce a
blocking
``uk_effect_source_carried_inserted_subsection_child_range_substitution_payload_shape_rejected``
residual with a bounded witness.  Valid range payloads remain source-scoped and
byte-stable; malformed carriers cannot coerce a target or partially widen the
repeal range.

### v203 definition-child range fragments fail closed (2026-08-05)

The same-label definition-child range lowerer now validates its target reference,
ordered fragment sequence, and every source/replacement witness field before
emitting child text patches.  Non-mapping carriers, malformed fragment
sequences, and missing/non-string fragment fields produce a blocking
``uk_effect_definition_child_range_substitution_payload_shape_rejected``
residual with a bounded witness.  Valid range substitutions remain bounded to
their source-named definition children; malformed carriers cannot coerce a
preimage or replacement into replay authority.

### v204 connector-sibling carriers fail closed (2026-08-05)

The after-paragraph connector-sibling lowerer now validates the carrier before
recording its lowering observation or constructing either operation.  A
non-mapping carrier, missing/non-string ``anchor_target`` or ``anchor_patch``,
or an anchor target that cannot be converted to a ``LegalAddress`` produces a
blocking ``uk_effect_after_paragraph_insert_connector_carrier_shape_rejected``
residual with a bounded witness.  The existing payload-shape residual remains
distinct for malformed sibling payloads; valid connector-tail patches and
inserts are unchanged, while malformed compatibility carriers cannot crash,
coerce an address, or emit a partial patch-and-insert pair.

### v205 single-label carriers fail closed (2026-08-05)

The single-label after-paragraph lowerer now validates its carrier before
recording the lowering observation or constructing a sibling insert.  A
non-mapping carrier or missing/non-string ``section``, ``subsection``, or
``anchor_label`` produces a blocking
``uk_effect_after_paragraph_insert_single_label_carrier_shape_rejected``
residual with a bounded witness.  The existing payload-shape residual remains
distinct for malformed paragraph payloads; valid source rows are unchanged,
while malformed compatibility carriers cannot crash or synthesize a sibling
anchor through string coercion.

### v206 subsection-range carriers fail closed (2026-08-05)

The after-section/subsection range lowerer now validates its carrier before
recording the lowering observation or inspecting the source ``BlockAmendment``.
A non-mapping carrier or missing/non-string ``section`` or ``anchor_label``
produces a blocking
``uk_effect_after_section_subsection_range_insert_carrier_shape_rejected``
residual with a bounded witness.  The existing payload-shape residual remains
distinct for malformed source geometry or ordered labels; valid range and
at-end insertions are unchanged, while malformed compatibility carriers cannot
crash or synthesize a sibling range anchor through coercion.

### v207 schedule-list selectors fail closed (2026-08-05)

The schedule-list insertion lowerer now validates each source-owned selector
before merging parent context or constructing schedule-entry operations.  A
non-mapping selector, missing/non-string required placement field, or unknown
direction produces a blocking
``uk_effect_schedule_list_entry_selector_shape_rejected`` residual with a
bounded witness.  Valid schedule and local-list insertions remain unchanged;
malformed selector carriers cannot crash, default a direction, or turn a
coerced anchor into replay authority.

### v208 connector-child selectors retain shape residuals (2026-08-05)

The connector-before-child schedule selector now crosses the same typed shape
gate before its contextual text patch and child insert are built.  A malformed
carrier, missing connector/child field, or unsupported child kind produces the
existing blocking ``uk_effect_schedule_list_entry_selector_shape_rejected``
residual with a bounded witness; the former unknown-kind default to a generic
schedule entry is gone.  Valid paragraph, subparagraph, and subsection forms
remain byte-stable, while malformed selectors cannot emit a partial pair of
operations.

### v209 schedule-entry repeal selectors fail closed (2026-08-05)

The schedule-list repeal lowerer now validates the selector before recording
the repeal observation or constructing an entry-level deletion.  A
non-mapping carrier, malformed target reference, missing/empty anchor sequence,
or non-string anchor produces the existing blocking
``uk_effect_schedule_list_entry_selector_shape_rejected`` residual with a
bounded witness.  Valid single and plural entry repeals remain unchanged;
malformed selectors cannot crash or broaden a deletion to the schedule carrier.

### v210 schedule-entry replacement selectors fail closed (2026-08-05)

The schedule-list replacement lowerer now validates the selector before
recording its observation or constructing a replacement payload.  A
non-mapping carrier, malformed anchor/target/replacement text, or malformed
replacement sequence produces the existing blocking
``uk_effect_schedule_list_entry_selector_shape_rejected`` residual with a
bounded witness.  Valid singular and indexed multi-entry replacements remain
unchanged; malformed selectors cannot coerce an anchor or emit a replacement
with an invented payload sequence.

### v211 table-cell child-list payloads fail closed (2026-08-05)

The table-cell child-list insertion lowerer now owns every source-recognized
``table_child_structural_insert`` shape.  A missing or non-tuple ordered-list
payload, unsupported item cardinality, non-mapping item, missing/non-string
label or text, malformed list-type/decoration field, or missing containing
target produces the blocking
``uk_effect_table_cell_child_list_insert_payload_shape_rejected`` residual
with a bounded payload witness.  The lowerer returns ``handled=True`` without
an operation, so the claim cannot fall through to a generic table/text lane or
be silently dropped.  A valid one-item ``OrderedList`` remains byte-stable and
continues to use the existing source-owned selector and replay path; the
production-path regression covers the empty-payload negative shape.

### v212 table-cell child-list replay payloads remain typed (2026-08-05)

The table-cell child-list replay seam now validates the payload label/text and
optional list-type/decoration fields before constructing the ordered-list
metadata carrier.  A non-string field produces the existing blocking
``uk_replay_table_cell_child_list_insert_unresolved`` residual with
``reason_code=invalid_payload_string_witness`` and a bounded raw witness; replay
does not stringify boolean, numeric, or object payload attributes.  Empty
list-type and decoration values remain valid.  Valid lowering/replay output is
byte-stable, and the production-path regression covers coercion attempts for
each payload field.

### v213 replay target-address carriers fail closed (2026-08-05)

The UK replay entry now validates the complete ``LegalAddress`` carrier before
target derivation or lookup: the target object, every path pair and string
field, the typed facet, compartment root, and ordinal pairs.  A malformed
carrier produces the blocking ``uk_replay_malformed_target_address`` residual
with an exact field, reason code, and bounded raw witness.  Target lookup may
therefore neither stringify a boolean/number/object into a legal address nor
crash part-way through dispatch.  The production-path regression drives each
malformed carrier through ``replay_uk_ops`` and proves the statute is unchanged;
a valid typed address remains replay-authorized and byte-compatible.

### v214 point-alias normalization preserves address identity (2026-08-05)

The UK replay prepare waist's named ``point`` → ``item`` address-alias
normalization now changes only the source-kind alias it owns.  It preserves the
typed facet, duplicate-label ordinal selectors, and compartment root carried by
the original ``LegalAddress``.  Previously, taking the alias branch rebuilt an
address without ``ordinals`` or ``root`` and could therefore erase identity or
scope evidence before replay/core processing.  The existing
``uk_address_alias:point_to_item`` provenance witness remains the owner; the
production prepare-path regression proves the normalized path and all other
address fields together.

### v215 metadata target splitting is input-order independent (2026-08-05)

The UK metadata target splitter no longer uses the previously accumulated
output list to decide whether the current adjacent-parenthesis reference was
expanded.  The old prefix check could discard an explicit later target such as
``s. 1(a)(i)`` after ``s. 1(1)`` merely because both strings began with
``s. 1``; reversing the comma units retained both.  The fixed-prefix sibling
production now records whether that production itself emitted output and only
then consumes the input unit.  Fully qualified nested references otherwise
pass through unchanged.  Order-paired parser regressions and the production
effect compiler prove that both explicit source targets lower to two typed
operations, closing the silent-drop/conservation defect without adding a new
target inference.

### v216 archive effect generations require a complete page certificate (2026-08-08)

Archive-backed effect loading now treats page one’s nonnegative
legislation:totalPages as a generation witness, not merely stale-page cleanup
metadata.  The loader builds a typed page certificate before parsing: every
declared page must have exactly one locator and a payload whose root is an
effects feed; duplicate/invalid locators, missing payloads, conflicting page
counts, and missing declared pages remain blocking source-pathology residuals.
The complete page-one witness is retained for an explicit totalPages=0 empty
generation, while stale numbered history beyond the declaration remains
withheld under the existing nonblocking receipt.  A partial or uncertified
archive generation therefore cannot leak its valid prefix into replay.
Production regressions cover missing pages, duplicate page-one history, absent
page counts, and the real ukpga/1961/33 page-33 gap.

### v217 duplicate effect identities are adjudicated before lowering (2026-08-08)

The effects parser now groups non-empty EffectId values within one parsed feed
generation before any source selection or lowering. Semantically identical
duplicates retain the first deterministic row and emit
uk_effect_feed_duplicate_effect_id_deduplicated_recorded. Competing variants
are all withheld under the blocking
uk_effect_feed_duplicate_effect_id_conflict_rejected residual; unrelated effect
ids remain available, so one ambiguous source identity cannot erase the whole
feed. The semantic identity key excludes only the editorial Modified timestamp
and retains action, target, source, extent, savings, and temporal witnesses.
Synthetic identical/conflicting rows and the real asp/2002/13 duplicate
variants exercise the production loader.

### v218 substitution action families are not inferred from letter suffixes (2026-08-08)

The letter-suffix payload normalizer no longer blanket-promotes a structural
``REPLACE`` to ``INSERT`` merely because the target label is alphanumeric and
the payload label matches.  Promotion now requires the typed source-anchor
recognizer's scoped ``after … insert`` production, and the recognized anchor
must equal the target's numeric-stem sibling.  A literal ``For … substitute—``
therefore remains REPLACE; if the target is absent, replay's existing
strict-visible recovery/manual frontier owns that uncertainty rather than a
lowering heuristic inventing an action family.  Synthetic positive, mismatched
anchor, and substitution-family negatives plus the real-shaped
``ukpga/2006/52 s.132(1A)`` compiler regression cover the boundary.

### v219 mixed effect-feed pages remain an acquisition frontier (2026-08-08)

The read-only effect-feed acquisition classifier no longer treats any
non-empty page as complete when another indexed page is absent, malformed, or
an HTTP error.  Such a page set is classified as the typed
``feed_partial`` frontier, with the successful page and every hard coverage
defect retained in deterministic ``reasons`` and per-page diagnostics.  A
well-formed empty sibling remains compatible with the existing pagination
contract; it does not by itself turn a non-empty generation into a frontier.
Synthetic production-path regressions cover missing payloads, parse failures,
order independence, total enum reachability, and nonblocking diagnostic
emission.  The current archive census has no mixed page set, so this closes a
latent false-green class without claiming a corpus witness.

### v220 source action inference requires a typed amendment instruction (2026-08-08)

The missing-action lane no longer lets a raw ``repeal``/``replace``/``insert``
substring or an unrelated ``from … to`` range select a replay action.  A single
bounded source-action recognizer now owns explicit imperative/passive amendment
productions (including plural and ``omitting`` forms), preserves the existing
repeal/replace/insert family precedence for mixed instructions, and emits the
blocking ``uk_effect_source_action_inference_unresolved_rejected`` residual when
an action-like surface mention has no complete instruction.  Repeal-table
inference additionally requires the extracted XML table shape and the existing
repeal-table source witness; a title or contextual mention alone cannot self-
declare a table.  Compound lettered text patches use the bounded section /
subsection target bridge, preserving one typed text patch per source fragment.
Synthetic contextual/negated/range negatives, explicit-formula witnesses,
production compiler guard-liveness, and the full UK schedule/action shard
exercise the boundary. The archived ``ukpga/1961/33`` feed-generation miss
assertions are owned by the page-certificate frontier, not this parser change;
when the typed incomplete-generation residual is present, the miss tool keeps
those claims on the source-pathology frontier instead of pretending replay had
a complete effect stream.

### v221 explicit UK address roots survive canonicalization (2026-08-08)

UK address canonicalization now preserves an explicit ``root`` selector even
when the path is schedule-shaped or otherwise inconsistent.  Only a rootless
legacy schedule receives the migration stamp ``root="supplements"``; an
explicit ``body`` or unknown root is retained so the replay root firewall can
reject it with ``root_path_mismatch_body_schedule`` or
``root_unknown_for_uk_statute`` instead of silently rerouting to the schedule
compartment.  The production replay regression canonicalizes an explicit body
schedule target, proves the statute is unchanged, and asserts the typed
root-mismatch adjudication; rootless schedules retain their existing
supplements routing.

### v222 target refinements preserve address-compartment and ordinal witnesses (2026-08-08)

UK lowerers frequently refine a parsed target into a heading facet, a carried
child text target, or an explicitly numbered schedule entry.  Those operations
change only the facet/path shape; they must not erase the address's compartment
root or duplicate-label ordinal witness.  The refinement paths now use typed
`LegalAddress` replacement that preserves unchanged metadata, while a payload
selector that changes the leaf kind deliberately drops only the old leaf's
ordinal and retains ancestor witnesses.  Production heading compilation,
source-carried child text, and numbered schedule-entry regressions cover the
rooted/ordinal-preservation boundary; no fallback routing or new replay
authority is introduced.

### v224 recovery allowances are compartment-bound (2026-08-08)

The UK seam's recovery validator now checks more than a catalogued rule id.  A
declared recovery allowance must use the registered recovery kind and carry a
rooted path whose compartment matches the operation target (with whole-act's
explicit body/supplements union as the only broad case).  A valid rule cannot
therefore be reused to authorize a supplement write from a body operation, and
path-only or unregistered carriers remain rejected findings.  The guard-liveness
test drives a wrong-root allowance through the full `IRStatute` apply seam and
asserts both allowance rejection and the resulting boundary observation.

### v223 rootless schedule targets are stamped before replay (2026-08-08)

The UK replay waist now treats a schedule-shaped `LegalAddress` with no
explicit root as a legacy surface carrier only.  It creates one typed
`root="supplements"` operation before target validation, lookup, mutation,
receipt, and event production; the original rootless address survives only as
the source-facing normalization witness.  This prevents a later lookup from
re-authorizing a raw path-kind sniff, and rooted recovery helpers carry the same
compartment through their parent targets.  Production replay regressions prove
the schedule mutates, body state stays unchanged, and mutation events/receipts
use the supplements coordinate.

### v225 derived UK targets retain the complete address carrier (2026-08-08)

The secondary UK lowering/replay helpers now derive child, parent, table, and
pseudo-parent targets with typed `LegalAddress` replacement. Path truncation
filters ordinal coordinates to the surviving prefix; leaf replacement drops
only the obsolete leaf witness; path extension carries ancestor witnesses. In
all cases the explicit compartment root remains attached, so a derived target
cannot silently fall back to body or lose duplicate-label disambiguation. The
synthetic metadata suite covers definition-child, word-level child, sibling,
table-marker, pseudo-parent, schedule-part, and schedule-table transformations,
while existing schedule/table/definition production cases remain green. This
is a bounded secondary-carrier closure; the ledger's full inventory remains
open for constructors not yet audited.

### v226 replay recovery diagnostics retain rooted lookup coordinates (2026-08-08)

Replay's malformed-target and source-carried recovery helpers now derive every
parent, grandparent, host, wrapper, and synthesized child lookup through one
typed prefix carrier. The helper preserves the operation's explicit address
root and trims only ordinal witnesses that point beyond the derived path. This
keeps a recovery probe in the same compartment as the operation and prevents a
duplicate-label witness from being discarded while the diagnostic is being
constructed. The focused replay/write-receipt regressions remain green; the
broader secondary `LegalAddress` constructor inventory is still tracked as an
open totality item.

### v227 replay and lowering refinements preserve address metadata (2026-08-08)

The remaining high-traffic UK refiners now carry complete address metadata
through invariant-scope lookup, replace/renumber recovery, source-text target
rebound, insertion-anchor construction, metadata destination correction,
enacted schedule-row refinement, and whole-Act snapshot emission. Leaf
replacement filters obsolete leaf ordinals while preserving ancestor
witnesses; schedule-derived evidence remains explicitly supplements-rooted.
This closes several rootless side-channel paths without widening target scope;
the constructor inventory remains a live audit until every remaining
path-derived carrier is classified.

### v228 lowered-witness sidecars preserve rooted addresses (2026-08-08)

The JSON-safe UK lowered-witness carrier now persists both `root` and sparse
duplicate-label `ordinals` alongside path and facet. Rehydration restores those
typed fields; present malformed roots or ordinal entries produce the existing
blocking typed-shape residual, while legacy sidecars that omit the optional
fields remain readable with the historical defaults. This prevents evidence
from changing target identity merely by crossing the persistence boundary.

### v229 replay snapshot projections retain compartment roots (2026-08-08)

UK timeline/snapshot evidence now roots physical leaf and top-level snapshot
targets in the same compartment as the operation; schedule-shaped physical
paths receive the typed supplements root when the legacy operation was
rootless. This keeps a `lo_ops_out` projection from becoming a body lookup on a
duplicate schedule/body label, without changing replay state or inventing a
new target. A production snapshot witness pins the rooted target.

### v230 source and table target refinements retain complete address metadata (2026-08-08)

The remaining audited source/table refiners now derive letter-suffix anchors,
pseudo-definition parents and children, mixed repeal-table parents and child
targets, and fee-table child refinements through typed `LegalAddress`
replacement. Prefix truncation keeps only ordinal witnesses for surviving
coordinates; path extension carries the parent's compartment and ancestor
witnesses. Existing heading/cross-heading expectations now assert the explicit
supplements root in their emitted target/diagnostic projection. The focused
schedule/replay family (606 tests) and metadata/write-receipt family (450
tests) pass with targeted ruff and `ty`; the broader secondary constructor
inventory remains open under the totality ledger.

### v231 replay target reductions retain ordinal coordinate frames (2026-08-08)

Schedule-parent retargets, inserted schedule-part payload normalization, table
marker parent reductions, mixed repeal-table splits, table-cell text context,
and source-carried structural sibling extensions now use typed address
replacement rather than path-only reconstruction. A prefix reduction drops
only the removed leaf's ordinal; a child extension keeps the existing root and
all ancestor witnesses. The production schedule compiler (1,436 tests), replay
and write-receipt shard (407 tests), and rooted/ordinal metadata suite (10
tests) are green with targeted ruff and `ty`; the remaining constructor
inventory is still tracked as an open totality item.

### v232 replay recovery projections retain target compartments (2026-08-08)

Root-scoped replay recovery now carries the target compartment into recursive
descent, source-parent schedule-item, and ambiguous-candidate diagnostic
addresses. The table ancestor-candidate lane likewise preserves the explicit
root and surviving ordinal prefix instead of retrying a body-only candidate;
nested-renumber child EID derivation carries the destination ordinal frame.
These are evidence/projection fixes only: replay authority remains the typed
operation and resolver. The focused target-resolution set (270 tests), full
replay/write-receipt shard (407 tests), and metadata suite (12 tests) pass with
targeted ruff and `ty`; the wider constructor inventory remains open.

### v233 appropriate-place schedule claims emit rooted table targets (2026-08-08)

The authored appropriate-place claim gate already owns a validated table-row
container, but a `schedule-*` claim still emitted a rootless target and relied
on replay's legacy schedule stamp. The gate now maps that typed container kind
to `root="supplements"` at emission; body-section claims remain rootless body
addresses. This moves the compartment proof to the claim/lowering waist while
leaving unvalidated claims withheld. Appropriate-place claim/realization and
source-adjudication tests (58 combined) plus targeted ruff and `ty` pass.

### v234 schedule Group-note residuals retain their compartment root (2026-08-08)

The typed parser for explicit `Schedule + Group + Note` references already
preserves the modeled note carrier as a non-executable residual, but returned a
rootless address while the general schedule parser stamped the supplements
compartment. The parser now emits the typed `supplements` root without applying
the executable schedule path canonicalizer, so `subparagraph` note carriers
remain intact in rejection diagnostics and modeled-target projections. The
direct parser and production `affected_provisions` path are covered, including
the child-item and multi-child negative forms; the full UK schedule compiler
(1,437 tests) and targeted ruff/`ty` pass.

### v235 replay preparation preserves move-destination address aliases (2026-08-08)

The UK replay-preparation alias seam normalized `point` to the executable
`item` kind on operation targets, anchors, and renumber destinations, but left
the neutral `move_destination` address-bearing rider untouched. Preparation now
normalizes that carrier through the same typed alias path and retains its root
and duplicate-label ordinal witnesses. A production prepare-path regression
drives a rooted schedule move-destination carrier; the full replay/adjudication
shard (393 tests) and targeted ruff/`ty` pass. No current UK source producer
emits this rider, so this closes the carrier seam without widening replay.

### v236 replay target lookup honors rooted ordinal coordinates (2026-08-08)

UK replay target lookup now treats `LegalAddress.ordinals` as an executable
coordinate frame instead of resolving every duplicate `(kind, label)` by the
first candidate. The EID fast path is bypassed when an ordinal is present;
schedule-root selection admits the requested duplicate schedule label; direct
child and named recovery candidates select the requested sibling occurrence;
and the target-lookup cache key includes both the explicit compartment root and
ordinal frame. Out-of-range ordinals remain unresolved rather than falling back
to a different sibling. Production-path regressions replace the second of
duplicate body sections and resolve the second of duplicate schedules through
both rooted and legacy rootless carriers; the full replay/adjudication shard
(395 tests), full schedule compiler (1,437 tests), and targeted ruff/`ty` pass.

### v237 conserved replay partitions duplicate operation ids positionally (2026-08-08)

The UK conserved replay wrapper previously counted landed writes by `op_id` and
then assigned that budget back to input order. Because UK lowering legitimately
reuses an id for sibling legs, a prepare-filtered leg could be reported as
accepted while a later landed leg received the rejection witness. Preparation
now carries original input positions through alias normalization and ordering;
the seam emits one landed boolean per preparation-accepted position; and the
conserved `FilterResult` joins those positions directly. Duplicate ids remain
allowed, but no longer act as identity. A production same-id malformed-then-
landed witness pins the rejected target-carrier receipt and the landed
replacement; the UK replay/adjudication/apply/receipt/guard set (422 tests),
full schedule compiler (1,437 tests), and targeted ruff/`ty` pass.

### v238 structured-tail replay consumes typed source evidence (2026-08-08)

Structured-tail child replacement lowering now carries a validated typed
selector witness (`trim_selector`, quoted source anchor, and range mode) in
the UK lowered-operation sidecar. Replay requires that carrier together with
the registered lowering rule and no longer re-parses `OperationSource.raw_text`
or an extraction witness to decide how to trim a parent. Missing or malformed
selectors remain blocking lowering residuals; raw-only operations therefore
cannot silently acquire the parent-tail mutation. Production-shaped replay,
raw-only negative, sidecar projection, malformed-carrier, and compiler
regressions pass; the UK replay/adjudication/source/write-receipt set (788
tests), full schedule compiler (1,437 tests), and targeted ruff/`ty` pass. The
broader UK audit still tracks other replay recovery helpers for the same
typed-waist/reach-back property.

### v239 RENUMBER destination roots are compartment-consistent (2026-08-08)

UK RENUMBER replay now canonicalizes the source and destination addresses and
rejects a destination whose compartment differs from the source before any
descendant, sibling, promotion, or nested-split shape can run. A destination
root is not a relocation permission; cross-compartment identity changes need a
typed MOVE/migration lane. The new source-shape residual preserves both roots
and the exact destination witness, while same-compartment rootless legacy
addresses retain their existing body/supplements normalization. The production
cross-root relabel reproduction, replay ownership/catalog checks, full replay
shard (398 tests), schedule compiler (1,438 tests), write-receipt/apply/guard
set (26 tests), and targeted ruff/`ty` pass.

### v240 unsupported MOVE operations remain conserved (2026-08-08)

The neutral `StructuralAction.MOVE` member can now cross the UK replay waist
without an unhandled enum exception. Because UK has no typed relocation or
migration lowerer yet, dispatch emits the existing strict-blocking
`uk_replay_unsupported_action` finding with the explicit
`uk_move_relocation_unlowered` reason, keeps the destination witness in the
receipt, and leaves the statute state unchanged. The conserved wrapper places
the op in the rejected lane rather than dropping it or pretending a relabel is
a move. Production unsupported-MOVE replay, full replay shard (399 tests),
schedule compiler (1,438 tests), replay-conservation/guard/write-receipt set
(35 tests, one expected skip), and targeted ruff/`ty` pass. A future MOVE
implementation must add typed migration/lineage evidence before enabling
replay.

### v241 migration events retain rooted statute compartments (2026-08-08)

UK replay mutation paths carry an evidence-only `lawvm_root/body` or
`lawvm_root/supplements` prefix, but migration-event projection previously
treated that prefix as an ordinary path segment. The resulting
`LegalAddress` was rootless and made body/supplement lineage events
compartment-ambiguous; move-versus-renumber classification could also ignore a
cross-root parent difference. The migration emitter now decodes the rooted
prefix into `LegalAddress.root` and compares root plus parent path when
classifying a pair. Synthetic rooted-path and production body-RENUMBER
regressions pass, along with the replay/migration/lineage set (422 tests), full
schedule compiler (1,438 tests), replay-conservation/write-receipt set (34
passed, one expected skip), and targeted ruff/`ty`. `MutationEvent` still has
no ordinal carrier, so duplicate-label ordinal preservation remains an open
follow-up rather than an inferred migration fact.

### v242 migration events retain source effective dates (2026-08-08)

UK structural mutation events previously had no typed carrier for the source
operation's effective date, so the migration projection emitted a blank
``MigrationEvent.effective`` and lineage consumers could not order a move or
renumber in its legal-time wave without reaching back to the operation. The
shared ``MutationEvent`` now carries ``source_effective``; UK replay stamps it
at the same root-projection seam that owns the mutation paths, and the
migration emitter forwards it as typed evidence. Synthetic legacy events still
remain valid with an empty date. Effective-date projection, production replay
wiring, replay/adjudication (427 tests), schedule compiler (1,438 tests),
conservation/write-receipt (34 passed, one expected skip), and targeted
ruff/``ty`` regressions pass. Ordinal coordinates remain unavailable on the
structural event carrier and are not inferred here.

### v243 miss reports conserve incomplete effect-feed frontiers (2026-08-08)

The two live ``ukpga/1961/33`` ``uk-misses`` assertions previously treated the
certified missing page 33 as a replay regression, even though acquisition had
correctly withheld the incomplete effect generation. The tests now inspect the
typed ``blocking_rejection_rule_counts`` surface and skip only when
``uk_effect_feed_generation_incomplete_rejected`` is present; complete feeds
still execute the original 6A–6E and 17(1B)/(1C) coverage assertions. The
generation-certificate tests remain the owner of the missing-page witness.
The full UK shard is now 5,454 passed and 16 skipped, with no failures; targeted
ruff/``ty`` pass.

### v244 migration events retain duplicate-label ordinal frames (2026-08-08)

UK mutation-event paths are intentionally label paths, but lineage still needs
to distinguish a second same-labelled provision from the first. A duplicate
section RENUMBER previously replayed the right node while projecting both
addresses as ordinal-free ``LegalAddress`` values, losing the identity witness
at the replay-to-lineage waist. The shared ``MutationEvent`` carrier now
transports the typed target and destination sparse ordinal frames; UK stamps
them at the same root/effective-date projection seam, and the migration
emitter filters coordinates against each physical path before constructing its
typed addresses. No raw tree scan or source reach-back is used, and legacy
events without the carrier remain valid. The production duplicate-section
RENUMBER regression, replay/migration/lineage set (428 tests),
replay/adjudication/apply set (409 tests), core mutation-event set (24 tests),
and targeted ruff/``ty`` pass. The remaining address-constructor inventory is
still tracked under UK-TOT-001.

### v245 standalone Pblock cross-heading inserts keep a typed anchor (2026-08-08)

Standalone UK ``Pblock`` cross-heading payloads previously lowered to the
empty ``crossheading:`` target. Replay correctly rejected that unlabelled
carrier, so the source heading disappeared; combined section lists could also
lose the heading while their ordinary section inserts survived. Lowering now
requires the effect feed's named section/article placement anchor, preserves
its body/supplements root, and carries the registered structural-insert rule,
placement mode, target kind/label, and stable identity in the payload wrapper.
When several section/article targets are named, the first numbered Pblock
child is used only as a source-owned witness when it matches exactly one target;
an absent or non-unique match remains a typed residual. Paragraph-only combined
targets are not widened into a heading insertion. Production body/schedule
duplicate-label replay, combined-list, and unmatched-witness negatives pass;
the heading-facet set is 19 tests, the focused schedule heading/cross-heading
set is 80 tests, the full schedule compiler is 1,438 tests, and targeted
ruff/``ty`` pass. The serial full UK shard reaches 5,458 passed and 16
skipped; the parallel xdist attempt had archive/SQLite setup failures, so the
serial result is the authoritative gate for this checkpoint.

### v246 direct UK whole-act no-ops conserve identity and side channels (2026-08-08)

The apply seam already normalized an equal whole-act repeal back to the exact
prior ``IRStatute`` and retracted its event/receipt/snapshot side channels, but
direct ``UKReplayExecutor.apply_op`` callers could still rebuild an already
empty forest and emit ``whole_act_repealed``. The executor now proves the
forest has at least one body child or supplement before entering the copy-on-
write repeal branch; an empty forest returns with exact identity and no
mutation event or receipt. The direct executor witness and existing conserved
whole-act/no-op tests pass (21 focused tests), with targeted ruff/``ty`` clean.

### v247 direct UK equal-diff transitions retract every side channel (2026-08-08)

The direct executor's whole-act guard exposed the same contract gap for
byte-identical section ``REPLACE`` and other copy-on-write helpers: a fresh
equal statute could carry ``replaced_node``/text events or stale indexes even
though the apply seam later derived ``applied=False``. Direct ``apply_op`` now
derives the full-statute diff itself and restores the prior identity plus all
per-op event, receipt, snapshot, recovery, invariant, serial, and lookup-cache
state on an empty diff. Landed transitions keep their existing side channels.
The direct no-op/root/receipt set is 38 tests, the replay/migration/lineage set
is 428 tests, and targeted ruff/``ty`` pass.

### v248 generic appropriate-place claims stay evidence-only without a replay carrier (2026-08-08)

The generic ``appropriate_place`` claim gate previously emitted a
``list/<eid>/entry/<label>`` address with an ``ITEM`` payload whenever a claim
was marked validated. The UK IR vocabulary has no ``list``/``entry`` node kinds
and the replay waist has no selector for that shape; a production compile →
replay probe therefore produced the blocking
``uk_replay_missing_root_parent_shape_gap`` residual instead of applying the
claim. The gate now admits only the typed ``table_row`` carrier, which is owned
by the production table-row insertion path. Generic list/entry claims remain
validated placement evidence but emit the named
``uk_appropriate_place_insert_withheld_unsupported_container`` residual and no
operation. This preserves the manual frontier until a local-list target and
payload selector are added together. The claim/realization/replay-gate set
passes 47 tests, including a compile → replay guard-liveness witness.

### v249 source-bound appropriate-place claims preserve multi-row table payloads (2026-08-10)

The UK ``appropriate_place`` claim carrier now accepts an explicitly authored
``table_rows`` tuple: each source row and cell survives strict JSON projection
and is emitted as one typed TABLE payload, while the legacy scalar fields remain
required as a bounded witness. The real ``ukpga/2020/17`` NI Troubles 2023
effect is the motivating source: its heading row and three-cell detail row are
inserted after the reviewed ``Public Order Act 2023`` predecessor, and the
dependent Employment Rights row can then resolve its source-named anchor.

The compile seam does not treat the persisted claim as a portable permit. After
the claim validator binds the exact effect and extracted affecting-source text,
it constructs the ordinary ``UKLoweredOperationWitness`` from that selection,
subject-checks operation/effect/target/action identity, and attaches the normal
payload sidecar. Source-first authority therefore admits the opt-in operation
without widening an untyped provenance lane; the conservative parser rejection
is retained as evidence and is downgraded only with the named claim witness.
With no authored claim, lowering and the manual frontier remain unchanged, and
the persisted row remains ``proposed``. The focused claim/archive/replay set is
100 passed; the full schedule compiler is 1,464 passed; and the source-first
canary is status OK (723 operations, zero blocking lowering/authority
rejections, effect-accounting and guard-liveness PASS).

### v250 direct target diagnostics retain the selected forest root (2026-08-10)

The direct UK target-resolution diagnostic helper can be called by legacy
adapters without an explicit ``root_selector``. Its recursive walk now carries
the forest root it is traversing, so a schedule candidate is rendered with the
typed ``supplements`` compartment instead of falling back to a rootless body
address. An explicit caller root still wins; ordinal coordinates continue to
come only from the typed source address. This is an evidence/projection repair,
not a target-expansion rule: replay authority remains the operation and the
root-scoped resolver. The direct metadata witness, rooted replay/write-receipt
set, full UK shard, and post-master source-first canary are green.

### v251 schedule/part physical target boundaries remain rooted (2026-08-10)

Exact UK schedule targets frequently resolve beneath a transparent
``schedule/part`` wrapper even though the source-named address begins at the
schedule leaf. The physical target resolver already proves the unique node or
insert parent, but the mutation-boundary allowance previously recognized only
body ``part`` wrappers. The same named
``uk_replay_target_physical_path_bound`` recovery rule now carries the rooted
``schedule/part`` prefix for replace and insert/recovery writes. This is a
boundary declaration, not a search broadening or cross-compartment permission;
unlabelled schedule ``p1group`` and other facet carriers remain on their
dedicated conservative observations. Rooted schedule replace/insert production
witnesses and the existing p1group negative contract pass; the full UK shard
is 5,537 passed, 16 skipped, and 4 expected xpasses. The source-first
``ukpga/2020/17`` canary remains 98.4% commenced replay EID with effect
accounting and guard-liveness PASS; per-op boundary observations fall 327 →
143 and replay-bug adjudications 560 → 376.

### v252 table-entry row writes carry their physical table boundary (2026-08-10)

Typed table-entry row inserts resolve a logical section/subsection target and
then copy-on-write the containing enacted ``table`` node. The helper now
captures that table's indexed physical path before the write and declares the
existing ``uk_effect_table_entry_row_insert`` recovery allowance only after the
ancestor-chain replacement succeeds. This is a narrow evidence declaration:
the source-owned row selector still owns target resolution, and an unindexed
table earns no recovery allowance. A wrapped body table-row production witness
and the focused boundary/replay/receipt set (430 passed) are green; the full UK
shard is 5,538 passed, 16 skipped, and 4 expected xpasses.

### v253 heading facets carry their exact physical carrier boundary (2026-08-10)

Explicit heading facets can name a logical section or schedule part while the
enacted heading text is stored on a transparent physical carrier. The replay
executor therefore does not declare the logical node's path as a heading
mutation boundary. After a successful text write, the text-action helper
captures the indexed carrier path and declares the existing
``uk_replay_target_physical_path_bound`` recovery rule only for the source-owned
body ``part``/``p1group`` shape or a rooted ``schedule/part`` wrapper. Body and
rooted schedule production witnesses prove the exact paths; other heading
carriers remain conservative and continue to emit their typed residuals. The
focused physical-boundary/replay/receipt set is 432 passed, the full UK shard is
5,540 passed, 16 skipped, and 4 expected xpasses, and the source-first canary is
status OK (723 operations, 2,718 effect rows, 131 boundary observations, 364
replay-bug adjudications, 98.4% score, effect-accounting PASS, and
guard-liveness PASS).

### v254 schedule-root child inserts carry their exact parent boundary (2026-08-10)

Schedule-root child INSERTs copy-on-write the physical schedule node even when
the typed target carries only the schedule segment and child label. The enacted
root may render as ``SCHEDULE 10`` while the target says ``10``; after the
root-scoped resolver selects the parent, the insert-boundary helper now uses the
existing UK kind/label matcher to prove that exact schedule parent and declares
its physical path with the registered physical-target rule. Nested wrappers,
other roots, and mismatched labels remain conservative. The direct production
witness and focused physical-boundary/replay/receipt set (433 passed) are green;
the full UK shard is 5,541 passed, 16 skipped, and 4 expected xpasses; and the
source-first canary is status OK (723 operations, 2,718 effect rows, 98 boundary
observations, 331 replay-bug adjudications, 98.4% score, effect-accounting PASS,
and guard-liveness PASS).

### v255 schedule-root heading facets carry their exact carrier boundary (2026-08-10)

An explicit schedule-root heading facet can name ``schedule:1/heading`` while
the enacted heading text is stored directly on the ``SCHEDULE 1`` node. The
heading text-action lane now captures that single-node physical path and
declares the registered physical-target rule only after the existing UK
kind/label matcher proves the target schedule in the supplements compartment.
Nested schedule wrappers and mismatched roots remain conservative. The direct
production witness and focused physical-boundary/replay/receipt set (434
passed) are green; the full UK shard is 5,542 passed, 16 skipped, and 4 expected
xpasses; and the source-first canary is status OK (723 operations, 2,718 effect
rows, 96 boundary observations, 329 replay-bug adjudications, 98.4% score,
effect-accounting PASS, and guard-liveness PASS).

### v256 direct schedule p1group targets carry their exact carrier boundary (2026-08-10)

Some enacted schedules place a source-named paragraph below one direct
unlabelled ``p1group`` wrapper (``schedule → p1group → paragraph``). The typed
target resolver already selects the exact paragraph or descendant; the replay
boundary lane now admits only the wrapper-stripped physical prefix that matches
the source target, for ordinary writes and insertion parents. It does not walk
or ordinal-select wrappers, and nested or ambiguous carriers remain on their
existing residual lanes. A text-target and an insert-parent production witness,
plus the ambiguous-wrapper negative, are covered by the focused replay/action
set (1,898 passed). The full UK shard is 5,615 passed, 3 skipped, and 4 expected
xpasses; the source-first canary is status OK (722 operations, 2,718 effect rows,
84 boundary observations, 317 replay-bug adjudications, 98.4% score,
effect-accounting and guard-liveness PASS). The explicit source-closure gate is
still correctly refusing this archive row because its stored oracle hash is
stale; the canary metrics above were run without that extra hash gate.

### v257 schedule/part p1group writes carry their storage-parent boundary (2026-08-10)

Some enacted schedules place source-named paragraphs below a transparent
``schedule → part →`` anonymous ``p1group`` carrier. The typed resolver already
selects the exact paragraph or the exact insertion parent, but copy-on-write can
report the enacted ``part`` node as the changed storage path. The replay boundary
lane now admits this shape only through the typed
``uk_schedule_part_p1group_wrapper_path_matches_target`` proof: the transparent
wrappers are stripped only after the source target/anchor suffix matches, and the
rooted schedule/part prefix is then declared as the named physical storage
parent. Named wrappers, mismatched suffixes, and other roots remain on the
conservative residual lanes. Repeal and anchored-insert production witnesses
plus wrong-wrapper/suffix negatives are covered by 1,901 focused tests; the full
UK shard is 5,618 passed, 3 skipped, and 4 expected xpasses. The single-statute
source-first ``ukpga/2020/17`` canary remains 98.4% replay (722 operations,
2,718 effect rows, 48 boundary observations, 281 replay-bug adjudications), with
effect-accounting and guard-liveness PASS; committed as ``b77e799fc``.

### v258 body pgroup carriers declare their proven storage owner (2026-08-10)

The enacted body has two closely related transparent-carrier shapes beneath a
``part/chapter/(crossheading)/p1group/section`` path. When an anonymous nested
``pgroup`` owns source-named descendants, copy-on-write reports the section
node; when descendants sit directly below the section, it reports the
transparent chapter. The replay boundary lane now uses separate typed proofs
(``uk_body_pgroup_wrapper_path_matches_target`` and
``uk_body_chapter_p1group_path_matches_target``) that validate the already
selected target or insert parent, strip only the witnessed anonymous wrappers,
and reject wrong roots, named carriers, and nested ``pgroup`` paths. It then
declares only the proven section or part/chapter prefix under the existing
physical-target recovery rule. Repeal and anchored-insert production witnesses
cover both shapes; the focused replay-adjudication module is 414 passed, the
full UK shard is 5,624 passed, 3 skipped, and 4 expected xpasses, and the
source-first ``ukpga/2020/17`` canary is 98.4% replay with 31 boundary
observations and 264 replay-bug adjudications. Effect-accounting,
guard-liveness, and targeted Ruff/Ty pass; committed as ``3d32e08f0``.

### v259 schedule p1group heading facets declare the part storage parent (2026-08-10)

Some schedule heading facets are carried by an anonymous
``schedule → part → p1group`` whose sole structural child is the source-named
paragraph. The typed resolver proves that unique paragraph/heading relation,
but copy-on-write reports the enclosing ``part`` when the p1group text is
rewritten. The heading text lane now uses
``uk_schedule_part_p1group_heading_path_matches_target`` to admit only this
rooted supplements shape, retains the full p1group path as physical evidence,
and declares the exact schedule/part prefix as the storage boundary. Named
p1groups, wrong roots, and non-heading targets remain conservative. The
production-shaped Schedule 6 witness and helper negatives pass; the focused
physical-boundary set is 16 passed, the full UK shard is 5,626 passed, 3
skipped, and 4 expected xpasses, and the source-first ``ukpga/2020/17`` canary
is 98.4% replay with 27 boundary observations and 260 replay-bug
adjudications. Effect-accounting, guard-liveness, and targeted Ruff/Ty pass;
committed as ``5e8a531d1``.

### v260 Schedule/Part structured-tail recoveries declare their storage parent (2026-08-10)

Source-carried structured-tail substitutions and empty-descendant text patches
can name a logical child that is absent from the enacted shape while the
selected paragraph or subparagraph is physically below one transparent
``schedule → part`` wrapper. The typed recovery resolver already binds the
exact parent; the new
``uk_schedule_part_structured_tail_parent_path_matches_target`` proof admits
only the rooted ``schedule/part/<logical-parent>`` suffix and declares that
physical parent for both copy-on-write child insertion and parent-text
replacement. It never searches for a part or broadens a target. The synthetic
replacement and empty-descendant production witnesses, helper negatives, and
the real Sentencing Act 2020 Schedule 20 replay witness pass; the focused
physical-boundary set is 18 passed, and source-first ``ukpga/2020/17`` canary
boundary observations fall from 27 to 19 with replay-bug adjudications from
260 to 252 at unchanged 98.4% replay. Effect-accounting, guard-liveness, and
targeted Ruff/Ty pass; committed as ``2b723c69b``.

### v261 direct schedule paths normalize only presentation labels (2026-08-10)

Some enacted schedules carry a rendered root such as ``SCHEDULE 26`` while
the lowered legal address carries ``schedule:26``. The new
``uk_schedule_direct_path_matches_target`` proof compares only the already
selected direct schedule path (or selected insert parent), normalizes the
labels with the existing UK cleaner, and requires the supplements root and
exact non-root suffix. It does not search for a schedule or admit a different
descendant. Insert-parent bindings cover direct paragraph/subparagraph/item
writes; target-side bindings are deliberately limited to renumber operations,
so existing repeal receipt/adjudication cardinality remains stable. Synthetic
direct-child and wrong-shape witnesses, the schedule-list repeal regression,
and the full UK shard (5,631 passed, 3 skipped, 4 expected xpasses) pass; the
source-first ``ukpga/2020/17`` canary has 11 boundary observations and 244
replay-bug adjudications at unchanged 98.4% replay. Effect-accounting,
guard-liveness, and targeted Ruff/Ty pass; committed as ``01b4d6113``.

### v262 body pgroup heading facets declare the section storage parent (2026-08-10)

Some body subsection-heading facets are carried by an anonymous
``part/chapter/(crossheading)/p1group/section/pgroup``. The typed heading
resolver already selects that exact source-owned ``pgroup``; copy-on-write,
however, reports the enclosing section as the changed path. The new
``uk_body_pgroup_heading_path_matches_target`` proof admits only the body
wrapper shape and matching selected section label, keeps the full pgroup path
as physical evidence, and declares the exact section prefix as the storage
boundary. Named carriers, wrong roots/labels, and unrelated target shapes
remain conservative. The production-shaped subsection-heading witness and
helper negatives pass; the focused physical-boundary set is 21 passed, the
full UK shard is 5,633 passed, 3 skipped, and 4 expected xpasses, and the
source-first ``ukpga/2020/17`` canary has 10 boundary observations and 243
replay-bug adjudications at unchanged 98.4% replay. Effect-accounting,
guard-liveness, and targeted Ruff/Ty pass; committed as ``0745b8e56``.

### v263 schedule partition carriers declare their proven storage owners (2026-08-10)

Schedule partitions can carry a logical paragraph heading on an anonymous
``schedule/[part|crossheading]`` node, while an implicit first-subparagraph
parent-text recovery writes the selected paragraph below that same wrapper.
The typed ``uk_schedule_partition_heading_path_matches_target`` and
``uk_schedule_partition_paragraph_path_matches_target`` proofs validate only
the already-selected supplements-root carrier, matching schedule/paragraph
labels, and the permitted partition-wrapper kinds. The heading lane declares
the schedule prefix; the recovery lane declares the exact paragraph path;
both retain the full physical path as evidence and never search or widen a
sibling. Duplicate body/schedule EID replay is covered to keep explicit roots
authoritative. Production-shaped witnesses, helper negatives, the focused
27-test set, and the full UK shard (5,637 passed, 3 skipped, 4 expected
xpasses) pass; the source-first ``ukpga/2020/17`` canary has 8 boundary
observations and 241 replay-bug adjudications at unchanged 98.4% replay.
Effect-accounting, guard-liveness, and targeted Ruff/Ty pass; committed as
``670e704e1``.

### v264 body structured-tail carriers declare the chapter storage owner (2026-08-10)

Source-carried structured-tail substitutions can materialize a missing
paragraph/item below an enacted body
``part/chapter/(crossheading)/p1group/section/subsection`` carrier. The typed
recovery resolver already selects the exact subsection parent; the new
``uk_body_chapter_p1group_path_matches_target`` proof admits only an anonymous
``p1group``, an exact section/subsection suffix, and the body root. Because the
copy-on-write write is owned by the transparent chapter, replay declares only
the proven ``part/chapter`` prefix while retaining the full physical path as
evidence. Named carriers, wrong labels, nested ``pgroup`` shapes, and other
roots remain conservative. The production-shaped body witness and helper
negatives pass (31 focused physical-boundary tests); the source-first
``ukpga/2020/17`` canary remains 98.4% replay (722 operations, 2,718 effect
rows, 701 typed physical bindings) with one known body-wrapper boundary
residual and effect-accounting plus guard-liveness PASS. The strict-fold and
materialization-probe set passes (15), replay/adjudication/schedule/write-
receipt coverage passes (1,897), and the conflict-free ``master`` snapshot
passes the full UK shard (5,646 passed, 3 skipped, 21 deselected, 4 xpasses),
Ruff, and full ``ty`` with PDF extras; the FI multiplicity integration witness
also passes. A cohesive body commit and two-parent merge object are prepared
against the frozen integration tip; their hashes are recorded in the session
handoff. The branch-ref update remains pending the recovered worktree's
read-only Git administrative mount.

### v265 duplicate body pgroup insert carriers declare the chapter owner only with duplicate-carrier proof (2026-08-10)

An enacted body section can contain several anonymous ``pgroup`` carriers
under the same ``part/chapter/(crossheading)/p1group/section``. A typed
subsection INSERT still resolves to the exact selected pgroup by its existing
anchor, but identity-pruned copy-on-write can report only the enclosing
``part/chapter`` path when those anonymous siblings collide. The new
``uk_body_chapter_p1group_pgroup_path_matches_target`` proof admits only that
already-selected body path and exact section/subsection suffix; a second typed
check resolves the selected physical section, verifies that the selected
parent is one of its children, and requires more than one anonymous pgroup
carrier before declaring the chapter prefix. A unique anonymous pgroup keeps
the narrower section boundary, and named carriers, wrong roots/labels, or
unselected siblings remain conservative. The full physical path is retained
as evidence in every case.

The production-shaped duplicate-carrier witness and helper negatives pass in
the 1,937-test physical/replay/materialization/schedule/write-receipt set;
the complete 210-file UK shard passes in 258.2 seconds. The source-first
``ukpga/2020/17`` canary remains 98.4% replay (722 operations, 2,718 effect
rows, 701 typed physical bindings) with zero
``uk_replay_mutation_boundary_per_op_violation_observed`` rows; its typed
placement-lineage observations remain visible. Effect-accounting,
guard-liveness, targeted Ruff, and targeted Ty all pass. The rule closes
UK-TOT-090; a temporary cohesive commit and merge object are recorded in the
session handoff because the recovered Git administrative mount remains
read-only.

### v266 timeline projections compose same-effect snapshots and retain duplicate payload identity (2026-08-10)

The replay executor can emit more than one physical snapshot for one source
effect when a typed lowering deliberately splits a mutation into sequential
fragments. The timeline-invariants probe now admits those snapshots only after
matching the source statute, group, effective date, operation sequence, and
exact physical target. It retains the final replay-owned snapshot at the
effect's stable timeline position and emits the typed, non-blocking
``UKTimelineSnapshotComposition`` observation
(``uk_replay_timeline_same_effect_snapshot_composed``); no source operation or
replay authority is changed, and unresolved bindings remain visible.

Core timeline traversal and complete-parent payload seeding now flatten only
anonymous carriers while assigning sparse ``LegalAddress.ordinals`` to every
duplicate at that logical level. Ordinal frames compose across nested duplicate
parents and children, so a repeated label cannot overwrite an unqualified
timeline row or disappear from consistency accounting. Unique labels retain
the byte-compatible ordinal-free address. Synthetic same-effect, distinct-group,
parent/child ordinal, timeline-property, and UK production witnesses pass; the
full UK shard is 5,578 passed, 16 skipped, and 4 expected xpasses. The
``ukpga/2020/17`` source-first canary projects 721 rows with one composition
observation and one genuine same-effective cross-source overlap; newly visible
``ir_without_timeline`` rows remain typed residuals rather than being hidden.
The source/test checkpoint is object ``a167b1e6c`` with the shard-ownership
follow-up ``1f89dd3a8`` and compatibility refinement ``d7351cb36``; branch-ref
update remains blocked by the read-only Git administrative mount.

### v267 cross-source text patches compose only with a typed preimage witness (2026-08-10)

The UK timeline projection now recognizes one narrow same-effective succession
that is common when a commencement instrument edits text inserted by an earlier
Act. A later source operation is eligible only when it is a typed
``TEXT_PATCH``/``REPLACE``, its exact selector text is present in the immediately
preceding replay-owned physical snapshot payload, its sequence is later, and
the logical and physical targets/effective date are identical. The projection
retains the later snapshot at the earlier row's position and emits
``UKTimelineCrossSourceTextPatchComposition``
(``uk_replay_timeline_cross_source_text_patch_snapshot_composed``). Full
cross-source replacements, missing preimages, out-of-order rows, unresolved
physical bindings, and unrelated roots remain competing or unresolved rows;
the source operation stream and replay authority are untouched. The
``ukpga/2020/17`` source-first canary's concrete
``ukpga/2020/17`` → ``uksi/2022/415`` section 315(1A) overlap is now composed
with its exact quoted preimage, leaving zero overlapping-permanent findings.

### v268 rooted schedule resolution and parent-snapshot leaf projection (2026-08-10)

Two timeline-accounting seams were closed without granting a broader replay
target. A copy-on-write parent snapshot may now project one source INSERT or
REPLACE leaf only when the source payload has exactly one target leaf and the
replay-owned parent payload has exactly one matching leaf by stable ``eId`` or
structural IR equality. The projection retains the physical leaf address and
emits ``uk_replay_timeline_parent_snapshot_leaf_bound``; ambiguous payloads,
wrapper roots, and missing identity witnesses remain unresolved.

The core invariant collector now carries the ``supplements`` forest root,
consumes a top-level schedule before walking its children, traverses only
anonymous carriers, and accepts the typed legacy ``22``/``SCHEDULE 22`` label
alias while preserving duplicate/ambiguous matches. This makes rooted replay
IR and legacy rootless timeline seeds comparable without mutating either
plane. A production-shaped rooted-schedule regression and UK parent-binding
probe guard the seam.

The source-first ``ukpga/2020/17`` canary projects 720 snapshots, records one
same-effect composition and zero overlapping-permanent findings, and retains
195 typed invariant rows (49 ``timeline_without_ir``, 69 active-descendant,
40 same-source-shadow, 18 content-mismatch, 17 ``ir_without_timeline``, and
2 ancestor-owned residuals). The focused UK projection/root/timeline set is
35 passed; targeted Ruff/Ty and ``git diff --check`` pass. Remaining rows stay
visible as typed residuals rather than being hidden by a root alias.

### v269 typed schedule-root label alias in timeline projection (2026-08-10)

The UK source lane can retain a numeric schedule root (``schedule:22``) while
the replay-owned enacted snapshot exposes the same selected supplements root as
``schedule:SCHEDULE 22``.  Timeline projection now admits that presentation
alias only when the address root is explicitly ``supplements``, the schedule is
the first path component, and every remaining component is an exact
case-folded match.  The typed ``uk_replay_timeline_schedule_root_label_alias``
observation records the logical and physical addresses, source/snapshot ids,
and both labels.  A different schedule, body/annex root, or any non-root label
mismatch remains unresolved; replay operations, target lookup, and authority
are unchanged.

The source-first ``ukpga/2020/17`` canary then projects 719 snapshots, records
one same-effect composition and 21 schedule-root alias observations, and
retains 183 typed invariant rows (42 ``timeline_without_ir``, 69
active-descendant, 40 same-source-shadow, 18 content-mismatch, and 14
``ir_without_timeline``) with zero overlapping-permanent findings.

### v270 top-level INSERT snapshots retain their action family (2026-08-10)

The replay-owned physical snapshot fallback now preserves ``INSERT`` for a
new top-level body or supplements node.  Previously, only the narrow leaf
binding path retained the action; the top-level fallback relabelled a landed
insert as ``REPLACE``.  Core timeline compilation correctly rejected that
projection because the exact new physical root was absent from the base
timeline, leaving real ``SCHEDULE A1`` and ``SCHEDULE 17A`` roots without
timeline rows.  The fix carries the already-proven replay action family
through the projection waist; it does not broaden target resolution or replay
authority.

The synthetic top-level schedule INSERT now compiles and materializes through
the supplements-root timeline.  The archive-backed ``ukpga/2020/17`` witness
proves both 2021 schedule inserts retain their physical root timeline rows.
The source-first canary remains at 719 projected snapshots with zero overlap
findings; typed residuals fall from 183 to 181 (``ir_without_timeline`` from
14 to 10), while the two remaining Schedule 17A part descendants are
explicitly ``ancestor_owned_insert_descendant`` residuals rather than hidden
state.  The focused UK/core timeline set and targeted Ruff/Ty pass.  The full
UK xdist/serial reruns were terminated by the environment's memory pressure
before a shard result was emitted; the prior v269 full shard remains the last
complete broad gate.

### v271 transparent-carrier ancestor ownership remains typed (2026-08-10)

The timeline invariant's existing ``ancestor_owned_insert_descendant`` witness
now resolves labelled descendants through anonymous presentation carriers using
the same traversal as the addressed-node collector and payload seeder. This is
an evidence-plane alignment only: an inserted parent still owns its child
surface until a separately scoped child operation lands, and no child timeline
row or replay authority is minted. The resolver remains conservative—duplicate
label matches through multiple carriers stay unresolved rather than selecting a
first match, and structural equality is still required.

The synthetic production-path regression covers a paragraph below an anonymous
``p1group``, with a duplicate-carrier negative and the existing stale-content
negative. The source-first ``ukpga/2020/17`` canary remains at 719 projected
snapshots, one same-effect composition, and zero overlapping-permanent
findings; its 181 typed rows now classify six Schedule A1 paragraphs as
``ancestor_owned_insert_descendant``, leaving only paragraph 4 in that family as
an explicit ``ir_without_timeline`` residual. The focused timeline invariant set
(44), duplicate-payload set, UK physical/probe sets, shared 24-file
``core_replay_timeline`` shard, Ruff, Ty, and ``git diff --check`` pass. The full
UK shard was not rerun after v270's environment-terminated attempts; v269
remains the last complete broad UK gate.

### v272 cross-source INSERT composition keeps a new target insert (2026-08-10)

Cross-source timeline composition already proves an exact same-effective
preimage/replacement succession. When its prior replay-owned snapshot is an
`INSERT` and the later patch snapshot is a `REPLACE`, the composed projection
now retains the prior `INSERT` action family while carrying the later payload.
Without that conservation, a real newly inserted Schedule 20 paragraph 1A was
collapsed to a missing-target `REPLACE` and lost its timeline row. The typed
composition carrier records the retained action and the named
``uk_replay_timeline_cross_source_insert_action_family_preserved`` rule; no
source operation or replay authority changes.

The synthetic cross-source composition regression asserts the final payload,
physical target, retained INSERT action, and rule witness. The archive-backed
``ukpga/2020/17`` witness now has a 2022-04-06 timeline row for supplements
Schedule 20 paragraph 1A. The source-first canary projects 719 snapshots,
records one composition and zero overlapping-permanent findings, and falls to
180 typed rows (`ir_without_timeline` 3; Schedule 13 Parts 1/2 and A1
paragraph 4 remain explicit residuals). The focused physical/probe sets,
targeted Ruff/Ty, and `git diff --check` pass; v269 remains the last complete
broad UK shard.

### v273 rooted Schedule 13 targets bind the unique legacy timeline seed (2026-08-10)

Enacted supplement nodes still enter the shared timeline waist through the
legacy rootless address shape, while UK replay-owned snapshots carry the
explicit ``supplements`` compartment. Timeline compilation now builds a
base-owned alias index from the actual supplement forest and admits an
explicit supplements-root schedule target only when its full suffix, ordinals,
and numeric/``SCHEDULE N`` root presentation alias identify one candidate. The
binding emits ``uk_replay_timeline_schedule_root_legacy_target_bound``. It is
not a search fallback: a different schedule, body root, duplicate enacted
schedule, or non-schedule path remains a typed missing-target residual.

The synthetic production-path tests cover the exact binding and the negative
different-schedule, body-root, and duplicate-schedule shapes. The archive-backed
``ukpga/2020/17`` fold now retains typed timeline rows for Schedule 13 Parts 1
and 2 and emits the binding issue rather than dropping the rooted replacement;
the source-first Schedule 13 ``ir_without_timeline`` residuals disappear while
the A1 paragraph 4 frontier remains explicit. The focused schedule-alias,
physical-snapshot, timeline-probe, invariant, Ruff, and Ty gates pass. No replay
target lookup or mutation authority is widened; the core alias only reconciles
the existing legacy timeline representation with a source-proven
supplements-root target.

### v274 active ancestor snapshots bind unique children through transparent carriers (2026-08-10)

An inserted parent snapshot is intentionally ancestor-owned: its descendants
are not seeded as independent timeline rows until a separately typed child
operation lands. The active-ancestor resolver now follows anonymous
presentation carriers (for example ``crossheading`` and ``p1group``) while
matching each labelled path component exactly. It carries a typed
``traversed_transparent_carrier`` witness, preserves sparse-ordinal ambiguity,
and emits the non-blocking ``timeline.target_bound_from_active_ancestor``
observation when that proof is what makes a child target resolvable. Named
wrong-kind children and duplicate carrier matches remain unresolved.

The synthetic UK production-path tests cover a unique Schedule A1 paragraph
below crossheadings and a duplicate-carrier negative; the finding registry
projects the observation as ``TIME.TARGET_BOUND_FROM_ACTIVE_ANCESTOR``. The
archive-backed ``ukpga/2020/17`` fold now has a source-owned timeline row for
Schedule A1 paragraph 4 with no missing-target residual. The source-first
canary projects 719 snapshots, zero overlap findings, 259 adjudications, and
194 typed invariant rows (69 ``active_descendant_not_materialized``, 54
``same_source_descendant_shadow``, 42 ``timeline_without_ir``, 18
``content_mismatch``, and 11 ``ancestor_owned_insert_descendant``); the A1
paragraph residual is removed without widening INSERT descendant seeding.
The core replay/timeline shard (25 files), UK physical set (23), registry
checks (84), targeted Ruff/Ty, and diff checks pass. A stale pre-v270 test
expectation for a new top-level INSERT was updated to assert the conserved
INSERT action family.

### v275 physical leaf snapshots bind through named carriers (2026-08-10)

The UK timeline projection now admits the existing typed leaf-binding witness
for both replay-owned parent snapshots and exact leaf snapshots below a named
carrier. A source-flattened target such as ``@supplements
schedule:22/paragraph:24a`` can therefore bind to the replay physical leaf
``@supplements schedule:SCHEDULE 22/part:PART 5/paragraph:24A`` only when the
payload/eId identifies one exact leaf and the source path remains an anchored
typed subsequence. Body paths may cross one or more named Part/Chapter
carriers, while supplements paths remain anchored to the selected schedule
root; a different schedule, sibling leaf, or ambiguous interior carrier stays
unresolved. The witness remains observation-only and does not change replay
authority.

The shared timeline alias resolver also accepts a numeric ``part:1`` source
label as ``PART 1`` only after the supplements-root schedule has been proved
unique. The existing ``schedule_root_presentation_alias_bound`` issue records
that binding; absent numeric siblings and duplicate schedules remain negative
cases.

Synthetic positive/negative production-path tests cover named-carrier leaf
binding, wrong-sibling rejection, numeric schedule-part aliasing, and absent
numeric siblings. On archive ``ukpga/2020/17`` the source-first canary remains
at 720 replay snapshots and 719 projected timeline operations with zero
overlap findings; typed invariant rows fall to 153 (58
``active_descendant_not_materialized``, 56 ``same_source_descendant_shadow``,
18 ``timeline_without_ir``, 11 ``ancestor_owned_insert_descendant``, and 10
``content_mismatch``). The remaining Schedule 13 rootless child rows and body
materialization variants remain explicit residuals because no complete-parent
scope witness has been admitted. Focused physical/schedule/probe tests (86),
timeline/ordinal/property tests (329 passed, 1 skipped), the 25-file
``core_replay_timeline`` shard (290 passed), targeted Ruff/Ty, and diff checks
pass.

### v276 complete Schedule 13 parent snapshots own omitted direct children (2026-08-10)

The timeline projection now has one narrower parent-snapshot rule for a typed
UK ``REPLACE`` of an explicitly supplements-rooted top-level schedule. It is
admitted only when the replay snapshot is the physical schedule root, the
source and replay payloads are exactly equal, source/group/effective identity
matches, and the only label difference is the existing numeric/
``SCHEDULE N`` presentation alias. The projection copy receives the existing
core completeness markers and emits the observation-only
``uk_replay_timeline_complete_parent_snapshot_bound`` carrier; replay state and
the source operation remain unchanged. Core's complete-parent invariant now
accepts ``schedule`` parents, so older direct schedule descendants omitted by
that proven subtree snapshot are recognized as intentional negative space,
matching PIT materialization. Body replacements, rootless schedule targets,
child operations, and payload mismatches remain unmarked and retain their
existing projection behavior.

Synthetic positive/negative production-path tests cover the exact payload and
root proof, marker placement, alias binding, and rejection of a mismatched
replay payload. The archive-backed ``ukpga/2020/17`` assertion binds the real
Schedule 13 replacement and verifies its complete marker. The source-first
canary now reports 143 typed invariant rows (58
``active_descendant_not_materialized``, 56 ``same_source_descendant_shadow``,
8 ``timeline_without_ir``, 11 ``ancestor_owned_insert_descendant``, and 10
``content_mismatch``): the ten legacy direct Schedule 13 child rows are gone,
while the remaining body and other structural frontiers stay explicit.

### v278 anonymous payloads bind to exact named containers (2026-08-10)

UK timeline projection now records an observation-only
``uk_replay_timeline_anonymous_container_snapshot_bound`` witness when a
replay-owned parent snapshot carries an anonymous source payload such as a
table row, a rebuilt table's exact rows, or a crossheading. The admission
proof is structural: the anonymous payload (or every direct table row) must
occur uniquely by IR equality in the snapshot, the source target must resolve
to one physical labelled node on the same container chain, and source/statute,
effective date, group, root, and replay-snapshot identity must agree. The
projected timeline operation refreshes only the nearest named physical
container; replay state, source operations, and action-family intent are
unchanged. Text containment, duplicate payloads, changed table columns, absent
snapshots, and unrelated containers remain unresolved.

Synthetic production-path tests cover unique row binding, duplicate/wrong
target rejection, and the exact-row table composite. Archive-backed
``ukpga/2020/17`` records twelve bindings (including the crossheading before
section 253, table rows under sections 166/174/201/287/379, and later section
166 table refreshes). The source-first canary remains at 722 source
operations, 720 replay snapshots, and 719 projected timeline operations;
typed invariant rows fall to 136 (58 ``same_source_descendant_shadow``, 57
``active_descendant_not_materialized``, 11 ``ancestor_owned_insert_descendant``,
7 ``content_mismatch``, and 3 ``timeline_without_ir``). The three remaining
missing-timeline rows are retained as residuals: a duplicated table row has
no unique witness, a column-insert table has no exact row witness, and a later
section-379 source operation has no replay snapshot. Focused physical/probe
tests pass; the bounded UK shard is green at 5,682 passed, 3 skipped, and 4
expected passes. Targeted Ruff/Ty, release hygiene, and diff checks are green.

### v279 exact table-row sequence ownership (2026-08-10)

The anonymous-table fallback is now structural rather than row-global. When a
source payload is an anonymous table whose direct children are rows, the
timeline projection admits the rebuilt wrapper only when the complete ordered
row sequence occurs exactly once as a contiguous slice of one replay table
node. Repeated row text, non-contiguous rows, and multiple candidate slices stay
unresolved. This keeps predecessor/successor geometry as the witness and never
turns a text match into a timeline target.

The archive-backed ``ukpga/2020/17`` witness now binds the section 190(3)
two-row table insert while retaining the changed-column and absent-snapshot
frontiers as typed residuals. The source-first canary remains at 722 source
operations, 720 replay snapshots, and 719 projected operations; typed rows fall
to 133 (58 ``same_source_descendant_shadow``, 56
``active_descendant_not_materialized``, 11 ``ancestor_owned_insert_descendant``,
6 ``content_mismatch``, and 2 ``timeline_without_ir``). The two remaining
missing-timeline rows are section 122's typed column insertion and the
unresolved section 379 operation. Synthetic contiguous-sequence and duplicate
guards plus the focused physical/timeline/probe/property tests pass.

### v280 typed table-column snapshot ownership (2026-08-10)

UK ``between columns, insert`` lowering carries a typed table-column selector,
but its anonymous one-column payload is consumed by replay's row-span geometry
and therefore cannot be recovered by whole-row IR equality. Timeline projection
now has a separate observation-only
``uk_replay_timeline_table_column_snapshot_bound`` witness. It admits only a
unique named physical target/table, the source-owned single-column payload
shape, valid adjacent column indices, and exact post-replay inserted-cell
alignment in planner order; rows consumed by a spanning cell are counted and
must account for the geometry separately. A cell mismatch, malformed selector,
ambiguous target/table, or incomplete payload leaves the source operation and
the residual untouched. The rule never grants replay authority or searches raw
text.

Synthetic geometry positive/mismatch tests and the archive-backed
``ukpga/2020/17`` section 122 witness assert both the typed binding and its
non-blocking probe adjudication. The final canary reports 132 typed rows (58
``same_source_descendant_shadow``, 56 ``active_descendant_not_materialized``,
11 ``ancestor_owned_insert_descendant``, 6 ``content_mismatch``, and 1
``timeline_without_ir``): section 122 is removed from the missing-timeline
frontier. Section 379 remains conservative because its named Northern Ireland
Troubles predecessor is absent from the enacted table and replay emits the
blocking ``uk_replay_table_entry_row_insert_unresolved`` adjudication; no
invented row or fallback anchor is admitted. The bounded UK shard is green at
5,684 passed, 3 skipped, and 4 expected passes; focused physical/probe,
timeline/property, Ruff, Ty, release-hygiene, and diff checks pass.

### v281 ancestor-repeal negative-space accounting (2026-08-10)

The PIT materializer already masks every selected descendant whose
effective/enacted rank is at or before a selected ancestor repeal tombstone.
The core timeline-invariant checker now carries that same proof: historical
child rows remain in the timeline ledger for auditability but are not reported
as ``active_descendant_not_materialized`` when the selected parent repeal owns
their disappearance. A child effective after the repeal is not masked and
continues to produce the residual. The checker uses only typed address/timeline
versions, preserves rooted schedule aliases, and does not change replay,
projection, or mutation authority.

Synthetic historical/post-repeal witnesses and the archive-backed
``ukpga/2020/17`` canary confirm 46 repeal-owned rows disappear from the
invariant residual set (132 → 86 typed rows); the remaining same-source,
content, ancestor-owned, and section-379 frontiers remain explicit.

### v282 anonymous ``pgroup`` snapshot canonicalization (2026-08-10)

Core address traversal flattens an unlabeled ``pgroup`` carrier, but UK replay
snapshot binding previously retained that physical segment. The mismatch
created a second rootless timeline key instead of attaching the source effect
to its canonical ``part/chapter/section/subsection`` row. The UK snapshot
canonicalizer now shares one explicit anonymous-carrier predicate for both
physical ordinal projection and replay-state snapshots; labeled ``pgroup``
carriers remain address-bearing and are covered by a negative witness. This is
observation/path normalization only: source operations, replay authority, and
legal-state mutation are unchanged.

The archive-backed ``ukpga/2020/17`` sequence 2129 repeal of section 61(7)
now projects to the canonical row. The source-first canary falls from 86 to 75
typed invariant rows (active-descendant 10 → 4; same-source shadow 58 → 57;
content mismatch 6 → 2), with the remaining rows retained as explicit
structural frontiers. Focused physical-snapshot and timeline-invariant tests
pass; the bounded UK shard is the remaining gate for this checkpoint.

### v283 lower-parent timeline masking (2026-08-10)

The timeline checker now shares the PIT materializer's lower-parent negative-
space rule. A selected subsection/paragraph parent snapshot can own older
descendant rows when its typed date rank is strictly newer; structural-renumber
snapshots remain excluded, and equal-date cases are not widened by this rule.
The checker therefore no longer calls a materializer-owned historical child an
active replay defect. The rule is evidence-only: it emits no operation and
does not grant source or replay authority.

Synthetic production-path tests cover both masked historical children and
post-parent children that must remain visible. The source-first
``ukpga/2020/17`` canary drops from 75 to 69 typed rows; the equal-date
definition-child residual is kept for a later typed completeness seam.

### v284 definition-parent snapshot completeness (2026-08-10)

The equal-effective definition-child repeal lane now has a typed projection
owner. A subsection snapshot is marked complete only when its source operation
has the canonical ``TEXT_DEFINITION_CHILD_PARAGRAPH`` delete selector and the
existing ``uk_effect_definition_child_repeal_text_patch`` provenance, the
physical path is an exact wrapper extension, the replay payload carries the
existing Definition-list marker, and the named term/child label is absent.
The new ``uk_replay_timeline_definition_parent_snapshot_bound`` adjudication is
nonblocking observation evidence; it does not alter source operations or replay
authority. Core PIT materialization and timeline invariants share the same-source
equal-date/operation-order proof, while cross-source and still-present-child
negatives remain visible.

The archive-backed ``ukpga/2020/17`` sequence 2302 definition-child repeal now
projects with the marker, removing its active and same-source shadow residuals;
the canary falls from 69 to 67 typed rows. Synthetic production-path,
projection, PIT, and checker witnesses cover both sides of the proof.

### v285 Definition-list tail and anchor parent completeness (2026-08-10)

The v284 projection witness now covers the two other typed Definition-list
rewrite families already emitted by UK lowering: a child-tail replacement after
an exact anchor and insertion after a named Definition. Each family is
admitted only from its canonical selector and exact rewrite provenance, a
subsection target/snapshot suffix, the existing Definition-list payload marker,
and typed metadata on every carried child. The child-delete family retains its
additional absence proof; tail/anchor rewrites do not invent one. The projection
stamps only the timeline payload's completeness metadata and emits a
nonblocking ``selector_family`` witness; source operations and replay authority
remain unchanged.

The archive canary remains at 67 typed rows: the surviving Definition-related
``same_source_descendant_shadow`` rows are duplicate flattened child
occurrences whose payload is carried by the complete parent, not omitted
negative space. A separate ordinal-aware materialization/invariant seam is
required before those rows can be classified; this wave therefore makes no
corpus-count claim. Synthetic tail/anchor positives and the delete negative
remain green.

### v286 ordinal-aware materialization invariant index (2026-08-10)

The timeline compiler and PIT materializer already preserve sparse occurrence
selectors for duplicate labels below transparent carriers. The invariant
checker had a path-only collector, so its dictionary collapsed duplicate
paragraphs and compared the surviving sibling against the wrong active timeline
row. The collector now delegates root traversal to the shared ordinal-aware
address iterator (retaining explicit supplements roots), making each duplicate
child an exact identity-bearing lookup. This is checker evidence accounting
only: replay operations, timeline projection, and legal-state authority are
unchanged.

The archive canary drops from 67 to 32 typed rows. The 35 removed rows were
false duplicate-child shadows; the remaining 18 same-source shadows are
schedule/parent cases that require their own typed ownership proofs, while 11
ancestor-owned INSERT descendants, two content mismatches, and section 379's
timeline-without-IR residual remain explicit. Synthetic duplicate parent/child
checker and existing ordinal/root regressions are green.

### v287 rooted schedule child-overlay accounting (2026-08-10)

The same-source shadow checker now reuses its typed newer-descendant overlay
proof across the UK schedule's legacy rootless and explicit ``supplements``
address aliases. A parent snapshot may therefore differ from the materialized
parent when a later active child operation owns that overlay, even if the
parent and child timeline rows use different documented root spellings. The
check remains address/date/operation based; no raw text predicate or target
fallback is introduced, and missing newer children still produce their own
active-descendant residual.

The archive canary falls from 32 to 29 typed rows: three same-source shadows
were rooted schedule overlay false positives. Fifteen same-source shadows
remain, concentrated in schedule parent snapshots and partial table/paragraph
rewrites that lack a complete typed child carrier. The synthetic rooted
schedule witness and the existing negative shadow tests remain green.

### v288 schedule-partition text-patch timeline binding (2026-08-10)

The UK timeline projection now admits a typed ``TEXT_PATCH`` through exactly
one named ``schedule/part`` carrier when the supplements root, schedule label,
and every remaining path component match. The projection carries the
replay-owned post-patch payload so core can materialize the version without
rescanning source text, while preserving the source action and selector. It
emits ``uk_replay_timeline_schedule_partition_text_patch_bound`` as a
nonblocking observation; malformed carriers, wrong descendants, and other
wrapper shapes remain unresolved.

Core timeline resolution now also binds an explicit supplements-root target to
an exact rootless timeline key seeded by an earlier replacement. This closes
the dynamic-descendant compatibility gap without searching the live tree or
crossing compartments; the existing schedule alias issue records the binding.

The archive-backed ``ukpga/2020/17`` canary falls from 29 to 25 typed rows:
same-source shadows fall from 15 to 11, while 11 ancestor-owned inserts, two
content mismatches, and section 379's timeline-without-IR remain explicit.
The full physical-snapshot file is 40 passed, and synthetic positive/negative
plus probe-adjudication witnesses are green. Source and replay authority
remain unchanged; this is a projection/accounting seam.

### v289 descendant structural effects before ancestor heading snapshots (2026-08-10)

Schedule operation ordering now models one explicit dependency: a same-source,
root-compatible destructive descendant operation (repeal, replace, renumber,
or move) with an earlier operation sequence precedes an ancestor heading-facet
patch. The scheduler still keeps a heading ahead of an unrelated or later
descendant operation and retains the existing exact shape-creation
dependencies. This prevents a physical parent snapshot from
carrying a removed descendant while leaving the canonical source operation and
its action family intact.

The synthetic positive/negative ordering witnesses and the real
``ukpga/2020/17`` Schedule 10 replay witness pass. The change is confined to
replay ordering; it grants no new parser or source authority and introduces no
raw-text target inference.

### v290 recovery allowance proof seam (2026-08-10)

UK recovery paths are now admitted at the apply seam only when the typed
allowance is paired with an exact same-operation replay adjudication carrying
the named rule id. A valid path/root and changed diff remain necessary, but
they are not sufficient evidence: a path-only declaration records
``uk_replay_recovery_allowance_witness_missing`` and leaves the mutation-boundary
observation visible. The schedule-list entry repeal selector owns a deliberately
narrow alias from its generic physical-path allowance to
``uk_replay_schedule_list_entry_repeal_resolved``; the alias is still matched
by operation id and does not accept a neighboring finding.

The production seam regression uses a forged materializer to exercise the
guard, and the missing-leaf recovery plus schedule-list repeal tests cover the
two admitted witness lanes. This is an evidence-to-authority seam only: source
operations, target resolution, replay payloads, and legal-state semantics are
unchanged.

### v291 evidence-vocabulary and frontier-ratchet closure (2026-08-10)

The UK recovery-allowance seam's missing-proof finding is now explicitly owned
by source adjudication and the UK believed-spec catalog. A structurally valid
allowance without its exact same-operation replay witness is therefore typed as
replay debt rather than falling into an ``unknown`` bucket; the legal-state
admission behavior remains the v290 strict-block/observe-mode contract.

The archived savings-qualified schedule miss and historical table
first/second-column witnesses now run as ordinary regressions, alongside the
UK emitted-adjudication ownership guard. This removes stale ``xfail`` markers
only after the production paths pass against their source-backed fixtures; it
does not authorize any new fallback or oracle-derived mutation.

The catalog ratchet's companion EE/NO/SE/NZ withholding hypotheses and FI
attribution/timeline P-role/falsifier metadata keep the evidence ledger total
when a shared tools shard discovers those rule literals. They are catalog and
metadata changes only, with no cross-jurisdiction replay-kernel edits.

### v292 CTSF baseline evidence ratchet (2026-08-10)

The live UK anchor scorer was compared with the frozen CTSF residual set before
removing the last two stale corpus-gate ``xfail`` markers. The only movement is
within the typed ``oracle_editorial_pathology`` family (215→298 total; the
affected acts are ``asp/2010/3`` 11→96, ``nia/2000/4`` 12→11, and
``ukpga/2012/14`` 65→64). There are no ``replay_bug``/``unknown`` residuals.
The baseline update is therefore an evidence/projection ratchet: replay
operations, target authority, and mutation-boundary behavior are unchanged.

### v294 ordinal-selected duplicate body carriers (2026-08-10)

The UK physical-boundary binding for an inserted subsection below an anonymous
`pgroup` now preserves the source target's sparse occurrence frame while
checking whether the selected section owns multiple anonymous `pgroup`
carriers. The proof admits the optional `crossheading` wrapper and the minimal
`part/chapter/p1group/section/pgroup` shape, then reuses the already-selected
logical `LegalAddress` for lookup; it does not rebuild a physical path and
shift the ordinal into a different sibling frame. Only the exact duplicate
carrier shape may declare the transparent `part/chapter` storage parent.

The production replay witness targets the second duplicate section with
`ordinals=((0, 2),)`, inserts after its existing subsection anchor, and proves
that the first section remains unchanged. With per-operation boundary auditing
enabled, replay emits the typed physical-path binding and no boundary escape;
the existing unique-carrier and unrelated-shape negatives remain unchanged.
This is a mutation-accounting/target-carrier closure only: no source action,
payload, lookup fallback, or oracle alignment is promoted.

### v295 quoted ``entry that begins`` schedule replacements (2026-08-11)

The UK source row for `uksi/2013/602` says `for the entry that begins
“Police area” substitute— …`. The canonical schedule-list replacement selector
now owns that exact quoted grammar form, records
`source_anchor_form=entry_that_begins`, and lowers it through the existing
`uk_effect_schedule_list_entry_replace` carrier. Replay still requires one
unique direct `schedule_entry` whose normalized text begins with the source
anchor; two matching entries remain a blocking
`uk_replay_schedule_list_entry_replace_unresolved` finding. No oracle text,
live order, or broad schedule replacement is used as authority.

The synthetic compile/observation witness, archive-backed
`ukpga/1978/30` effect `key-cc1865c36ce8243de301c79a33418976`, and ambiguous
prefix negative all pass. The full schedule compiler and UK effect/miss/source
adjudication set remain green; the direct effect report now carries one typed
operation, zero blocking lowering rejections, and deterministic execution
authorization for this source row.

### v296 appropriate-place table-row target carrier (2026-08-12)

Validated appropriate-place table-row claims now carry a lossless typed
``LegalAddress`` for the containing provision.  The persisted carrier retains
path, root, and sparse duplicate-occurrence ordinals; ``target_list_eid`` is
only a bounded display/source witness.  Validation proves the terminal typed
coordinate agrees with that witness and rejects missing, special, wrong-root,
or mismatched carriers.  The gate repeats the check for callers that bypass
validation, and emitted table-row operations use the typed address verbatim.

The checked-in s.276 and s.379 claims now carry explicit body-root addresses;
schedule-root, parent/ordinal, missing-carrier, and mismatch witnesses cover
the production seam.  Generic list/entry claims remain evidence-only.  This
is a source/evidence → legal-state identity closure; it does not infer the
editorial appropriate-place slot or widen table selection.

### v297 trailing replacement-repeal target carrier (2026-08-12)

Replacement source elaboration can carry a bounded tail of sibling repeals in
addition to the primary replacement.  That tail is now admitted only through
the canonical affected-target carrier: each display reference is parsed once
at the target-prelude waist, matched to one unique shared parent path/root
frame, and extended with the source-owned sibling leaf while retaining all
surviving parent occurrence ordinals.  The lowering tail receives those typed
``LegalAddress`` values verbatim; its reference strings remain expansion and
diagnostic witnesses only.  Ordering checks for label-changing substitutions
also consume the typed leaf labels rather than reparsing the display refs.

Missing or non-unique target frames are blocking, conserved residuals
(``uk_effect_trailing_repeal_typed_target_carrier_missing`` or
``..._mismatch``), and withhold the combined effect before generic lowering can
smuggle a path-only repeal into replay.  An omitted root is compatible only
with the explicit body compartment; supplements or any other explicit root
must match exactly.  This closes a source-elaboration → legal-state identity
seam without widening sibling ranges or inferring placement from live order.

### v298 UK address-inventory identity ratchet (2026-08-12)

The UK ``LegalAddress`` inventory now keys each audit site by normalized AST
shape, owning function, and site kind, using an occurrence discriminator only
for identical expressions in one owner.  The former file-global source
ordinal made an unrelated typed-carrier insertion look like a reclassification
of every following site.  The v3 catalog records 113 current constructor,
replacement, and projection seams; its schema is checked before the CI
ratchet reads it.

This is an evidence/projection audit improvement only.  It preserves the
distinction between a typed coordinate replacement, an intentional source
witness, a forbidden root/ordinal-dropping rebuild, and a non-authoritative
string/JSON projection.  Site ids never enter ``LegalAddress``, operation
identity, target lookup, or replay authorization.  The insertion-stability
regression is the guard against reintroducing positional audit identity.

### v299 UK source-first causal baseline manifest (2026-08-12)

The source-first v2 structural-review seam now has a typed run-manifest
producer.  ``UKReplayRegime`` names the strict source-first lane separately
from the legacy mixed/oracle-assisted diagnostic lane; ``UKCausalBaselineRun``
records the exact comparison profile, archive resource witness, requested
statutes, full rooted ``UKDivergenceAccount`` rows, and stable run root.  A
missing coordinate or effect-dimension owner remains an assurance blocker, so
the first canary can be measured without accidentally becoming an oracle or a
``current``-date claim.  The manifest is evidence/projection only: it grants
no replay authority and contains no score-based admission path.

### v300 UK explicit-date whole-law fixed-term expiry (2026-08-12)

The UK temporal owner now recognizes the narrow explicit-date whole-law
grammar in ``lawvm.uk_legislation.fixed_term_expiry``.  It consumes
materialized provision timelines, requires a whole-law subject and an owned
expiry marker, parses exactly one valid calendar date, and emits a
``StatuteValidityBound`` with source address, version id, content hash, clause
witness, and rule id.  The provision-state seam selects this extractor only
for ``jurisdiction=uk`` and projects the inclusive ``valid_until`` date and
exclusive ``expires_on`` cutoff without mutating replay state.

The parser/overlay boundary is deliberately typed: scoped, duration,
event-relative, bare ``expires on``, invalid, and conflicting forms emit
bounded UK diagnostics; no raw-text fallback computes a date or widens a
scope.  A governing residual yields ``expiry_unverified`` with its diagnostic,
while an unexpired bound leaves the ordinary selected version unchanged.
The UK believed-spec catalog and assumption register name the rule and its
remaining grammar frontier; FI extraction remains isolated to non-UK lanes.
