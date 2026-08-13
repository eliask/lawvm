# Poland frontend start (2026-08-11)

Status: source substrate plus the first conservative semantic vertical are
implemented.  The internal blueprint remains the implementation contract;
this note is the current handoff/status snapshot.  The frontend now has
typed Polish clause parsing, lowering, dry-run admission, shared-seam replay,
commencement/correction/checkpoint evidence carriers, and comparison
certificates.  It does not claim that every corpus family is parsed: every
unsupported family remains an explicit residual.

The execution checklist for other implementers is
`notes/POLAND_IMPLEMENTATION_PLAN.md`.  It records stage gates and the
currently qualified archive account/pilot identifiers; it does not replace the
internal blueprint.

## What is implemented

`PLPolandAcquirer` stages a conservative, resumable source crawl:

1. pin the official ELI OpenAPI document;
2. pin the `/acts` publisher/year universe and enumerate requested years;
3. fetch each act detail and parse metadata without guessing;
4. fetch references, structure JSON, HTML/PDF, every opaque `texts[]` file,
   and the official journal landing page;
5. discover and fetch every official PDF link exposed by that page;
6. persist all response observations, failures, residuals, and an immutable
   source-account head/manifest in `data/poland.farchive`.

The bounded `/changes/acts` request/parser is available for later incremental
synchronization. It is a keeper-change feed, not proof that legal text changed.
Every source carrier has `replay_authorized=False`; source acquisition never
creates a legal-state operation.

The standalone command is `scripts/import_poland_eli.py`. A tiny live run
should be completed before a long crawl:

```bash
systemd-run --user --scope -p MemoryMax=24G \
  uv run python scripts/import_poland_eli.py \
  --archive .tmp/poland-tiny.farchive --year-from 2020 --year-to 2020 \
  --max-publications 1 --workers 2 --min-interval 0.5 --pretty
```

The initial full corpus target is Dziennik Ustaw (DU), 2012 through the
current year. The default archive is `data/poland.farchive`; the default
limiter is four workers with a global 0.25-second inter-request floor. The
upstream documentation reviewed for this frontend publishes no rate-limit
contract, so the crawl remains deliberately conservative and uses bounded
backoff.

The archive has been acquired and audited read-only.  The source census,
amendment-formula census, relation audit, and consolidated-checkpoint index
write the blueprint outputs under a caller-selected directory.  The full
amendment census is intentionally an accounting pass: HTML units that are not
admitted amendment clauses are residual rows, not silently ignored coverage.
The source census now also hashes every official-journal PDF linked by each
archived landing page and classifies API/official PDF byte identity or
discrepancy; it never turns that comparison into replay authority.
The three-way relation account has also been re-run over 33,253 archived
metadata rows after bounded history closure: 24,789 target/amender rows remain
visible, including 14,829 target-absent and relation-asymmetry dispositions
caused by the partial source account.

The archive-backed account rebuild `full-crawl-rebuild-20260812` is partial but
honest: it expected 312,677 resource requests, has 61,615 fetched
observations, 251,062 missing-request residuals, and no unknown locators.  The
missing rows are not promoted to successful fetches.  Four focused pilot
accounts are complete for their selected publications (`pilot-bases-20260812`,
`pilot-target-1997-152-20260812`, `pilot-amenders-2011-20260812`, and
`pilot-targets-2011-20260812`), with only the known optional/privacy and old
structure residuals.

The archive pilot now exercises a real source chain.  It admits the HTML
candidate only after the archived Dziennik Ustaw landing page yields an
unambiguous official PDF and the API/official PDF bytes are accounted.  DU/2011/676 →
DU/2000/718 extracts 27 source clauses and lowers/replays 17 operations; the
remaining target paths are explicit source-history replay residuals because
DU/2000/718's archived original text does not contain nodes created by earlier
amendments.  The pilot does not insert those absent nodes.  Nested declared
scope and ELI `part` presentation-wrapper projection are both named and
tested.  A real structural context witness (`DU/1996/350`) contains several
target mentions before a nested scope colon; extraction now records
`POLAND.AST.DECLARED_SCOPE_AMBIGUOUS` on that context row, continues through
its children without guessing a scope, and accounts 224 units (11 clauses and
4 typed scope residuals) instead of aborting.  The same real witness contains
the exact-word replacement `wyraz ... zastępuje się wyrazem ...`; the parser
now admits that instrumental singular form as a typed text replacement.
Flat ELI article units also carry a structural article label. The parser uses
that typed carrier to exclude only the source article heading, so a witnessed
`Art. 48 ... w art. 833 w § 2 ...` clause resolves to `art. 833 / § 2`; the
same raw text without the carrier remains the named
`POLAND.AST.TARGET_CHAIN_AMBIGUOUS` residual. The typed target lattice keeps
`§` below `art.` for this compound shape while preserving same-level repeats
as residuals. The current bounded 1,000-publication census reports 8,002
observations and 45,863 residuals. `POLAND.AST.TEXT_INSERT_EXACT_WORDS`
accounts seven observations, including the two source-attested `DU/1997/926`
clauses that use `dodaje się przecinek oraz wyrazy`; a nearby sentence-payload
form remains a typed residual. The archive grew between census snapshots, so
the global count is an account snapshot rather than a parser-only delta.

The history-closure executor now consumes that same missing-target request
plan through `PLPolandAcquirer`: it fetches a bounded phase-one batch, parses
new detail metadata, expands newly discovered relations in subsequent rounds,
queues the discovered metadata's H/O/I and opaque text files, and records
fetcher gaps or malformed detail bytes as terminal residuals. Its
`remaining_requests` field keeps uncompleted supplemental resources visible
when max-round bounds stop a run. Unplanned fetch results and max-round
exhaustion are also named residuals; the executor cannot silently broaden the
source account or authorize replay. The latest bounded account
`history-batch400-20260812` fetched 88 of 100 attempted requests, discovered
17 previously absent historical publication details, retained 98,723
remaining request/resource rows, and emitted 12 fetch residuals plus the
named request-budget/max-round residuals. Its content-addressed report is
`pl://history-closure/history-batch400-20260812/c8fc7d759a8b6e2d1c48142a1640b3da81f5a7ff5eb9cc5557471b885c407cd2.json`.
That metadata closure expanded the measured plan from 14,724 to 98,682
requests (158,210 relation rows); the expansion is retained as evidence and
is not a reason to launch an unbounded crawl.

The replay-relevant `Akty zmienione` lane was then run separately as
`history-amended-batch420-20260812`: 83 of 100 requests fetched, 17 fetch
residuals plus the named budget/max-round residuals, and 14,659 remaining
requests. Its content-addressed report is
`pl://history-closure/history-amended-batch420-20260812/52267c0e080e669de0b4d26595bad96f41882679f199df7a1e4d5fa1a0a7c104.json`;
the category-only planner now measures 14,622 requests.

`execute_poland_history_closure_farchive(...)` and
`scripts/execute_poland_history_closure.py` now run this seam directly against
the archive. An explicit per-round request budget records deferred request IDs
and emits `POLAND.HISTORY.REQUEST_BUDGET`, making tiny live validation safe
against the planner's measured request set. The latest 100-request history
account fetched 88 responses and retains 98,723 remaining request/resource
rows plus 14 typed residuals. The first six-lane validation fetched one target
publication, and a capped 60-request batch fetched 52 responses for ten
targets; eight historical `/struct` requests returned typed 404 residuals. A
subsequent one-detail validation deliberately exposed graph expansion rather
than hiding it. Reports are recorded at
`.tmp/poland_history_tiny_20260812.json`,
`.tmp/poland_history_batch60_20260812.json`, and
`.tmp/poland_history_batch100_20260812.json`, and
`.tmp/poland_history_batch200_20260812.json`,
`.tmp/poland_history_batch300_20260812.json`, and
`.tmp/poland_history_batch400_20260812.json`, and
`.tmp/poland_history_amended_batch420_20260812.json`; the latest bounded report is
also stored content-addressed in the farchive under
`pl://history-closure/history-amended-batch420-20260812/`.

Checkpoint attachment is now archive-backed as well.  The loader records the
notice HTML lane (ELI web, API `text.html`, or API `H`), hashes notice and
attachment bytes, pins `legalStatusDate`, verifies the indexed target relation,
and retains every T/U attachment candidate.  It requires an explicit text-code
choice when both are present.  A real DU/2013/1450 → DU/2012/855 attachment
was selected on the T lane and reported one nonblocking unresolved amender-list
finding; no checkpoint is replay authority.  Use
`scripts/attach_poland_checkpoint.py` for the bounded report-producing seam.

Checkpoint preamble citations are now parsed from both ELI-style publication
IDs and Polish `Dz. U. z ... r. poz. ...` citations.  The exact citation-vs-ELI
amender join is a separate evidence account in
`scripts/audit_poland_checkpoint_preamble.py`; the full archive currently has
8,133 candidates, 965 parsed preambles, 912 target-absent rows, and 42,662
attachment/source residuals.  No citation is promoted to an amender, and no
checkpoint is used to repair replay.  The structural comparison seam now
accepts only an explicitly supplied checkpoint `/struct` plus optional HTML
pair, compares it one-way to the replay IR, and preserves missing/malformed
structure as typed residuals.  The current full archive has PDF-only
consolidated attachments for this purpose, so no exact checkpoint comparison
is claimed for those rows yet.

The measured checkpoint source gap now has its own bounded acquisition seam in
`src/lawvm/poland/checkpoint_acquisition.py` and
`scripts/execute_poland_checkpoint_acquisition.py`.  It plans only exact
notice HTML/PDF, `/struct`, and metadata-listed T/U attachment locators after
verifying the notice identity and `Tekst jednolity dla aktu` relation; present,
attempted, failed, and deferred request ids are conserved and the report is
stored content-addressed with replay authority disabled.  The latest checkpoint
index has 8,134 candidates: 1,110 target-present, 3,815 missing legal-status
dates, and 3,209 target-absent. Planning all target-present candidates reports
8,665 manifestation requests (8,271 absent and 394 already present); the
archive retains 40 `/struct`, 120 HTML, 80 PDF, 39 T, and 35 U manifestations,
with 1,931 T/U requests still absent. A 20-candidate offset-40 batch fetched
80/80 attempted requests with 79 deferred by its explicit budget and one
budget residual; 50 candidate-level `/struct`+HTML pairs are complete, but a
sampled 50-way pilot comparison produced no comparable replay result because
source extraction was blocked by duplicate element ids or missing official
landing/PDF lanes. No checkpoint was promoted to replay.
The CLI now accepts `--candidate-offset`, so bounded batches can advance past
an already-complete sorted prefix.  A one-request live
run for DU/2016/1812 → DU/2015/1265 fetched its T attachment, then a bounded
four-request run fetched the remaining T/U and HTML fallback lanes.  The
attachment loader now admits explicit T for that candidate while retaining
the unresolved PDF/structure residuals.  Reports are
`.tmp/poland_checkpoint_tiny_20260812.json`,
`.tmp/poland_checkpoint_batch4_20260812.json`,
`.tmp/poland_checkpoint_batch100_20260812.json`,
`.tmp/poland_checkpoint_batch120_20260812.json`, and
`.tmp/poland_checkpoint_batch140_20260812.json`; the latest archive report is
`pl://checkpoint-acquisition/checkpoint-batch140-20260812/0379d4f26eecf3c16d7be6e443ddd87450c122a8060eaaef30d5618e945b1790.json`.

The next bounded continuation kept the source lanes separate.  The
replay-relevant `history-amended-batch430-20260812` account fetched 83 of 100
requests, retained 14,581 request/resource rows, and emitted 17 fetch
residuals plus the named budget/max-round residuals.  Its content-addressed
report is
`pl://history-closure/history-amended-batch430-20260812/d464d327d3b0521275cf4f2b07fdbb04ece0de91886cb24747754ba613f0984b.json`;
the category-only planner now measures 14,544 requests.

The following bounded `history-amended-batch440-20260812` account fetched
98/100 requests, discovered 17 publication details, retained 14,505
request/resource rows, and emitted two not-found fetch residuals plus the
named budget/max-round residuals.  Its content-addressed report is
`pl://history-closure/history-amended-batch440-20260812/22626b583cbb117f6fe744ef93ea8d1a36ecf793db1b6c881bafa8faa7c4518b.json`;
the category-only planner now measures 14,454 requests.

The next category-restricted account, `history-amended-batch460-20260812`,
fetched 89/100 requests, retained 14,428 request/resource rows, and emitted
13 typed residuals. Its content-addressed report is
`pl://history-closure/history-amended-batch460-20260812/7e82b7ff8ff8c858c0636cc65efbbf9f0c47bba6e082742e5c40ae1d8a99f290.json`;
the refreshed `Akty zmienione` planner measures 14,382 requests. The relation
audit after this batch parses 33,372 detail locators and 160,162 relation rows
with zero audit residuals; target-absent and asymmetric rows remain visible in
`.tmp/poland_relation_audit_after_batch460_20260812.json`.

The official-journal corroboration lane now has bounded 10-, 50-, 50-, and
50-publication accounts (160 exact PDFs in these continuation batches). The
follow-up `official-pdf-batch50b-20260812` account fetched 50 PDFs and
persisted head
`pl://source-account/official-pdf-batch50b-20260812/head/sha256:6cc0a1eb4fed55bd3b2fc5612cc47d4791f12dc2a421de55293fc98dcddc7882.json`;
its 50 nonblocking out-of-scope link rows are retained in
`.tmp/poland_official_pdf_batch50b_20260812.json`.

The reusable bounded runner is `scripts/acquire_poland_official_pdfs.py`.
It defaults to one worker after the earlier archive concurrency race and
preserves deterministic out-of-scope link residuals. Its validation account
`official-pdf-batch50c-20260812` fetched 50 exact PDFs and persisted head
`pl://source-account/official-pdf-batch50c-20260812/head/sha256:baa9c9558e0569f9856105600a84a4a38eef049b1d68648e238e9559bd085ac7.json`;
the three continuation accounts now contain 160 exact official PDFs.

The read-only benchmark
`.tmp/poland_replay_benchmark_after_pdf160_20260812.json` now selects 576
closed ELI manifestation pairs (567 unique sources). Twenty-four strict pairs
compile and replay 69 operations with zero replay residuals and zero operation
rejection rate. The aggregate surface is intentionally also reported: 416
steps, 236 replay residuals (0.5673), and 452 partial/historical-chain rows.
The aggregate is not a claim about the strict admitted subset. A real
`DU/2013/797 -> DU/2013/119` row exposed a strict-prefix scope join crash; the
typed `_scoped_target` join now accepts deeper local point/letter targets, and
the real witness is covered by parser tests.

The following bounded continuation kept the acquisition lanes serialized. The
`history-amended-batch480-20260812` account fetched 90/100 requests, emitted
12 typed residuals, and left the category-only planner at 14,310 requests.
Its head is
`pl://history-closure/history-amended-batch480-20260812/e0ac6db5e870a209d45e7cf4a5065cbd13231a5b632ac8b2cd996ec81ab70757.json`.
The relation audit after this batch parses 33,389 detail locators and 160,670
relation rows with zero audit residuals; asymmetric and target-absent rows are
still retained as typed evidence. The official-PDF runner added
`official-pdf-batch50d-20260812` (50 exact PDFs; head
`pl://source-account/official-pdf-batch50d-20260812/head/sha256:9fd8baf5a3439bb328b806442f5cfe5229fa7b885c3fd56633ec8daf15e64de6.json`)
and 50 deterministic nonblocking out-of-scope link residuals.

The read-only benchmark
`.tmp/poland_replay_benchmark_after_pdf210_20260812.json` selects 579 closed
ELI pairs (570 unique sources). Twenty-eight strict pairs compile and replay
77 steps with zero strict replay residuals and zero strict operation rejection
rate. Aggregate accounting is 592 steps with 360 replay residuals over 451
partial and 100 blocked rows; this aggregate is not the admitted-subset error
rate. A direct source-backed chain probe also replayed
`DU/2013/797 -> DU/2013/119` followed by `DU/2013/1357 -> DU/2013/119`
sequentially (1 then 3 operations) from the original target IR. It is an
observation only; a full chain runner still needs one indexed archive pass and
typed date/source residuals. An exploratory broad archive census was stopped
after repeated index latency rather than inferring chain membership.

The next serialized acquisition slice, `history-amended-batch500-20260812`,
fetched 94/100 requests and emitted 8 typed residuals. Its head is
`pl://history-closure/history-amended-batch500-20260812/61adac083ef03838ed10cb68520906018165409356abb607c0f340db5d423ff1.json`;
the category-only planner now measures 14,280 requests. The relation audit
parses 33,406 detail locators and 163,451 relation rows with zero audit
residuals. The official-PDF runner added another 50 exact PDFs in
`official-pdf-batch50e-20260812` (head
`pl://source-account/official-pdf-batch50e-20260812/head/sha256:6f9080de9d461bb68b8a063201a51b9398aa3b3924ed3a4e0b64ac7c3a73a637.json`)
with 50 deterministic nonblocking out-of-scope link residuals.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_pdf260_20260812.json` selects 597 closed
pairs (586 unique sources). Thirty-seven strict pairs compile and replay 112
steps with zero strict replay residuals and zero strict operation rejection
rate. Aggregate accounting is 723 steps with 440 replay residuals over 456
partial and 104 blocked rows; this remains a source/history coverage account,
not an admitted-subset defect rate.

Checkpoint acquisition also advanced the target-present prefix with
`checkpoint-batch200-20260812` (candidate offset 100, 20 candidates). All 80
planned requests fetched with zero failures, deferred requests, and residuals;
its head is
`pl://checkpoint-acquisition/checkpoint-batch200-20260812/5195658c1df3f2c1c537cf69072f14c0f0551bec59e19f2e5199013faa164009.json`.
The rebuilt index is residual-free with 8,135 candidates: 1,197 pending
preamble, 3,816 missing legal-status dates, and 3,122 target-absent. These
checkpoint bytes remain comparison evidence only; no checkpoint was promoted
to replay authority.

Checkpoint batch `checkpoint-batch220-20260812` (offset 120, 20 candidates)
fetched all 80 attempted requests with no transport failures; 78 requests were
explicitly deferred under the 80-request budget and one typed residual was
retained. Its head is
`pl://checkpoint-acquisition/checkpoint-batch220-20260812/21f84ca5cb4353fa723774e48540a161cb436bb8e6be75a61d2c6eac3eec77ef.json`.
The candidate prefix remained open until that deferred set was accounted for;
the follow-up below closes this bounded 20-candidate slice.

The deferred continuation `checkpoint-batch220b-20260812` then fetched the
remaining 78 requests for the same 20 candidates with zero failures,
deferred requests, and residuals. Its head is
`pl://checkpoint-acquisition/checkpoint-batch220b-20260812/01b5c5adf8eef3ee5c2715e1d7b4409dfe15592cf211d377f5f7021164580235.json`.
The rebuilt index remains residual-free at 8,135 candidates (1,197 pending
preamble, 3,816 missing legal-status dates, 3,122 target-absent).

The official-journal lane then added `official-pdf-batch50f-20260812`: 50
exact PDFs, head
`pl://source-account/official-pdf-batch50f-20260812/head/sha256:dc05fc6ef81cf31f74a7ddd288aa55b7ab4b4fa0595ebd86993067dce380c035.json`,
and 50 deterministic nonblocking out-of-scope link residuals. The refreshed
benchmark `.tmp/poland_replay_benchmark_after_pdf310_20260812.json` selects
597 closed pairs (586 unique sources), now with 45 strict compiled pairs and
133 strict replay steps at zero strict replay residuals and zero strict
operation rejection rate. Aggregate accounting is 940 steps with 585 replay
residuals over 448 partial and 104 blocked rows; the strict subset remains the
only qualification metric.

History continuation `history-amended-batch510-20260812` fetched 94/100
requests and emitted 8 typed residuals; head
`pl://history-closure/history-amended-batch510-20260812/17ea06e897e858eb7493c44038ca7640722335f0e4fc9a856fff0c696c9431d9.json`.
The category-only planner remains at 14,280 requests across 2,380 source
records (six explicitly typed manifestation requests per record), so this
slice added receipts but did not reduce the frontier. Missing history remains
an explicit acquisition residual, not an inferred consolidation.

The official-PDF lane added `official-pdf-batch50g-20260812`: 50 exact PDFs,
head
`pl://source-account/official-pdf-batch50g-20260812/head/sha256:deb39958428f729e9c6ef803997885e48da4379cd02668f67de7735e8343fa06.json`,
and 50 deterministic nonblocking out-of-scope link residuals. The refreshed
benchmark `.tmp/poland_replay_benchmark_after_pdf360_20260812.json` selects
605 closed pairs (589 unique sources), with 54 strict compiled pairs and 167
strict replay steps at zero strict replay residuals and zero strict operation
rejection rate. Aggregate accounting is 1,107 steps with 678 replay residuals
over 447 partial and 104 blocked rows; official-PDF and lowering residuals
remain explicitly owned.

The parser/lowering seam gained one narrow real-corpus family:
`POLAND.AST.TEXT_DELETE_EXACT_WORDS_LIST` admits only a typed,
source-enumerated `skreśla się wyrazy „X” oraz „Y”` (or `i`) list. Each quoted
word lowers to its own exact-cardinality `TEXT_PATCH`, grouped and replayed in
source order. The archived `DU/1997/152` clause is the real witness; sentence
payloads and mixed prose remain `POLAND.AST.FAMILY_NOT_ADMITTED`. Forty-two
focused parser/lowering/replay tests cover positive, negative, strict,
grouping, and no-silent-drop behavior. The broad benchmark did not change its
strict population because this historical source is not in the current
source-complete target-edge subset.

Checkpoint slice `checkpoint-batch240-20260812` (offset 140, 20 candidates)
fetched 80/80 attempted requests with no failures; 79 requests were deferred
under the explicit budget and one typed residual was retained. Its head is
`pl://checkpoint-acquisition/checkpoint-batch240-20260812/92d10af561e32a6da062182d8b127fd70f1d697b2a6f09c8d914c93d5278449d.json`.
The paired continuation `checkpoint-batch240b-20260812` fetched the remaining
79 requests with zero failures, deferred requests, and residuals; head
`pl://checkpoint-acquisition/checkpoint-batch240b-20260812/627b7c10224b1619c3876f70d336a544747379a4b73212d1512b0da7aecaef5c.json`.
The rebuilt index remains residual-free at 8,135 candidates (1,197 pending
preamble, 3,816 missing legal-status dates, 3,122 target-absent).

Checkpoint `checkpoint-batch160-20260812` advanced candidate offset 60 with
20 candidates and 159 planned requests; all 80 attempted requests fetched,
79 remained deferred under the explicit budget, and one budget residual was
emitted.  Its report is
`pl://checkpoint-acquisition/checkpoint-batch160-20260812/02002db7c88819c9b0b8fc0077e6968255a02652e26755c46c21c863c4cf545b.json`.
The rebuilt index remains 8,134 candidates (1,110 target-present, 3,815
missing legal-status dates, 3,209 target-absent) with no index residuals.

Checkpoint `checkpoint-batch180-20260812` then advanced candidate offset 80
with 20 candidates and 158 planned requests; all 80 attempted requests
fetched, 78 remained deferred under the explicit budget, and one budget
residual was emitted. Its report is
`pl://checkpoint-acquisition/checkpoint-batch180-20260812/3e1355f885369812bc580408bae190e17b37ab81c29c4963ad25b00218dbbede.json`.
The rebuilt index remains 8,134 candidates with 33,355 parsed detail
locators and zero index residuals.

The parser now admits the source-attested two-quoted-payload `wstawia się`
exact replacement while retaining the compound multi-replacement witness as
`POLAND.AST.FAMILY_NOT_ADMITTED`.  The latest bounded census snapshot reports
7,981 observations and 45,828 residuals, including 27
`POLAND.AST.TEXT_REPLACE_EXACT_WORDS` observations; the archive changed during
the acquisition batches, so this is a named snapshot rather than a direct
counterfactual delta.  The focused parser suite is now 21 tests.  The archive
pilot preserves structural parse rule ids, paths, and snippets as blocking
residuals: the real `DU/2013/1450 -> DU/2012/855` repro reports
`POLAND.STRUCT.DUPLICATE_ELEMENT_ID` at
`$[1].children[3].children[0].children[4].id`, keeping the source outside
replay.

The relation layer now has a separate three-way completeness account: target
metadata `Akty zmieniające`, amender metadata `Akty zmienione`, and explicit
checkpoint amender rows are joined exactly and emitted as complete, missing,
or asymmetric evidence.  Run
`scripts/audit_poland_amendment_completeness.py` to write that account; it
does not alter the existing reciprocal relation audit.

Temporal evidence now keeps the same boundary: fixed and publication-relative
source clauses can produce a typed candidate date, external-event clauses stay
pending, and a disagreement with ELI `entryIntoForce` is a finding rather than
an overwrite.  Publication-relative month delays use a calendar-safe typed
resolver.  The advanced temporal parser records retroactive, expiry,
temporary-interval, and savings/transition shapes as evidence or bounded
residuals.  Explicitly scoped retroactive, expiry, and temporary-interval
effects now lower to core commencement/expiry event carriers; savings and
transition clauses remain typed residuals until a transition/applicability
carrier exists.  The archive pilot no longer
promotes `entryIntoForce` directly into operation provenance.  Corrections and
Constitutional Tribunal effects remain separate evidence families.  Dated and
explicitly scoped TK loss-of-force effects now lower to core expiry events;
delayed/pending TK effects remain typed residuals until an authoritative
resolution date and witness exist.  The parser
carries a versioned ZTP drafting-policy id selected by source date, with the
2026-03-01 boundary pinned to the official DU/2026/300 text; historical
programs cannot silently inherit the current regime.  Typed correction-notice
discovery and `Orzeczenie TK` relation discovery are evidence-only reports,
not amendatory effects.

The non-ELI source-stack waist is also named in `source_stack.py`: Sejm print
identity is `(term, number)` (including compound source numbers such as
`383-001`), documented print/process/attachment request plans are explicit,
and print/process JSON responses now pass through one total typed parser that
keeps valid siblings while emitting named malformed-row residuals.  Harmless
outer whitespace is retained in each row's raw payload and emitted as a
`POLAND.SOURCE_STACK.PRESENTATION_TRIM` normalization; whitespace-only fields
remain residuals.  A response header that proves an explicit page is
truncated emits `POLAND.SOURCE_STACK.PAGE_INCOMPLETE` at the account level;
the fetched bytes remain available and the next offset must be requested
explicitly.  ISAP
observations carry keeper-byte hashes, exact EU relation categories project to
metadata evidence, and explicit-locator request planners cover RPL and
PPIoP/TK lanes.  The parser has exact archive and read-only `farchive`
adapters; missing response bytes stay residual.  No preparatory or keeper
material is treated as replay authority.
Incremental ELI synchronization has an explicit overlap/page planner; the
delta feed remains a keeper-change hint and periodic full inventory remains
required.

The EU relation census is now a separate evidence report in
`eu_relations.py`.  It retains every selected ELI EU edge, classifies only the
identifier shape and date presence, records duplicate edges and malformed or
missing detail responses as residuals, and never resolves a CELEX-like value
into a Polish operation.  Running `scripts/census_poland_eu_relations.py` over
the current 33,253-row archive found zero selected EU relation rows; that is a
measured empty category, not a dropped lane.  Provision-level temporal meaning
remains outside this census until an authoritative Polish source clause proves
it.

`source_stack_acquisition.py` now provides the matching transport/account seam
for the non-ELI lanes.  It accepts only explicit `PLSourceStackRequest` rows,
uses bounded workers and a global inter-request floor, reuses cached bytes,
checks content length, retries only named transient statuses, and persists a
content-addressed source-stack head/manifest.  Every failed, missing, or
unreadable response remains a terminal residual; source-stack observations and
account rows remain `replay_authorized=False`. The operator command
`scripts/acquire_poland_source_stack.py` covers Sejm term/print planning and
explicit ISAP/PPIoP/TK/RPL/EU locators or a typed JSON request manifest; it
rejects malformed manifest rows before any network call. A capped live smoke
run against Sejm term 10 fetched both the print and process indexes (2/2,
zero transport residuals) into a temporary archive. The command now makes
offset/limit pages explicit (`--sejm-term-page TERM/OFFSET/LIMIT`); the main
archive account `source-stack-sejm-term10-20260812` retains 3,202 print rows
and 1,627 process rows with zero parser residuals, plus 3 and 44 named
presentation normalizations. Long process descriptions now retain a bounded
head/tail+SHA-256 normalization witness, so trailing whitespace beyond the
400-character display bound does not erase the before/after distinction or
drop a valid row. Production-lane population remains deliberate and
source-role-specific.

A second bounded source-stack smoke account, `source-stack-sejm-term11-page500-20260812`,
is complete in the main archive: both explicit page requests fetched (2/2),
with zero transport or parser residuals. The print and process endpoints both
returned an explicit empty `[]`; the process response also carried
`x-total-count: 0` and `content-range: items 0-0/0`. Its content-addressed
head is `sha256:e2a2f91481fef1dcc7285993c73db288a3f8f02fef7b8c52eb36a0c9cc474325`
under `pl://source-stack-account/source-stack-sejm-term11-page500-20260812/`.
The account is an acquisition observation only (`replay_authorized=false`),
and the empty category is retained as measured source evidence rather than
treated as proof that other Sejm pages or lanes are empty.

A four-lane smoke then exercised one explicit external request each for EU
relations, PPIoP/TK, RPL, and ISAP. Three requests fetched (EU HTTP 200 JSON,
PPIoP/TK HTTP 200 evidence HTML, and RPL HTTP 200 HTML); the initial ISAP
locator was a typed HTTP 404 residual. The witnessed ISAP `DocDetails.xsp`
locator subsequently fetched completely (account
`source-stack-isap-smoke-20260812`, 1/1, zero transport residuals, head
`sha256:733012abd0e4adba755a3df41f7168c47ed28184cd0f54a0b0de2f7dca23c017`),
but its 6,183-byte response advertises HTML despite the requested PDF media
type. It is retained as keeper-comparison evidence only; content-role
validation remains an explicit follow-up and no lane gains replay authority.
The source-stack regression suite remains green at 18 tests after these
observations.

The stable semantic waist is now:

```text
official HTML/struct witness
→ PLAmendmentProgram / typed residual
→ typed target + payload + temporal elaboration / core TemporalEvent
→ canonical LegalOperation
→ dry-run or shared apply-seam replay receipt
→ evidence certificate / checkpoint comparison
```

The amendment waist now admits exact numeric range/list replacement through a
typed `PLCompoundMember` group.  Each member keeps its own target, payload,
source span, and grouped operation identity; lowering expands only after the
ordered labels exactly match the source target list/range.  Missing, skipped,
non-orderable, or malformed members stay residuals, and replay never narrows a
compound source clause to one target.

Poland is treated as a single-language Polish legal corpus for this scope.
There is no Finland-style fi-FI/fi-SV parallel authoritative text lane to
model here; language-variant machinery should not be added unless a separate
source authority is identified.

## Source footing and remaining work

The official ELI/Sejm API is the machine-readable discovery and identity
surface; original electronic Dziennik Ustaw PDFs are the publication source.
HTML/structure are retained as corroborating manifestations, not replacements
for the official PDF. Relation consistency and the 500–1,000 instrument
formula census are now available as read-only accounts. Official `tekst
jednolity` candidates still require source-preamble/PDF adjudication and exact
tree comparison before they become comparison checkpoints, and the unsupported
formula families and live external-source adapters remain typed residuals. No
current text surface is allowed to repair replay.

The next bounded source frontier is explicit: continue the replay-relevant
`Akty zmienione` history lane before replaying absent ancestors, reviewing the
account after each 100-request round. The broad batch-400 expansion to 98,682
requests remains a measured source fact, not a reason to launch an unbounded
crawl. Then run the checkpoint acquisition planner over the remaining 1,931
missing T/U rows and missing `/struct`/PDF lanes, and compare only
manifestations that have both exact structure and HTML witnesses. Source-stack
population beyond term 10 and procedural savings/EU provision-level effects
remain later queues, not hidden fallbacks for these residuals.

Savings/transition formulas have a typed evidence carrier in `savings.py` for
the common “proceedings/cases/applications/claims begun before entry into
force” family. It records subject, boundary, and prior/current-rule
disposition, but procedural applicability is not lowered into replay until a
core executable dimension and exact target-scope admission exist; other
shapes remain source-bearing residuals.

Delayed Constitutional Tribunal effects likewise require an explicit
`PLConstitutionalResolutionWitness` (matching judgment id, ISO loss-of-force
date, authority locator, and lowercase SHA-256 witness digest) before the
lowering seam emits a core expiry event. The witness is carried in the
lowering result; a missing or mismatched witness remains a named residual.

Official references:

- [ELI/Sejm API documentation](https://api.sejm.gov.pl/eli_pl.html)
- [ELI OpenAPI document](https://api.sejm.gov.pl/eli/openapi/)
- [Polish ELI guide](https://eli.gov.pl/)

The Poland shard now passes 171 tests after the metadata-resource closure,
source-stack CLI/page, page-accounting, identity, presentation-normalization,
amendment-target-safety, fail-closed declared-scope/context traversal, truncated-normalization-
witness, enumerated range/list lowering, bounded history-closure execution, and
history-validation and checkpoint-acquisition additions, including the
comma-plus-words exact insertion witness and nearby negative. The previous capped
affected gate was green: boundary 47, Poland 159, and tools-audit-release
passed 402 tests plus one expected skip, with release hygiene green (run id
`20260812T085540Z-262057`). The checkpoint-acquisition slice is now gated:
run `20260812T091235Z-352195` passed boundary 47, Poland 164, and
tools-audit-release 402 plus one expected skip, with release hygiene green.
The long-tail source-stack witness fix is also gated: final run
`20260812T092757Z-439933` passed boundary 47, Poland 164, and
tools-audit-release 402 plus one expected skip, with release hygiene green.
The fail-closed context-scope traversal is gated: final run
`20260812T093504Z-486314` passed boundary 47 and Poland 165, with release
hygiene green.
The source-attested instrumental-singular word-replacement slice, offset-aware
checkpoint selection, current history-account handoff, structural
article-heading disambiguation, and `§`/article target-ordering slice were
gated by `20260812T100440Z-666987` (boundary 47, Poland 169, release hygiene
green). The comma-plus-words exact insertion slice and its nearby negative,
together with the updated tracker/handoff, are gated by
`20260812T102011Z-808404` (boundary 47, Poland 171, release hygiene green).
The separate regex performance gate also passed 65 tests with one expected
xfail.
The final affected rerun after the batch-420 handoff update is
`20260812T102502Z-841765` (boundary 47, Poland 171, release hygiene green).
The `wstawia się` parser continuation and batch-430/160 evidence update are
gated by `20260812T103305Z-892131` (boundary 47, Poland 173, release hygiene
green); the regex gate remains 65 passed with one expected xfail.
The structural-residual preservation test previously brought the Poland shard
to 174 tests; the scope-prefix fix and official-PDF batch runner tests now
bring it to 186 tests. The affected gate is green for this continuation
before handoff. That documentation/shard gate is now green as
`20260812T134924Z-1834262` (boundary 47, tools/release 402 passed with one
expected skip, release hygiene green); the preceding full Poland slice gate
also passed 186 Poland tests. The latest documentation gate is green as
`20260812T141118Z-1943328` (boundary 47, tools/release 402 passed with one
expected skip, release hygiene green).
Poland change gate also passed tools-audit-release 402 plus 1 expected skip
(run id `20260811T235858Z-2217660`). This remains a validated implementation
slice, not a declaration that the residual grammar, temporal, or source-stack
families are complete.

## Continuation after gate `20260812T142446Z-2028568`

The exact official-journal corroboration lane added
`official-pdf-batch50h-20260812`: 50 fetched publication PDFs, 50 deterministic
nonblocking out-of-scope-link residuals, and head
`pl://source-account/official-pdf-batch50h-20260812/head/sha256:438fc8507c4815ad9f6a0f2bb77663380139bc8a5a8121f63e6155d7d75d3e44.json`.
The read-only benchmark
`.tmp/poland_replay_benchmark_after_pdf410_20260812.json` now selects 605
closed pairs (589 unique sources), with 58 strict compiled pairs and 178
strict replay steps at zero strict replay residuals and zero strict operation
rejection rate. The aggregate accounting surface is 1,204 operation steps
with 746 replay residuals over 443 partial and 104 blocked rows; 957 blocking
residuals, 246 lowering residuals, 177 missing-PDF rows, and 147
PDF-corroboration-pending rows remain explicitly owned. The aggregate is a
coverage/residual account, not an admitted-subset defect rate.

Replay-relevant history continuation `history-amended-batch520-20260812`
fetched 89/100 requests, emitted 13 typed residuals, and persisted head
`pl://history-closure/history-amended-batch520-20260812/a7de5f3cc9f824914e3620826a7cc3d787cf3b3c23e419934471ecad799243a3.json`.
The refreshed category-only plan
`.tmp/poland_history_plan_after_batch520_20260812.json` accounts 24,583 source
rows and 14,304 requests with zero planner residuals. The relation audit
`.tmp/poland_relation_audit_after_batch520_20260812.json` parses 33,440 detail
locators and 165,136 relation rows with zero audit residuals; reciprocal,
reciprocal-missing, target-absent, and unpaired dispositions remain evidence,
not replay authority.

Checkpoint acquisition advanced the target-present prefix at offset 160 with
`checkpoint-batch260-20260812`: 20 candidates, 144 planned, 80/80 attempted
and fetched, 64 deferred under the explicit budget, and one budget residual;
its head is
`pl://checkpoint-acquisition/checkpoint-batch260-20260812/6f4db36004538e71c9927524ac99485d4d3cd657952a235b680865beb1974492.json`.
The continuation `checkpoint-batch260b-20260812` fetched the remaining 64
requests with zero failures, deferrals, or residuals; head
`pl://checkpoint-acquisition/checkpoint-batch260b-20260812/3b7e790071765877f70f0ae049dd2ebc7ba296b4268f163dd1d8b59790148893.json`.
The rebuilt index
`.tmp/poland_checkpoint_index_20260812_after_batch260.json` is residual-free:
8,135 candidates, 1,207 pending preamble, 3,816 missing legal-status dates,
3,112 target-absent, and 33,440 parsed detail locators. Checkpoint bytes remain
comparison evidence only.

The affected gate for this continuation is green as
`20260812T142446Z-2028568`: ruff, typing, ownership, boundary 47, Poland 186,
tools-audit-release 402 with one expected skip, and release hygiene all pass.
The strict source-complete subset is clean; the broad historical, PDF,
checkpoint, structural, and lowering frontiers remain represented by typed
residuals and are not silently promoted.

### Parser continuation: standalone punctuation replacement

The parser now admits the source-attested standalone punctuation family
`POLAND.AST.TEXT_REPLACE_PUNCTUATION`: canonical `.`/`;`/`,` operands are
carried as exact typed text payloads and lower through the ordinary cardinality
checked text-patch seam. The real `DU/2012/1546` clause
`w pkt 2 średnik zastępuje się kropką;` is covered alongside a synthetic
article/paragraph witness. A punctuation replacement combined with a following
insert/repeal remains `POLAND.AST.FAMILY_NOT_ADMITTED` so the parser cannot
silently discard the second action; the mixed `kropkę ... i dodaje pkt` case is
the negative witness. Focused parser/lowering/replay tests pass (47), and the
full Poland shard is at 191 tests.

The read-only benchmark
`.tmp/poland_replay_benchmark_after_punctuation_20260812.json` selects 610
closed pairs (593 unique sources), with 54 strict compiled pairs and 159
strict replay steps at zero strict replay residuals and zero strict operation
rejection rate. The aggregate account is 1,181 steps with 730 replay
residuals over 452 partial and 104 blocked rows. The apparent reduction of
four compiled rows relative to the prior snapshot is intentional: those rows
previously admitted a structural insertion while dropping the punctuation
operation; they now retain a typed lowering residual instead of violating
replay conservation. This is a safety correction, not a source-complete error.
The parser continuation is gated by `20260812T144347Z-2134263`: boundary 47,
Poland 191, and release hygiene are green.

### Acquisition continuation after PDF batch 50i / history batch 530

The official-journal lane added `official-pdf-batch50i-20260812`: 50 fetched
exact PDFs and 50 deterministic nonblocking out-of-scope-link residuals, head
`pl://source-account/official-pdf-batch50i-20260812/head/sha256:ed3085030c9cd3fbdddfd49dcf79707cb835c02d74280e8e7d197345b384d418.json`.
The replay-relevant history lane `history-amended-batch530-20260812` fetched
85/100 requests, emitted 17 typed residuals, and persisted head
`pl://history-closure/history-amended-batch530-20260812/3a8aa926a85832713bd0dea4123935d1e4ad78ca14a948d7cdfd112abef58394.json`.
The refreshed category-only plan
`.tmp/poland_history_plan_after_batch530_20260812.json` accounts 24,625 source
rows and 14,358 requests with zero planner residuals; the relation audit
`.tmp/poland_relation_audit_after_batch530_20260812.json` parses 33,457 detail
locators and 166,332 relation rows with zero audit residuals.

Checkpoint acquisition advanced offset 180 with `checkpoint-batch280-20260812`:
20 candidates, 158 planned, 80/80 attempted and fetched, 78 deferred under
the explicit budget, and one budget residual. Its continuation
`checkpoint-batch280b-20260812` fetched the remaining 78 with zero failures,
deferrals, or residuals. Heads are
`pl://checkpoint-acquisition/checkpoint-batch280-20260812/76c377feb4b8d67b457f1faee28427968dd34fc80a07c3b7192cd541a879e25e.json` and
`pl://checkpoint-acquisition/checkpoint-batch280b-20260812/47aa96031e3990efa4698fa9c54c555aecb863802f13b49ec8cd7a3a15d0418d.json`.
The rebuilt index `.tmp/poland_checkpoint_index_20260812_after_batch280.json`
is residual-free: 8,135 candidates, 1,207 pending preamble, 3,816 missing
legal-status dates, 3,112 target-absent, and 33,457 parsed detail locators.

The read-only benchmark
`.tmp/poland_replay_benchmark_after_pdf460_20260812.json` selects 610 closed
pairs (593 unique sources), with 62 strict compiled pairs and 183 strict
replay steps at zero strict replay residuals and zero strict operation
rejection rate. Aggregate accounting is 1,298 operation steps with 782 replay
residuals over 444 partial and 104 blocked rows; 131 official-PDF-missing and
113 PDF-corroboration-pending rows remain typed. The strict metrics are the
qualification surface; the aggregate remains a coverage/residual account.

### Official-PDF lane closure

The bounded runner continued with `official-pdf-batch50j-20260812` (50 PDFs,
head `pl://source-account/official-pdf-batch50j-20260812/head/sha256:6287e3beb716d6d1b7cb9eab5a56f18000e7e354b067a9e91952c515edae7f70.json`),
`official-pdf-batch50k-20260812` (50 PDFs, head
`pl://source-account/official-pdf-batch50k-20260812/head/sha256:1b72037f93f21fc99659c119a417b236822ef74775ab60476c5a9a9677198738.json`),
and `official-pdf-batch50l-20260812` (the final 33 PDFs, head
`pl://source-account/official-pdf-batch50l-20260812/head/sha256:bdb0244467fd3871547577b37c5a904d06b5d24e552d1b55ce44fe0134c8370e.json`).
The next bounded invocation `official-pdf-batch50m-20260812` selected zero
publications and persisted a complete empty-selection receipt (head
`pl://source-account/official-pdf-batch50m-20260812/head/sha256:bdfdfcad3b1ec3c00660bffe6212891a481a351b412a72496b1b8e29a3dc1b05.json`,
zero residuals). This closes the exact-PDF selector over the current closed
candidate population; it does not promote any PDF to replay authority.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_pdf593_20260812.json` selects 610 closed
pairs (593 unique sources), with 89 strict compiled pairs and 289 strict
replay steps at zero strict replay residuals and zero strict operation
rejection rate. Aggregate accounting is 1,810 operation steps with 966 replay
residuals over 417 partial and 104 blocked rows. The PDF-missing and
PDF-corroboration-pending rule classes are now absent from this report; the
remaining blocking frontier is structural, lowering, replay, target scope,
and historical-chain evidence.
The empty-selection receipt behavior and closure documentation are gated by
`20260812T150242Z-2225712`: boundary 47, Poland 191, and release hygiene are
green.

The parser now also recognizes the census-backed exact deletion wording
`uchyla się wyrazy „X”`.  Its no-target `DU/2012/1389` table-row witness stays
`POLAND.AST.TEXT_DELETE_TARGET_MISSING`; mixed sentence payloads remain
unadmitted.  The follow-up benchmark
`.tmp/poland_replay_benchmark_after_uchyla_20260812.json` is strict-clean
(89 compiled pairs, 289 replay steps, zero strict residuals/rejections) while
the aggregate account remains 1,811 steps / 967 replay residuals across the
partial and blocked population.

The target scanner was tightened after the full census found that the prefix
in `ustawie` could be misread as `ust.`.  A letter boundary after target
markers and a `§ N` source-heading witness now preserve typed nested regulation
targets without broadening scope.  Bounded history/checkpoint continuation
accounts through batches 550/320 and exact PDF batches 50n/50o are persisted;
the latest benchmark has 626 closed pairs, 101 strict-clean compiled pairs,
304 strict replay steps, and zero strict residuals/rejections (aggregate
1,817/961 steps/residuals).  Sejm term-index accounts for terms 1–11 are now
archived; empty API terms remain explicit receipts, and the other source-stack
lanes remain locator-blocked rather than inferred.

The continuation gate `20260812T154826Z-2431983` is green: Poland 198,
boundary 47, typing/ruff, ownership, and release hygiene all pass.

## Continuation after structural paragraph-heading witness (2026-08-12)

The source-heading boundary is now structural for both article and paragraph
leaves.  ELI extraction carries a typed `PLTargetRef` in
`PLSourceClause.source_heading`, separate from the enclosing `article_label`;
the parser may skip `Art. N.`/`§ N.` only when that witness agrees.  This
resolves the real `DU/1966/151` paragraph clause without broadening a raw-text
scan, while the no-heading control remains a typed
`POLAND.AST.TARGET_CHAIN_AMBIGUOUS` residual.  Focused tests pass 64 and the
full Poland shard passes 200.

Bounded acquisition continued with `history-amended-batch570-20260812`
(90 fetched, 12 typed residuals, 14,439 execution requests remaining),
`checkpoint-batch340`/`340b`, and `checkpoint-batch360`/`360b` (each selected
20 candidates; all deferred checkpoint requests completed with zero failures).
The refreshed planner has 24,733 rows and 14,394 requests with zero planner
residuals; the relation audit has 33,527 parsed detail locators and 170,926
relation rows with zero residuals; the checkpoint index has 8,137 candidates
and zero index residuals.  Official PDFs reopened by the new candidate were
closed by batches `50p` and `50r`; the following `50q`/`50s` empty receipts
prove selector exhaustion.

Final benchmark:
`.tmp/poland_replay_benchmark_final_20260812.json` selects 637 closed pairs
(606 unique sources), with 183 strict-clean compiled pairs and 386 strict
replay steps at zero strict residuals/rejections.  The broad account remains
341 partial and 113 blocked rows: 1,926 operation steps, 987 replay residuals
(0.512461), and 290 lowering residuals.  Remaining lowering classes are
annex/external payloads, form/position insertions, mixed punctuation-plus-
insert clauses, and four non-monotone target chains; they remain typed
residuals rather than guessed replay.  No source or benchmark account grants
replay authority.

The structural-heading continuation and documentation are gated by
`20260812T162832Z-2617074`: ruff, typing, ownership, boundary 47, Poland 200,
and release hygiene are green.

## Target-binding continuation (2026-08-12)

The next replay seam is implemented in
`src/lawvm/poland/target_resolution.py`: a named target-binding phase now runs
between lowering and dry-run/replay.  It proves exact paths first, then admits
only a unique full live-IR path matching the explicit `(kind, label)` suffix.
The selected path, candidates, source operation id, and rule are carried by
`PLTargetBindingFinding`; ambiguous and absent paths retain the original
operation and a residual.  Insert targets are never treated as existing
nodes: only their parent or preceding anchor context is bound.  This is a
structural address recovery, not a raw-text or replay fallback.

The synthetic target-resolution/replay tests and real
`DU/2011/676 → DU/1996/350` witness are green.  Full Poland tests pass 204.
Benchmark `.tmp/poland_replay_benchmark_binding_20260812.json` reports 637
closed pairs / 606 sources, 250 strict-clean pairs and 656 strict replay steps
at zero residuals, with 347 broad replay residuals (0.180166), 1,578 applied
operations, 274 partial rows, and 113 blocked rows.  Remaining target-binding,
lowering, and historical-chain residuals are preserved; no operation is
authorized by the benchmark.

The affected gate for this continuation is green as
`20260812T165019Z-2706026`: ruff, typing, shard ownership, boundary 47,
Poland 204, and release hygiene all pass.

## Compound punctuation/insertion and bounded acquisition continuation (2026-08-12)

One source-explicit compound family is now represented by the typed
`PLCompoundOperation` carrier: a punctuation replacement followed by insertion
of a same-level sibling.  The parser admits only a monotone target chain, one
unquoted punctuation pair, one `dodaje się` marker, one sibling label, and one
quoted payload.  Lowering preserves source order and group identity; replay
consumes the resulting text-patch and insert operations without re-parsing raw
Polish.  Annex/form/table and other multi-target or external-payload families
remain explicit residuals.  The synthetic gates and real-shaped
`DU/2013/1451` witness pass.

Current benchmark
`.tmp/poland_replay_benchmark_compound_sequence_20260812.json`: 643 closed
pairs / 610 sources, 259 strict-clean pairs and 737 strict replay steps at zero
strict residuals/rejections.  The broad account is 269 partial and 115 blocked
rows, 271 lowering residuals, 1,964 operation steps, 1,606 applied operations,
and 357 replay residuals (0.181772).  The broad rate includes newly exposed
historical-target absence and text-selector residuals; it is not a completion
claim and no account grants replay authority.

Acquisition remains bounded and auditable.  `history-amended-batch580-20260812`
fetched 80 requests and retained 14,417 remaining requests plus 12 typed
residuals; the category planner has 24,753 rows / 14,382 requests and the
relation audit has 33,542 parsed detail locators / 171,849 relation rows with
zero audit residuals.  Checkpoint `380`/`380b` completed its 20-candidate
prefix and the latest index has 8,137 candidates (1,228 pending preambles,
3,818 missing legal-status dates, 3,091 target-absent).  PDF `50t`/`50u` are
recorded, including the empty selector receipt; no external lane is promoted
to legal-state authority.

Full Poland tests pass 210; the affected gate is green as
`20260812T172119Z-2830702` (ruff, typing, ownership, boundary 47, Poland 210,
release hygiene), and the regex gate remains 65 passed with one expected
xfail.

## Position insertion and anchor safety continuation (2026-08-12)

The real `DU/2013/590 → DU/2013/39` clause `po poz. 13 dodaje się poz. 13a`
is now represented by the typed frontend-local `PLTargetKind.POSITION`.  The
target and anchor resolve to the witnessed `SUBSECTION` IR kind; untyped table
phrasing such as `po pozycji dotyczącej ...` remains a residual.  Position
tokens are ignored by the default citation scanner and admitted only in the
`po`/`się` insertion context, so the new target kind cannot widen publication
reference scope.  The implementation deliberately does not infer replacement
or range semantics from a `poz.` label.

Replay gained a fail-closed contextual-anchor check.  An insert with an absent
declared anchor emits `POLAND.REPLAY.INSERT_ANCHOR_ABSENT` and leaves the state
unchanged; it may not substitute a root-level insertion.  The strict replay
regression test drives that production path and preserves the residual receipt.

Benchmark
`.tmp/poland_replay_benchmark_position_anchor_safe_20260812.json` selects 643
closed pairs / 610 unique sources, with 258 strict-clean pairs and 730 strict
replay steps at zero strict residuals and rejections.  The broad account is
270 partial and 115 blocked rows, 1,991 operations, 1,583 applied operations,
243 lowering residuals, and 407 replay residuals (0.204420; operation
rejection 0.204922).  The higher broad residual count versus the preceding
position snapshot is intentional: unsafe root fallback is now recorded as a
blocking anchor residual rather than mutating unrelated root state.  The
benchmark remains evidence with `replay_authorized=false`.

The full Poland shard passes 214 tests.  The affected gate is green as
`20260812T174032Z-2919702` (ruff, typing, ownership, boundary 47, Poland 214,
and release hygiene), and the separate regex gate remains 65 passed with one
expected xfail.  This closes the implementation slice only: historical target
absence, target-binding ambiguity, annex/form/table payloads, and other
unadmitted source families remain explicit blockers; Poland is not finished.

## Position part-context continuation (2026-08-12)

The live target witness explains the remaining position residual: in
`DU/2013/39`, `§ 1` and the numbered `poz.` list are sibling ELI `part`
wrappers.  Position insertions now carry the typed parser rule
`POLAND.AST.INSERT_POSITION`.  Binding admits only one exact-label root-level
`subsection` anchor in the flattened target IR under
`POLAND.TARGET.POSITION_PART_CONTEXT`; ambiguity is a blocking typed finding,
and ordinary insertion operations cannot use this recovery.  The vacant slot
is derived only after the anchor is bound, then replay applies the normal
sorted root insertion.  No raw-text or label-only fallback was added.

The real `DU/2013/590 → DU/2013/39` position clause now applies all eight
insertions; `DU/2014/641 → DU/2013/39` is also closed.  Synthetic positive and
negative binding tests plus an archive-shaped sibling-part fixture cover the
production seam.  Benchmark
`.tmp/poland_replay_benchmark_position_part_20260812.json` selects 643 closed
pairs / 610 unique sources, with 260 strict-clean pairs and 745 strict replay
steps at zero strict residuals and rejections.  Broad accounting is 268
partial and 115 blocked rows, 1,991 operations, 1,599 applied operations, 243
lowering residuals, and 391 replay residuals (0.196384; operation rejection
0.196886).  The benchmark remains evidence with `replay_authorized=false`.

The full Poland shard passes 217 tests.  The affected gate is green as
`20260812T175600Z-2987728` (ruff, typing, ownership, boundary 47, Poland 217,
and release hygiene), and the separate regex gate remains 65 passed with one
expected xfail.  This closes the typed position seam; historical target
absence, source-stack and checkpoint locator gaps, annex/form/table payloads,
and unadmitted grammar families remain blockers.

## Repeal-list conservation and sequence anchor continuation (2026-08-12)

The archived `DU/2015/1928` formula `uchyla się art. 136 i art. 137` revealed
that the singular repeal AST could silently retain only `art. 137`.  The
parser now keeps the complete source clause as the typed residual
`POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED`; neither target is promoted to
replay until a dedicated repeal-list carrier is available.

The replay seam now has the named recovery
`POLAND.REPLAY.INSERT_AFTER_REPEALED_ANCHOR`.  It requires an exact earlier
applied repeal of the same anchor and a shared declared parent; the vacant
insert target is then contextualized and passed to sorted insertion.  A failed
repeal, absent parent, or cross-parent anchor still emits the existing blocking
residual.  Strict synthetic coverage and real archive rows
`DU/2011/676`, `DU/2014/1962`, `DU/2014/950`, and `DU/2016/1302` exercise this
sequence without raw-text recovery.

The qualification snapshot
`.tmp/poland_replay_benchmark_repeal_anchor_20260812.json` has 643 closed
pairs / 610 unique sources, 262 strict-clean pairs, and 757 strict replay
steps at zero strict residuals/rejections.  Its broad account is 2,003
operations, 1,611 applied, 391 replay residuals (0.195207), and 238 lowering
residuals across 266 partial and 115 blocked rows.  It remains an evidence
report with `replay_authorized=false`; historical/source-chain absence,
annex/form/table payloads, binding ambiguity, and unadmitted grammar families
are still explicit blockers.

The affected gate is green as `20260812T182924Z-3141314` (ruff, typing,
ownership, boundary 47, Poland 221, and release hygiene); the separate regex
gate remains 65 passed with one expected xfail.

## Acquisition closure repair and source-complete benchmark (2026-08-12)

The bounded `Akty zmienione` history lane advanced with
`history-amended-batch590-20260812`: one 90-request round fetched 90 requests,
retained 14,599 request/resource rows, and emitted 12 typed
fetch/budget/max-round residuals.  The category planner now accounts 24,822
rows / 14,556 requests with zero planner residuals; the relation audit accounts
33,559 parsed detail locators / 172,971 relation rows with zero audit
residuals.

Checkpoint accounting found that the artifact labelled `checkpoint-batch380`
had actually selected offset 400.  The missing target-present slices at
offsets 280, 300, 320, 340, 360, and 380 were acquired as paired bounded
repair/continuation accounts.  All six slices fetched 948 requests in total,
with zero failures and zero residuals after continuation.  Reports are kept in
the paired `.tmp/poland_checkpoint_batch{280,300,320,340,360,380}_repair[_b]_20260812.json`
files; `.tmp/poland_checkpoint_batch400_20260812.json` records the already
complete offset-400 slice.  The rebuilt
`.tmp/poland_checkpoint_index_20260812_after_repairs.json` is residual-free:
8,137 candidates, 1,228 pending preambles, 3,818 missing legal-status dates,
and 3,091 target-absent rows.  These bytes remain checkpoint evidence and do
not acquire replay authority.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_history590_checkpoint_repairs_20260812.json`
selects 645 closed pairs / 612 unique sources.  It has 262 strict-clean
compiled pairs and 757 strict replay steps at zero strict residuals and
rejections.  Broad accounting is 267 partial and 116 blocked rows, 2,003
operations, 1,611 applied operations, 238 lowering residuals, and 391 replay
residuals (0.195207; operation rejection 0.195706).  The two additional pairs
contribute typed source-admission/official-PDF blockers only; no compiled or
replay metric improves by assumption.  `replay_authorized` remains false;
historical/source-chain, annex/form/table, binding, and unadmitted grammar
frontiers remain open.

## Source-complete repeal-list carrier (2026-08-12)

The source-explicit same-level formula `uchyla się art. 136 i art. 137` now
emits one typed `PLTargetListMember` per target under
`PLInstructionKind.REPEAL_LIST` (`POLAND.AST.REPEAL_TARGET_LIST`).  Lowering
projects the members into ordered singular repeal operations in one group, so
replay consumes both targets independently and cannot delete only the last
sibling.  The production admits only a complete same-level token stream joined
by `i`/`oraz`; mixed-level chains, comma-only or malformed connectors, trailing
unproved targets, and lost members stay
`POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED` with the source witness intact.

The real `DU/2015/1928` row now compiles seven operations and applies all seven
without a replay residual.  `DU/1950/46` remains a real mixed-chain residual;
synthetic comma/malformed negatives and strict no-authority checks cover the
firewall.  Focused parser/lowering/replay tests pass 79 and the full Poland
shard passes 225.

Benchmark
`.tmp/poland_replay_benchmark_repeal_list_20260812.json` selects 645 closed
pairs / 612 unique sources.  It has 261 strict-clean compiled pairs and 756
strict replay steps at zero strict residuals/rejections.  Broad accounting is
268 partial and 116 blocked rows, 1,998 operations, 1,613 applied operations,
245 lowering residuals, and 384 replay residuals (0.192192; operation
rejection 0.192693).  The lower broad rate and smaller operation count are the
expected conservation correction: mixed repeal prose that had previously
produced singular operations is now retained as a typed residual, not silently
narrowed.  `replay_authorized` remains false.

The affected gate is green as `20260812T190218Z-3303776` (ruff, typing,
ownership, boundary 47, Poland 225, release hygiene); the separate regex gate
remains 65 passed with one expected xfail.

## Bounded history-600 and checkpoint-preamble audit (2026-08-12)

`history-amended-batch600-20260812` fetched 92 requests, retained 14,535
request/resource rows, and emitted 10 typed fetch/budget/max-round residuals.
The category planner now accounts 24,837 rows / 14,490 requests with zero
planner residuals; the relation audit accounts 33,576 parsed detail locators /
174,010 relation rows with zero audit residuals.  The replay benchmark remained
at the repeal-list snapshot’s 645 selected pairs and unchanged qualification
figures, so this round did not yet close a replayable source gap.

The post-repair checkpoint-preamble report
`.tmp/poland_checkpoint_preamble_after_repairs_20260812.json` accounts 33,576
metadata rows and 8,137 checkpoint candidates as 1,861 parsed rows plus
40,143 residuals: one exact join, 511 preamble/ELI disagreements, 16 ELI
amenders absent from preambles, three preamble IDs absent from the ELI graph,
and 1,330 target-absent source accounts.  The checkpoint lane is therefore a
measured source/metadata frontier; its text remains comparison evidence and
never becomes replay authority.

## Typed publication-citation boundary (2026-08-12)

The archived `DU/1921/447 -> DU/1920/494` formula showed that `Dz. Ust. Rz.
P.` in a historical publication citation was being interpreted as subsection
`ust. rz` under `Art. 9`.  The canonical parser now recognizes the bounded
citation span, emits a `PLTargetCitationBoundary` evidence carrier, and uses
the named rule `POLAND.AST.TARGET_CITATION_BOUNDARY` to exclude only the
citation's target-like `Ust.` token.  Normal nested `art. 9 ust. 2` targets and
targets introduced after a citation remain unchanged.  Lowering reports the
boundary as a nonblocking finding from the typed carrier; no downstream phase
re-scans raw prose and the finding cannot authorize replay.

The real row now resolves to `section 9` and applies its single replacement
without a replay residual.  Synthetic positive/negative cases and a lowering
production-path assertion cover the seam.  Benchmark
`.tmp/poland_replay_benchmark_citation_boundary_20260812.json` selects 645
closed pairs / 612 unique sources: 262 strict-clean compiled pairs and 757
strict replay steps with zero strict replay residuals/rejections.  Broad
accounting is 267 partial and 116 blocked rows, 1,998 operations, 1,614
applied operations, 245 lowering residuals, and 383 replay residuals
(`0.191692`; operation rejection `0.192192`).  The account remains evidence
only (`replay_authorized=false`); historical/source-chain, annex/form/table,
target-binding, and unadmitted grammar frontiers are still open.

The affected gate is green as `20260812T192845Z-3416506`: ruff, typing, shard
ownership, boundary 47, the full Poland shard (228 tests), and release
hygiene all pass.  The separate regex gate remains 65 passed with one
expected xfail.

## Current residual-frontier disposition (2026-08-12)

The current source-complete qualification account is 645 closed pairs / 612
unique sources.  The strict-clean subset is 262 pairs / 757 replay steps with
zero strict replay residuals and zero operation rejections.  The broad account
is 267 partial and 116 blocked rows: 584 blocking residuals, 245 lowering
residuals, 1,998 operation steps, 1,614 applied operations, and 383 replay
residuals (`0.191692`; operation rejection `0.192192`).  These numbers are
accounting evidence, not replay authority (`replay_authorized=false`).

Every remaining implementation lane has a typed blocking reason:

* **Source coverage:** the bounded history planner still has 24,837 rows /
  14,490 requests; the repaired checkpoint index has 8,137 candidates (1,228
  pending preambles, 3,818 missing legal-status dates, and 3,091 target-absent
  accounts).  The preamble audit has 1,861 parsed rows and 40,143 conserved
  residuals (one exact join, 511 preamble/ELI disagreements, 16 ELI amenders
  absent from preambles, three preamble IDs absent from the graph, and 1,330
  target-absent accounts).  These are acquisition/source-authority gaps, not
  permission to synthesize replay state.
* **Parser/lowering:** the measured residual families are 110 incomplete
  replacement units, 84 missing insert targets, 25 unadmitted families, 12
  invalid compound punctuation sequences, nine unadmitted repeal lists, four
  ambiguous target chains, and one unenumerated range.  The dominant cases
  reference annex/form/table payloads or multi-target/non-monotone syntax; no
  exact payload or ordered target carrier is present to authorize a mutation.
* **Binding/replay:** exact targets are absent in 324 rows, live context is
  ambiguous in 39, and insert-slot context is blocked in 37.  Replay retains
  264 absent replacements, 53 absent insert anchors, 35 absent repeals, 13
  occupied inserts, 12 absent text targets, six non-cardinal text selectors,
  and one absent renumber target.  Converting, widening, or falling back on
  any of these would violate the mutation boundary.

Accordingly, the local implementation lanes are blocked on source evidence or
an explicitly witnessed new grammar family; there is no safe semantic patch
left to apply from the current artifacts.  A future bounded acquisition may
reopen one named lane when it supplies the missing payload/target witness.  An
unbounded crawl or an oracle-driven fallback is not a completion criterion.

## Continuation handoff (2026-08-12)

The executable tracker remains sufficient; no second architecture plan is
needed.  The latest parser seam adds a typed compound content-wrap sequence
(`RENUMBER_CONTENT_TO_CHILD` followed by `INSERT_UNIT`) and a separate
same-level existing-unit renumber recognizer.  Ranges, multi-child inserts,
cross-level renumbers, annex/form/table payloads, and unresolved history stay
explicit residuals.  See `notes/POLAND_IMPLEMENTATION_PLAN.md` for the
source witnesses, tests, benchmark, and acquisition account.

The latest bounded acquisition account is `history-amended-batch630-20260812`:
91 requests fetched, 11 typed residuals, and 14,553 remaining requests.  The
post-batch planner accounts 24,888 rows / 14,508 requests with zero planner
residuals; the relation audit accounts 33,610 detail locators / 175,008 rows
with zero audit residuals.  The direct benchmark remains 645 pairs / 612
sources, with 259 strict-clean pairs and 744 replay steps at zero strict
replay error/rejection.  The affected gate `20260812T204244Z-3816004` passes
ruff, ty, ownership, boundary, the 237-test Poland shard, and release hygiene;
the regex gate passes 65 tests with one expected xfail.

## Acquisition continuation and PDF closure (2026-08-13)

The executable tracker remains sufficient; the bounded acquisition lane is
being advanced without a second architecture plan.  History accounts
`history-amended-batch680-20260812` (95 fetched, seven typed residuals) and
`history-amended-batch690-20260813` (92 fetched, ten typed residuals) are
persisted.  The post-batch category planner accounts 24,994 rows / 14,226
requests with zero planner residuals; the execution account reports 14,274
requests remaining.  The relation audit accounts 33,712 detail locators /
177,773 relation rows with zero audit residuals.

Exact official-publication PDF closure fetched 10 files in
`official-pdf-batch50k-20260813` and eight in
`official-pdf-batch50l-20260813` (each batch also preserves its typed
residuals).  The second batch supplied the missing source witness for
`DU/1960/163 -> DU/1950/108`, which is now a strict-clean compiled pair.

The latest benchmark
`.tmp/poland_replay_benchmark_after_history690_pdf50l_20260813.json` selects
709 pairs / 636 unique sources.  It has 260 strict-clean pairs / 745 strict
replay steps at zero strict residuals/rejections, with 328 partial and 121
blocked rows, 2,004 operations / 1,615 applied, 254 lowering residuals, and
388 replay residuals (`0.193613`; operation rejection `0.194112`).  No selected
row remains blocked solely by an official-PDF-missing finding, and all reports
remain `replay_authorized=false`.

The current plan is sufficient for implementation; no second architecture
plan is needed.  The bounded history lane continued as
`history-amended-batch700-20260813` (93 fetched, nine typed residuals), with a
post-batch planner of 25,016 rows / 14,160 requests and a relation audit of
33,729 detail locators / 178,308 relation rows, both with zero audit/planner
residuals.  `official-pdf-batch50m-20260813` fetched eight exact PDFs and
supplied one additional strict-clean source pair.

The newest benchmark
`.tmp/poland_replay_benchmark_after_history700_pdf50m_20260813.json` selects
723 pairs / 644 unique sources.  It has 261 strict-clean pairs / 746 strict
replay steps at zero strict residuals/rejections, with 339 partial and 123
blocked rows, 2,005 operations / 1,616 applied, 254 lowering residuals, and
388 replay residuals (`0.193516`; operation rejection `0.194015`).  No selected
row remains blocked solely by an official-PDF-missing finding; reports remain
`replay_authorized=false`.

The next bounded history account, `history-amended-batch710-20260813`,
fetched 95 requests with seven typed residuals.  Its planner accounts 25,035
rows / 14,118 requests with zero planner residuals; the relation audit
accounts 33,746 detail locators / 180,239 relation rows with zero audit
residuals.  The corresponding `official-pdf-batch50n-20260813` fetched five
exact PDFs with five typed residuals and supplied the missing witness for
`DU/2014/1778 -> DU/2013/1247`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_history710_pdf50n_20260813.json` selects
734 pairs / 649 unique sources.  It has 262 strict-clean pairs / 747 strict
replay steps at zero strict residuals/rejections, with 349 partial and 123
blocked rows, 2,101 operations / 1,672 applied, 256 lowering residuals, and
428 replay residuals (`0.203713`; operation rejection `0.204188`).  The
qualification report remains evidence only (`replay_authorized=false`).

The bounded history continuation `history-amended-batch720-20260813` fetched
99 requests with three typed residuals.  Its planner accounts 25,101 rows /
14,184 requests with zero planner residuals; the relation audit accounts
33,763 detail locators / 182,286 relation rows with zero audit residuals.
`official-pdf-batch50o-20260813` fetched eight exact PDFs with eight typed
residuals and supplied the missing witnesses for `DU/1980/6 -> DU/1974/230`
and `DU/1982/124 -> DU/1969/96`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_history720_pdf50o_20260813.json` selects
753 pairs / 657 unique sources.  It has 264 strict-clean pairs / 749 strict
replay steps at zero strict residuals/rejections, with 364 partial and 125
blocked rows, 2,110 operations / 1,675 applied, 259 lowering residuals, and
434 replay residuals (`0.205687`; operation rejection `0.206161`).  The
qualification report remains evidence only (`replay_authorized=false`).

## Bounded history bundle and PDF closure (2026-08-13)

The five-round history bundle `history-amended-batches730-770-20260813`
fetched 473 requests with 33 typed residuals and left 14,060 requests.  The
planner accounts 25,193 rows / 14,016 requests with zero planner residuals;
the relation audit accounts 33,824 detail locators / 184,603 relation rows
with zero audit residuals.  `official-pdf-batch50p-20260813` fetched 25 exact
PDFs with 25 typed residuals and supplied the missing source witness for four
newly compiled pairs: `DU/1956/61 -> DU/1950/458`,
`DU/1974/230 -> DU/1960/303`, `DU/1974/230 -> DU/1971/249`, and
`DU/1982/80 -> DU/1960/67`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches730_770_pdf50p_20260813.json`
selects 813 pairs / 682 unique sources.  It has 268 strict-clean pairs / 756
strict replay steps at zero strict residuals/rejections, with 420 partial and
125 blocked rows, 2,200 operations / 1,727 applied, 271 lowering residuals,
and 472 replay residuals (`0.214545`; operation rejection `0.215000`).  The
account remains evidence only (`replay_authorized=false`), and history
acquisition remains open and rate-limited.

## Bounded history continuation (2026-08-13)

The next five-round history bundle `history-amended-batches780-820-20260813`
fetched 482 requests with 24 typed residuals and left 14,126 requests.  Its
planner accounts 25,335 rows / 14,052 requests with zero planner residuals;
the relation audit accounts 33,888 detail locators / 188,661 relation rows
with zero audit residuals.  `official-pdf-batch50q-20260813` fetched 30 exact
PDFs with 30 typed residuals and supplied the missing witnesses for six
compiled pairs: `DU/1975/91 -> DU/1960/168`, `DU/1975/91 -> DU/1960/309`,
`DU/1975/91 -> DU/1961/320`, `DU/1975/91 -> DU/1966/151`,
`DU/1975/91 -> DU/1974/141`, and `DU/1984/34 -> DU/1974/115`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches780_820_pdf50q_20260813.json`
selects 884 pairs / 714 unique sources.  It has 274 strict-clean pairs / 771
strict replay steps at zero strict residuals/rejections, with 481 partial and
129 blocked rows, 2,422 operations / 1,868 applied, 321 lowering residuals,
and 551 replay residuals (`0.227498`; operation rejection `0.228737`).  Only
three exact-PDF gaps and three typed missing-link cases remain; the account
remains evidence only (`replay_authorized=false`).

## History bundle 830–870 and PDF-link frontier (2026-08-13)

The 830–870 history bundle `history-amended-batches830-870-20260813`
fetched 462 requests with 44 typed residuals and left 13,992 requests.  Its
planner accounts 25,452 rows / 13,962 requests with zero planner residuals;
the relation audit accounts 33,950 detail locators / 190,234 relation rows
with zero audit residuals.  `official-pdf-batch50r-20260813` fetched 18 exact
PDFs with 18 typed residuals and supplied the missing witnesses for nine
additional pairs: `DU/1974/116 -> DU/1968/6`,
`DU/1974/231 -> DU/1960/309`, `DU/1974/231 -> DU/1962/54`,
`DU/1974/280 -> DU/1968/6`, `DU/1975/232 -> DU/1968/6`,
`DU/1977/43 -> DU/1972/114`, `DU/1977/43 -> DU/1974/117`,
`DU/1984/268 -> DU/1980/111`, and `DU/1984/268 -> DU/1982/267`.
The empty `official-pdf-batch50s-20260813` receipt proves that no more exact
PDF links are selectable for this snapshot; three `OFFICIAL_PDF_LINK_MISSING`
rows remain typed source blockers.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches830_870_pdf50r_20260813.json`
selects 956 pairs / 732 unique sources.  It has 283 strict-clean pairs / 801
strict replay steps at zero strict residuals/rejections, with 537 partial and
136 blocked rows, 2,476 operations / 1,906 applied, 323 lowering residuals,
and 567 replay residuals (`0.228998`; operation rejection `0.230210`).  The
qualification account remains evidence only (`replay_authorized=false`).

## History bundle 880–920 and PDF continuation (2026-08-13)

The 880–920 history bundle `history-amended-batches880-920-20260813`
fetched 462 requests with 44 typed residuals and left 14,038 requests.  Its
planner accounts 25,589 rows / 13,980 requests with zero planner residuals;
the relation audit accounts 34,015 detail locators / 192,296 relation rows
with zero audit residuals.  `official-pdf-batch50t-20260813` fetched nine
exact PDFs with nine typed residuals and supplied the missing witnesses for
three additional pairs: `DU/1975/234 -> DU/1971/116`,
`DU/1983/165 -> DU/1981/122`, and `DU/1986/180 -> DU/1964/59`.
Four selected rows remain exact-PDF gaps and four remain typed
`OFFICIAL_PDF_LINK_MISSING` source cases.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches880_920_pdf50t_20260813.json`
selects 982 pairs / 742 unique sources.  It has 286 strict-clean pairs / 807
strict replay steps at zero strict residuals/rejections, with 560 partial and
136 blocked rows, 2,513 operations / 1,933 applied, 326 lowering residuals,
and 577 replay residuals (`0.229606`; operation rejection `0.230800`).  The
qualification account remains evidence only (`replay_authorized=false`).
## History bundle 930–970 and PDF continuation (2026-08-13)

The 930–970 history bundle `history-amended-batches930-970-20260813`
fetched 496 requests with ten typed residuals and left 13,950 requests.  Its
planner accounts 25,736 rows / 13,896 requests with zero planner residuals;
the relation audit accounts 34,076 detail locators / 195,269 relation rows
with zero audit residuals.  `official-pdf-batch50u-20260813` fetched 40 exact
PDFs with 40 typed residuals and supplied the missing witnesses for nine
additional pairs: `DU/1973/89 -> DU/1972/114`, `DU/1983/176 -> DU/1982/210`,
`DU/1983/176 -> DU/1982/216`, `DU/1983/318 -> DU/1982/51`,
`DU/1983/318 -> DU/1982/56`, `DU/1983/318 -> DU/1983/176`,
`DU/1985/141 -> DU/1982/57`, `DU/1985/174 -> DU/1983/165`, and
`DU/1989/104 -> DU/1970/134`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches930_970_pdf50u_20260813.json`
selects 1,108 pairs / 782 unique sources.  It has 295 strict-clean pairs / 821
strict replay steps at zero strict residuals/rejections, with 673 partial and
140 blocked rows, 2,734 operations / 2,088 applied, 385 lowering residuals,
and 643 replay residuals (`0.235187`; operation rejection `0.236284`).  Six
exact-PDF gaps and four typed missing-link cases remain; the account remains
evidence only (`replay_authorized=false`).

## History bundle 980–1020 and PDF continuation (2026-08-13)

The 980–1020 history bundle `history-amended-batches980-1020-20260813`
fetched 477 requests with 29 typed residuals and left 14,024 requests.  Its
planner accounts 25,924 rows / 13,866 requests with zero planner residuals;
the relation audit accounts 34,149 detail locators / 199,954 relation rows
with zero audit residuals.  `official-pdf-batch50w-20260813` fetched 28 exact
PDFs with 28 typed residuals and supplied the missing witnesses for 14
additional compiled pairs, including the `DU/1935/200`, `DU/1987/181`,
`DU/1988/254`, and `DU/1989/175` amendment families.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batches980_1020_pdf50w_20260813.json`
selects 1,206 pairs / 810 unique sources.  It has 309 strict-clean pairs / 844
strict replay steps at zero strict residuals/rejections, with 753 partial and
144 blocked rows, 2,929 operations / 2,200 applied, 436 lowering residuals,
and 726 replay residuals (`0.247866`; operation rejection `0.248890`).  The
account remains evidence only (`replay_authorized=false`).

## History bundle 1030–1070 and official-PDF closure (2026-08-13)

The bounded history bundle `history-amended-batches1030-1070-20260813`
fetched 262 requests and retained 244 typed residuals, leaving 13,730 planned
requests.  Its planner accounts 26,090 rows / 13,896 requests with zero
planner residuals; the relation audit accounts 34,185 detail locators /
201,766 relation rows with zero audit residuals.  The residuals are 238 fetch,
five request-budget, and one max-round; 237 of the fetch residuals are HTTP
404 `NOT_FOUND` source absences and one is HTTP 503.  This is an owned
source-pathology frontier, not an invitation to invent missing history.

The exact-PDF closure `official-pdf-batch50x-20260813` fetched eight PDFs with
eight typed `POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE` residuals.  They all record
the privacy-policy PDF exposed outside the requested journal/year/position
path.  Four rows became strict compiled witnesses:
`DU/1958/40 -> DU/1950/173`, `DU/1989/24 -> DU/1982/214`,
`DU/1989/24 -> DU/1984/129`, and `DU/1989/24 -> DU/1985/137`.

The newest benchmark
`.tmp/poland_replay_benchmark_after_history1030_1070_pdf50x_20260813.json`
selects 1,234 pairs / 819 unique sources.  It has 314 strict-clean pairs /
854 strict replay steps at zero strict residuals/rejections, with 773 partial
and 147 blocked rows, 2,963 operations / 2,219 applied, 438 lowering
residuals, and 741 replay residuals (`0.250084`; operation rejection
`0.251097`).  Six exact-PDF-missing rows and four typed missing-link rows
remain; the account remains evidence only (`replay_authorized=false`).

## History batch 1080 and official-PDF selector exhaustion (2026-08-13)

The one-round continuation `history-amended-batch1080-20260813` fetched 95
requests and retained seven typed residuals: five HTTP 404
`POLAND.ACQUISITION.NOT_FOUND` structure requests, one request-budget receipt,
and one max-round receipt.  It discovered no new publication details.  The
refreshed planner accounts 26,114 rows / 13,836 absent requests with zero
planner residuals; the relation audit accounts 34,202 detail locators /
202,279 relation rows with zero audit residuals.

The newly exposed exact-PDF closure `official-pdf-batch50y-20260813` fetched
nine PDFs with nine typed `POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE` residuals and
closed three pairs: `DU/1982/269 -> DU/1982/122`,
`DU/1984/187 -> DU/1962/54`, and `DU/1985/181 -> DU/1963/114`.  The following
`official-pdf-batch50z-20260813` account selected zero publications and
retained zero residuals, proving that no further exact PDF link is selectable
for this archive snapshot.

The newest benchmark
`.tmp/poland_replay_benchmark_after_batch1080_pdf50y_20260813.json` selects
1,258 pairs / 828 unique sources.  It has 317 strict-clean pairs / 857 strict
replay steps at zero strict residuals/rejections, with 794 partial and 147
blocked rows, 2,972 operations / 2,225 applied, 439 lowering residuals, and
744 replay residuals (`0.250336`; operation rejection `0.251346`).  Six exact
PDF-missing rows, four typed missing-link rows, and two corroboration-pending
findings remain; the account remains evidence only
(`replay_authorized=false`).

## Leaf-owned multi-target scope (2026-08-13)

The archive pilot now resolves multi-target acts at structural leaf scope. It
emits typed title/publication-citation witnesses, records `target_element_ids`,
and applies only those leaves to the requested related act. Ambiguous leaves
remain blocking `POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED` findings; no
article-wide fallback is used for them. The synthetic compound-target
regression and real witnesses `DU/1919/516 -> DU/1919/335`,
`DU/1933/247 -> DU/1923/924`, and the two separate `DU/1961/33` leaves pass.

The bounded benchmark
`.tmp/poland_replay_benchmark_after_leaf_scope_20260813.json` now reports 340
strict-clean pairs / 876 strict replay steps (zero strict residuals and
rejections), 771 partial and 147 blocked rows, 2,986 operations / 2,257
applied, and 726 replay residuals (`0.243135`; operation rejection `0.244139`).
The remaining 304 article-scope and 13 leaf-scope ambiguity rows are retained
as evidence; the account is not a completion claim and remains
`replay_authorized=false`.

## Exact-word deletion variant (2026-08-13)

The canonical parser now admits the source-attested `skreśla się końcowe
wyrazy` form within the exact-word deletion family, with the same typed target
and quoted-payload proof. `końcowe zdanie` remains a residual. The real
`DU/1962/158 -> DU/1959/167` witness now compiles/replays cleanly.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_leaf_scope_delete_words_20260813.json`
reports 341 strict-clean pairs / 877 strict replay steps (zero strict
residuals/rejections), 770 partial and 147 blocked rows, 2,988 operations /
2,258 applied, and 727 replay residuals (`0.243307`; operation rejection
`0.244311`).

## Farchive storage classes (2026-08-13)

The initial archive had 91,730 blobs but every `storage_class` was `(none)`.
The byte-owned classifier in `src/lawvm/poland/storage.py` found 21,843 PDFs,
18,972 HTML payloads, 50,092 JSON payloads, 556 ZIPs, 266 UTF-8 text payloads,
and one empty response; there are no XML payloads in this snapshot. The
NULL-only backfill found zero conflicts and was applied in bounded WAL-
checkpointed batches. Future Poland acquisition/account writes pass the same
class to Farchive; the class is compression policy only and cannot authorize
replay. See `notes/POLAND_FARCHIVE_STORAGE_POLICY.md` for the dictionary
repack results and continuation procedure.
