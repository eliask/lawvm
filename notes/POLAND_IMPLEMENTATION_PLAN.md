# LawVM Poland implementation tracker

Status: active, 2026-08-12.  This is an execution tracker, not a second
semantic specification.  The repository-wide
compiler contract remains `AGENTS.md`, `notes/DISCIPLINE_GATES.md`, and the
pipeline/receipt contracts linked there.

## Scope decision

Poland is treated as a single-language Polish frontend.  Polish legislation
does not have a Finland-style co-equal bilingual statute stream, so there is
no `pl-PL`/second-language legal-state axis in this plan.  Translation or
foreign-language material may be retained as source evidence later, but it
does not authorize Polish replay.

## Plan adequacy decision

The existing blueprint is sufficient as the governing plan for the current
implementation horizon. The blueprint defines the source-role contract, v1 inclusion/exclusion boundary, typed
residual policy, pilot works, acquisition architecture, assurance gates, and
the widening sequence.  This file is only its executable tracker: it records
which blueprint deliverables have landed, the verifier for each one, and the
owned residual frontiers.  No second architecture plan is needed unless a
frontier changes a typed waist or adds a new source authority; that change
must then get its own source witness, rule, and regression rather than an
informal expansion of v1.

Accordingly, “implemented” below means the deliverable and its accounting
gate exist, not that every excluded legal family has been guessed into replay.
The next implementation work is selected from the explicit residuals in
Stages 5–8 and the broader corpus canaries in Stage 9.

## Execution stages and gates

| Stage | Deliverable/gate | Status and evidence |
| --- | --- | --- |
| 0. Source contract | ELI/API/official-journal source roles, identities, text variants, and residual policy | **Implemented** in `src/lawvm/poland/{identifiers,sources,eli_api,source_manifestations}.py`; Poland acquisition tests and typed source witnesses pass. |
| 1. Acquisition | Resumable, rate-limited phase-separated acquisition into `data/poland.farchive`; append-only observations and account heads | **Implemented and exercised.** Pilot account heads: `pilot-bases-20260812`, `pilot-target-1997-152-20260812`, `pilot-amenders-2011-20260812`, `pilot-targets-2011-20260812`. Full archive account rebuild: `full-crawl-rebuild-20260812`, partial with 312,677 expected requests, 61,615 fetched, 251,062 missing, no unknown locators. Missing rows remain typed residuals. |
| 2. Census | Source-manifestation, formula, target-shape, temporal, checkpoint, and relation census outputs | **Implemented.** Full-archive census is intentionally accounting-oriented: non-amendment and unsupported units remain residuals rather than disappearing. HTML/API PDF bytes are compared with every archived official-journal PDF linked by the landing page; after the bounded history batches, the three-way account was re-run over the current 33,253 archived metadata rows (24,789 relation rows, with 14,829 target-absent and asymmetry rows retained) by `scripts/audit_poland_amendment_completeness.py`. The evidence-only EU relation census (`census_poland_eu_relations_farchive`) now accounts selected EU categories, identifier shape/date presence, duplicates, malformed details, and missing bytes; the current archive has zero selected EU relation rows, not an unreported lane. |
| 3. Clean/structure | Immutable structural IR; presentation wrappers named and optionally projected | **Implemented.** `POLAND.STRUCT.PRESENTATION_PART_FLATTENED` is an explicit projection; default preserves wrappers. |
| 4. Parse/extract | One typed Polish amendment parser; nested declared scope; every source unit owned | **Expanded v1 family.** Nested scope is carried in `PLSourceClause.scope`; archive extraction maps multi-target articles only when title evidence and ELI relations agree. Exact numeric ranges and repeated same-level target lists now require a complete ordered source enumeration, emit one grouped `PLCompoundMember` carrier per target, and lower only after all labels agree. Unenumerated, skipped, non-orderable, or malformed groups remain `POLAND.AST.RANGE_REQUIRES_ENUMERATION` / typed endpoint residuals instead of narrowing to one target; ambiguous multi-target declared chapeaux fail with `POLAND.AST.DECLARED_SCOPE_AMBIGUOUS`; exact-text target scans exclude quoted operands. Structural context extraction now catches that named ambiguity as a residual, continues visiting child units without invented scope, and preserves the bounded source witness; the real archived `DU/1996/350` witness now accounts 224 units (11 clauses, 4 ambiguous-scope residuals) instead of aborting. The exact-word recognizer admits the source-attested instrumental singular `wyrazem` and the source-attested `dodaje się przecinek oraz wyrazy` exact-text insertion form. The latter has a dedicated positive `DU/1997/926` witness and a nearby sentence-payload negative, while table/structural insertions remain residual. Flat ELI article and paragraph leaves now carry a typed `PLSourceClause.source_heading`; only that structural witness may exclude an `Art. N.`/`§ N.` source heading from the target chain. Without it, repeated or non-monotone target chains remain `POLAND.AST.TARGET_CHAIN_AMBIGUOUS`. The typed target lattice ranks `§` below `art.` so witnessed `art. 833 … § 2` chains are admitted while same-level repeats remain residual. A narrowly witnessed punctuation-replacement-plus-sibling-insertion sentence is represented as an ordered `PLCompoundOperation` sequence; exact replacements shared by an explicitly connected same-level target list now lower as one typed step per target under `POLAND.AST.TEXT_REPLACE_EXACT_WORDS_TARGET_LIST`; nested/mixed lists and qualifiers remain residual. The source-attested existing-content wrap now also admits one explicit article/section parent whose `§ 1` child is followed by exactly one quoted `§ 2` child under `POLAND.AST.COMPOUND_SECTION_RENUMBER_INSERT`; the same-target punctuation-plus-quoted-words form now emits a typed replace→append sequence under `POLAND.AST.COMPOUND_PUNCTUATION_TEXT_INSERT`; full-form `ustęp`/`punkt`/`podpunkt` insertion labels now enter the same canonical target scanner only when numeric/legal (including witnessed suffixes such as `3bis`), and plural lists stay typed residuals. Inflected `artykule`/`artykułu` forms and parenthesized labels such as `ust. (2)` are carried by that same scanner. An insertion target is scanned only before its payload boundary, so target-like labels inside quoted payloads can no longer hijack a structural insertion; multiple explicit inserted labels emit `POLAND.AST.INSERT_TARGET_LIST_UNADMITTED`. Mixed tails and multi-child ranges remain residual. The full-unit replacement parser also admits the three witnessed numeric `otrzymuje brzmienie; „…”;` forms while preserving relative/annex/reference variants as residuals. Annex/form/table and other compound families remain residual. The remaining unsupported families stay visible. |
| 5. Lower/replay pilot | Archive-backed source → clauses → lowering → dry-run → shared replay, with no target invention | **Partial by design; recursive closure seam implemented.** `archive_pilot.py` now admits HTML only after an unambiguous archived Dziennik Ustaw PDF is found and API/official bytes are accounted. DU/2011/676 → DU/2000/718 produced 27 operations, 17 applied; the remaining replay residuals are absent-source-chain targets. `execute_poland_history_closure(...)` now executes planned ELI detail/reference/structure/text requests through the existing rate-limited acquirer, parses newly discovered detail metadata into the next bounded round, queues every metadata-listed text resource (H/O/I and opaque siblings), and retains missing/unplanned/malformed/fetch residuals plus an explicit `remaining_requests` account on bounded exhaustion. `execute_poland_history_closure_farchive(...)` and `scripts/execute_poland_history_closure.py` now run that closure directly against `data/poland.farchive`; an explicit per-round request budget records deferred request IDs and a named `POLAND.HISTORY.REQUEST_BUDGET` residual. Broad batch `history-batch400-20260812` fetched 88/100 requests, discovered 17 previously absent publication details, retained 98,723 remaining request/resource rows, and emitted 12 fetch residuals plus the named budget/max-round residuals; its report is archived at `pl://history-closure/history-batch400-20260812/c8fc7d759a8b6e2d1c48142a1640b3da81f5a7ff5eb9cc5557471b885c407cd2.json`. Its all-category metadata closure expanded the measured plan to 158,210 relation rows and 98,682 requests, so that broad executor is intentionally not launched as an unbounded crawl. Category-restricted `history-amended-batch420-20260812` and `history-amended-batch430-20260812` each fetched 83/100 `Akty zmienione` requests, retaining 14,659 and then 14,581 request/resource rows; the latter report is `pl://history-closure/history-amended-batch430-20260812/d464d327d3b0521275cf4f2b07fdbb04ece0de91886cb24747754ba613f0984b.json`. The replay-relevant `Akty zmienione` planner is now 14,544 requests. Reports are preserved at `.tmp/poland_history_tiny_20260812.json`, `.tmp/poland_history_batch60_20260812.json`, `.tmp/poland_history_batch100_20260812.json`, `.tmp/poland_history_batch200_20260812.json`, `.tmp/poland_history_batch300_20260812.json`, `.tmp/poland_history_batch400_20260812.json`, `.tmp/poland_history_amended_batch420_20260812.json`, `.tmp/poland_history_amended_batch430_20260812.json`, and content-addressed history heads. The current full archive still needs the resulting historical bytes before those residuals can close; it is never a reason to insert nodes. |
| 6. Checkpoints | Attach official consolidated notice HTML/PDF and legal-status date; parse preamble; keep checkpoint comparison outside replay | **Evidence seam and bounded acquisition implemented; reconciliation remains measured.** The archive loader records explicit HTML lane, notice/attachment hashes, target relation, legal-status date, all T/U candidates, and ambiguity/missing residuals. Real DU/2013/1450 → DU/2012/855 attached on explicit T. Preamble parsing retains validated ELI and `Dz. U. ... poz.` publication IDs separately from typed amender relations. The exact preamble/ELI graph join is a conserved report (`scripts/audit_poland_checkpoint_preamble.py`): the pre-batch archive yielded 8,133 candidates, 965 parsed rows (912 target-absent), 42,662 source residuals, and no silent promotion. `compare_poland_checkpoint_structural*` now parses an explicitly supplied checkpoint `/struct` + HTML pair, compares one-way to replay, and emits missing/malformed structure residuals. The new `checkpoint_acquisition.py` planner/executor and `scripts/execute_poland_checkpoint_acquisition.py` derive only exact notice HTML/PDF, `/struct`, and metadata-listed T/U lanes, keep present/attempted/failed/deferred request sets disjoint, persist a content-addressed report, and never grant replay authority. The latest checkpoint index has 8,134 candidates: 1,110 target-present, 3,815 missing legal-status dates, and 3,209 target-absent. Planning all target-present candidates reports 8,665 manifestation requests (8,271 absent and 394 already present); the archive retains 40 `/struct`, 120 HTML, 80 PDF, 39 T, and 35 U manifestations, with 1,931 T/U requests still absent. Batches `checkpoint-batch140-20260812` and `checkpoint-batch160-20260812` each advanced 20 candidates; batch 160 at offset 60 fetched 80/80 attempted requests with 79 deferred by its explicit budget and one budget residual. Its report is archived at `pl://checkpoint-acquisition/checkpoint-batch160-20260812/02002db7c88819c9b0b8fc0077e6968255a02652e26755c46c21c863c4cf545b.json`. Fifty candidate-level `/struct`+HTML pairs are now complete, but a sampled 50-way pilot comparison produced no comparable replay result: source extraction remained blocked by duplicate element ids (`POLAND.PILOT.EXTRACTION_BLOCKED`) or missing official landing/PDF lanes. No checkpoint was promoted to replay. Reports are `.tmp/poland_checkpoint_batch60_20260812.json`, `.tmp/poland_checkpoint_batch80_20260812.json`, `.tmp/poland_checkpoint_batch100_20260812.json`, `.tmp/poland_checkpoint_batch120_20260812.json`, `.tmp/poland_checkpoint_batch140_20260812.json`, `.tmp/poland_checkpoint_batch160_20260812.json`, `.tmp/poland_checkpoint_index_20260812_after_batch160.json`, and content-addressed checkpoint heads. |
| 7. Temporal/effects | Fixed, publication-relative, delayed, retroactive, external/event, EU, savings/expiry, corrections, and Constitutional Tribunal evidence families | **Typed evidence and timeline lowering expanded; procedural applicability execution and EU provision-level lowering remain explicit frontiers.** Fixed/publication/relative day/month parsing, pending external-event conditions, metadata-candidate disagreement findings, versioned drafting-policy selection, typed correction discovery, and TK relation discovery exist. `temporal_effects.py` recognizes retroactive, expiry, temporary-interval, and savings/transition shapes with bounded residuals; `temporal_lowering.py` converts proved ordinary commencement plus explicitly scoped retroactive/expiry/temporary events into core `TemporalEvent` carriers and refuses unwitnessed publication-relative resolution. `savings.py` narrows the typed transition formula into subject/boundary/disposition applicability evidence and keeps non-admitted constructions residual; it does not pretend procedural dimensions are executable. `constitutional_lowering.py` converts dated/scope-limited TK loss-of-force effects into exact-scope core expiry events and now accepts delayed/pending effects only with a matching hash-bound resolution witness; missing or mismatched witnesses remain residual. `eu_relations.py` now closes the evidence-only EU relation census; metadata relations still do not prove provision-level Polish temporal effects. |
| 8. Source-stack adapters | Sejm print identity/process evidence, ISAP unified text, RPL, PPIoP/TK, EU relations | **Evidence waist and bounded fetch/account runner implemented; archive population remains separate.** `source_stack.py` supplies term-local Sejm identities (including compound and letter-suffixed source numbers such as `383-001` and `67-A`), explicit print/process/attachment plans, an explicit offset/limit page planner, immutable byte witnesses, a total print/process JSON parser with conserved malformed-row residuals, exact archive/farchive adapters that preserve missing-byte rows, ISAP/EU evidence carriers, and explicit PPIoP/TK, RPL, and EU request planners that require witnessed locators. Transport/presentation cleanup is now explicit: surrounding whitespace in valid source fields is retained in `raw_payload` and emitted as `POLAND.SOURCE_STACK.PRESENTATION_TRIM` normalization records. Long values now retain a bounded head/tail+SHA-256 witness so a trailing trim cannot erase the only before/after distinction; malformed and whitespace-only values remain residuals. A response header that proves an explicit page is truncated now emits `POLAND.SOURCE_STACK.PAGE_INCOMPLETE` at the account level; the fetched bytes remain available and the next offset must be requested explicitly. `source_stack_acquisition.py` now fetches any explicit request batch with the same 1–8 worker/0.25-second-floor/backoff discipline as ELI, preserves cache/content-length/HTTP/transport residuals, and persists content-addressed source-stack head/manifest rows. `scripts/acquire_poland_source_stack.py` is the operational entry point: it plans bounded Sejm term pages (later pages remain explicit), print lanes, accepts explicit external locators or a typed request manifest, rejects untyped rows before transport, and writes the same account into `data/poland.farchive`. The main archive now contains a complete term-10 page account (2/2 requests, zero transport residuals) and a separate term-11 page-500 account (`source-stack-sejm-term11-page500-20260812`) with 2/2 explicit requests fetched and zero residuals; both term-11 responses explicitly report an empty `[]` result, with process headers reporting `x-total-count: 0` and `content-range: items 0-0/0`. Term 10's exact parser retains 3,202 print rows and 1,627 process rows with zero parser residuals, plus 3 and 44 named presentation normalizations. The production archive still requires deliberate lane-specific population. No lane grants replay authority. |
| 9. False-clean gates | Synthetic + real-corpus + negative + strict-mode + no-leak tests for each meaningful rule | **Expanded first vertical.** The Poland shard passes 323 tests after the exact quoted sentence/word/digit deletion guard and hash-bound auxiliary-PDF selection; parser/lowering/replay witnesses cover full-form paragraph/point insertion, plural-list conservation, parenthesized labels, inflected article targets, payload-boundary target hijack prevention, the historical semicolon payload separator, deletion-payload adjacency/missing witnesses, and auxiliary official-PDF accounting. Coverage also includes the source-witnessed compound content-wrap (including section-child wraps), punctuation→same-target-text sequences, exact-word replacement/insertion/deletion families, terminal append, explicit repeal ranges, pre-marker repeal lists, plural-section repeal lists, exact citation replacement (including quoted citation lists/ranges), same-level target-list replacement, and same-level renumber lanes in addition to the existing acquisition, checkpoint, temporal, source-stack, target-binding, replay, residual-conservation, and no-authority coverage; broader corpus-family canaries remain. |
| 10. Release gate | `./scripts/ci.sh --affected <touched paths>` under the 24 GiB systemd cap; update handoff and residual frontier | **Green for this slice.** Final run `20260813T213955Z-2335326` passed ruff, ty, ownership, boundary 47, Poland 323, and release hygiene. The separate regex gate also passed (65 tests, 1 expected xfail). This is a change gate, not a claim that every legal family is closed. |

## Latest continuation evidence (2026-08-12)

The replay-relevant history lane advanced with `history-amended-batch430-20260812`:
83/100 requests fetched, 14,581 request/resource rows remaining, and 19 typed
residuals (17 fetch, one request-budget, and one max-round). Its report is
`pl://history-closure/history-amended-batch430-20260812/d464d327d3b0521275cf4f2b07fdbb04ece0de91886cb24747754ba613f0984b.json`;
the category-only planner now measures 14,544 requests.

Checkpoint acquisition then advanced offset 60 with
`checkpoint-batch160-20260812`: 20 candidates, 159 planned requests, 80/80
attempted/fetched, 79 deferred by the explicit budget, and one budget
residual. Its report is
`pl://checkpoint-acquisition/checkpoint-batch160-20260812/02002db7c88819c9b0b8fc0077e6968255a02652e26755c46c21c863c4cf545b.json`.
The rebuilt checkpoint index remains 8,134 candidates (1,110 target-present,
3,815 missing legal-status dates, 3,209 target-absent), with no index residuals.

The next checkpoint slice, `checkpoint-batch180-20260812`, advanced candidate
offset 80 with 20 candidates and 158 planned requests; all 80 attempted
requests fetched, 78 remained deferred under the explicit budget, and one
budget residual was emitted. Its report is
`pl://checkpoint-acquisition/checkpoint-batch180-20260812/3e1355f885369812bc580408bae190e17b37ab81c29c4963ad25b00218dbbede.json`.
The rebuilt index remains at 8,134 candidates with 33,355 parsed detail
locators and zero index residuals.

The parser now admits the source-attested two-quoted-payload `wstawia się`
exact replacement while retaining the compound multi-replacement witness as
`POLAND.AST.FAMILY_NOT_ADMITTED`. The latest bounded census snapshot reports
7,981 observations and 45,828 residuals, including 27
`POLAND.AST.TEXT_REPLACE_EXACT_WORDS` observations. The archive changed during
the acquisition batches, so these are named snapshots rather than a direct
counterfactual delta. The focused parser suite is at 21 tests; the affected
gate then passed boundary 47, Poland 173, and release hygiene in run
`20260812T103305Z-892131`; the separate regex gate remained green at 65
passed with one expected xfail.

The archive pilot now preserves `PLStructureParseError` rule ids, paths, and
snippets as blocking pilot residuals. The real
`DU/2013/1450 -> DU/2012/855` repro therefore reports
`POLAND.STRUCT.DUPLICATE_ELEMENT_ID` at
`$[1].children[3].children[0].children[4].id`, rather than a generic pilot
blocker; duplicate source structure remains outside replay.

After the structural residual-preservation test, the final affected gate
passed boundary 47, Poland 174, and release hygiene in run
`20260812T103621Z-973300`; the regex gate remains 65 passed with one expected
xfail.

The source-stack seam also has a complete bounded term-11 page account:
`source-stack-sejm-term11-page500-20260812` fetched both explicit requests
(2/2) with zero transport or parser residuals. Both endpoints returned an
explicit empty `[]`; the process response additionally proved
`x-total-count: 0` and `content-range: items 0-0/0`. Its content-addressed
head is `sha256:e2a2f91481fef1dcc7285993c73db288a3f8f02fef7b8c52eb36a0c9cc474325`
under `pl://source-stack-account/source-stack-sejm-term11-page500-20260812/`.
This is an acquisition observation (`replay_authorized=false`), not evidence
that other pages or source lanes are empty.

A four-lane source-stack smoke account then exercised one explicit request in
each external lane: EU relations, PPIoP/TK, RPL, and ISAP. The account fetched
the first three (3/4) and retained one typed ISAP 404 residual at the initial
locator; the EU endpoint returned HTTP 200 JSON (1,269 bytes), the PPIoP/TK
endpoint returned HTTP 200 evidence HTML (466 bytes), and the RPL endpoint
returned HTTP 200 HTML (15,959 bytes). A corrected witnessed ISAP locator,
`https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20200001280`, was then
fetched in the complete account `source-stack-isap-smoke-20260812` (1/1,
zero transport residuals, head
`sha256:733012abd0e4adba755a3df41f7168c47ed28184cd0f54a0b0de2f7dca23c017`).
Its 6,183-byte response advertises HTML rather than the requested PDF, so it
remains keeper-comparison evidence only; content-role validation is an owned
follow-up, not a silent acceptance as unified text.

The source-stack regression suite remains green at 18 tests after these
acquisition observations; no source lane is replay-authorized by the smoke
accounts.

The next bounded history continuation, `history-amended-batch440-20260812`,
fetched 98/100 requests, discovered 17 publication details, retained 14,505
request/resource rows, and emitted two not-found fetch residuals plus the
named budget/max-round residuals. Its report is
`pl://history-closure/history-amended-batch440-20260812/22626b583cbb117f6fe744ef93ea8d1a36ecf793db1b6c881bafa8faa7c4518b.json`;
the category-only planner now measures 14,454 requests.

### Continuation delta after batch 440

The official-journal corroboration lane added three bounded accounts: the
10-publication retry account `official-pdf-batch10-retry-20260812`, the
50-publication account `official-pdf-batch50-20260812`, and the follow-up
50-publication account `official-pdf-batch50b-20260812`, followed by the
reusable bounded runner account `official-pdf-batch50c-20260812`. The last
account
fetched 50 exact publication PDFs and persisted head
`pl://source-account/official-pdf-batch50b-20260812/head/sha256:6cc0a1eb4fed55bd3b2fc5612cc47d4791f12dc2a421de55293fc98dcddc7882.json`;
its 50 nonblocking out-of-scope PDF-link rows are retained in
`.tmp/poland_official_pdf_batch50b_20260812.json`. The source-complete
benchmark population is therefore measured against 160 newly corroborated
publication PDFs across these continuation batches, not against an assumed
complete crawl.

The bounded replay qualification report
`.tmp/poland_replay_benchmark_after_pdf160_20260812.json` selects 576 closed
ELI manifestation pairs (567 unique sources). It reports 24 strict compiled
pairs, 69 strict replay steps, zero strict replay residuals, and zero strict
operation rejection rate. The aggregate accounting surface remains 416
operation steps with 236 replay residuals (0.5673) because 452 pairs are
partial or historical-chain incomplete; this aggregate rate must not be
mistaken for a defect rate of the admitted subset. The only previous
unhandled benchmark row, `DU/2013/797 -> DU/2013/119`, exposed a strict-prefix
scope join bug. `_scoped_target` now compares the typed scope as a prefix
without requiring equal cardinality; the real section/point/letter witness is
covered by parser tests and now compiles/applies one operation cleanly.

The next category-restricted history account,
`history-amended-batch460-20260812`, fetched 89/100 requests, retained 14,428
request/resource rows, and emitted 13 typed residuals. Its content-addressed
head is
`pl://history-closure/history-amended-batch460-20260812/7e82b7ff8ff8c858c0636cc65efbbf9f0c47bba6e082742e5c40ae1d8a99f290.json`;
the refreshed `Akty zmienione` planner measures 14,382 requests. The relation
audit after that batch parses 33,372 detail locators and 160,162 relation rows
with zero audit residuals; target-absent and asymmetric dispositions remain
typed in `.tmp/poland_relation_audit_after_batch460_20260812.json`.

The next history continuation, `history-amended-batch480-20260812`, fetched
90/100 requests, retained its typed fetch/resource receipts, and emitted 12
residuals. Its content-addressed head is
`pl://history-closure/history-amended-batch480-20260812/e0ac6db5e870a209d45e7cf4a5065cbd13231a5b632ac8b2cd996ec81ab70757.json`;
the refreshed category-only planner measures 14,310 requests. The relation
audit now parses 33,389 detail locators and 160,670 relation rows with zero
audit residuals; target-absent and asymmetric rows remain evidence rather than
history authority in `.tmp/poland_relation_audit_after_batch480_20260812.json`.

The reusable official-PDF runner then added the bounded
`official-pdf-batch50d-20260812` account: 50 exact publication PDFs, head
`pl://source-account/official-pdf-batch50d-20260812/head/sha256:9fd8baf5a3439bb328b806442f5cfe5229fa7b885c3fd56633ec8daf15e64de6.json`,
and 50 deterministic nonblocking out-of-scope link residuals. The
read-only benchmark `.tmp/poland_replay_benchmark_after_pdf210_20260812.json`
now selects 579 closed pairs (570 unique sources), of which 28 strict pairs
compile and replay 77 steps with zero strict replay residuals and zero strict
operation rejection rate. The aggregate accounting surface is 592 operation
steps with 360 replay residuals across 451 partial and 100 blocked rows; it is
not a defect rate for the strict admitted subset.

Checkpoint acquisition also advanced the measured target-present prefix with
`checkpoint-batch200-20260812` (candidate offset 100, 20 candidates). All 80
planned requests fetched with zero failures, deferred requests, and residuals;
the content-addressed account head is
`pl://checkpoint-acquisition/checkpoint-batch200-20260812/5195658c1df3f2c1c537cf69072f14c0f0551bec59e19f2e5199013faa164009.json`.
The rebuilt index is residual-free with 8,135 candidates: 1,197 pending
preamble, 3,816 missing legal-status dates, and 3,122 target-absent. The
checkpoint bytes remain comparison evidence only; no checkpoint was promoted
to replay authority.

The following checkpoint slice, `checkpoint-batch220-20260812` (offset 120,
20 candidates), fetched all 80 attempted requests with no transport failures;
78 further requests remain explicitly deferred under the 80-request budget and
one typed residual is retained. Its head is
`pl://checkpoint-acquisition/checkpoint-batch220-20260812/21f84ca5cb4353fa723774e48540a161cb436bb8e6be75a61d2c6eac3eec77ef.json`.
The candidate prefix is therefore not yet closed; the deferred request set is
the next bounded continuation rather than an implicit omission.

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
benchmark `.tmp/poland_replay_benchmark_after_pdf310_20260812.json` still
selects 597 closed pairs (586 unique sources), now with 45 strict compiled
pairs and 133 strict replay steps at zero strict replay residuals and zero
strict operation rejection rate. Aggregate accounting is 940 steps with 585
replay residuals over 448 partial and 104 blocked rows; the strict subset
remains the only qualification metric.

History continuation `history-amended-batch510-20260812` fetched 94/100
requests and emitted 8 typed residuals; head
`pl://history-closure/history-amended-batch510-20260812/17ea06e897e858eb7493c44038ca7640722335f0e4fc9a856fff0c696c9431d9.json`.
The category-only planner remains at 14,280 requests across 2,380 source
records (six explicitly typed manifestation requests per record), so this
slice added receipts but did not reduce the frontier. That is an acquisition
accounting result, not a reason to infer missing history.

The official-PDF lane added `official-pdf-batch50g-20260812`: 50 exact PDFs,
head
`pl://source-account/official-pdf-batch50g-20260812/head/sha256:deb39958428f729e9c6ef803997885e48da4379cd02668f67de7735e8343fa06.json`,
and 50 deterministic nonblocking out-of-scope link residuals. The refreshed
benchmark `.tmp/poland_replay_benchmark_after_pdf360_20260812.json` selects
605 closed pairs (589 unique sources), with 54 strict compiled pairs and 167
strict replay steps at zero strict replay residuals and zero strict operation
rejection rate. Aggregate accounting is 1,107 steps with 678 replay residuals
over 447 partial and 104 blocked rows; 230 official-PDF and 140 lowering
residual rows remain explicitly owned.

The parser/lowering seam gained one deliberately narrow real-corpus family:
`POLAND.AST.TEXT_DELETE_EXACT_WORDS_LIST` recognizes only a typed,
source-enumerated `skreśla się wyrazy „X” oraz „Y”` (or `i`) list, lowers each
quoted word to its own exact-cardinality `TEXT_PATCH`, and replays the grouped
edits in source order. The archived `DU/1997/152` clause is the real witness;
sentence payloads and mixed prose remain `POLAND.AST.FAMILY_NOT_ADMITTED`.
Parser, lowering, and shared-replay tests cover positive, negative, strict,
grouping, and no-silent-drop behavior (42 focused tests pass). The broad
benchmark did not change its strict population because this historical source
is not in the currently source-complete target-edge subset; that is coverage
evidence, not a reason to widen target selection.

Checkpoint slice `checkpoint-batch240-20260812` (offset 140, 20 candidates)
fetched 80/80 attempted requests with no failures; 79 requests were deferred
under the explicit budget and one typed residual was retained. Its head is
`pl://checkpoint-acquisition/checkpoint-batch240-20260812/92d10af561e32a6da062182d8b127fd70f1d697b2a6f09c8d914c93d5278449d.json`.
The paired continuation `checkpoint-batch240b-20260812` fetched the remaining
79 requests with zero failures, deferred requests, and residuals; head
`pl://checkpoint-acquisition/checkpoint-batch240b-20260812/627b7c10224b1619c3876f70d336a544747379a4b73212d1512b0da7aecaef5c.json`.
The rebuilt index remains residual-free at 8,135 candidates (1,197 pending
preamble, 3,816 missing legal-status dates, 3,122 target-absent).

An archive probe confirmed a source-backed sequential chain for
`DU/2013/119`: `DU/2013/797` then `DU/2013/1357` each compile and apply one
after the other over the original target IR (1 and 3 operations respectively).
This remains a qualification observation, not a timeline claim. A broad
chain census was stopped after repeated archive-index latency; no chain
membership or ordering is inferred from an incomplete scan. The next chain
seam must use one indexed archive pass and emit typed date-tie/missing-source
residuals before any state advancement.

The next serialized slice, `history-amended-batch500-20260812`, fetched 94/100
requests and emitted 8 typed residuals. Its head is
`pl://history-closure/history-amended-batch500-20260812/61adac083ef03838ed10cb68520906018165409356abb607c0f340db5d423ff1.json`;
the category-only planner now measures 14,280 requests. The relation audit
parses 33,406 detail locators and 163,451 relation rows with zero audit
residuals. The official-PDF runner added 50 exact PDFs in
`official-pdf-batch50e-20260812` (head
`pl://source-account/official-pdf-batch50e-20260812/head/sha256:6f9080de9d461bb68b8a063201a51b9398aa3b3924ed3a4e0b64ac7c3a73a637.json`)
with 50 deterministic nonblocking out-of-scope link residuals.

The refreshed benchmark `.tmp/poland_replay_benchmark_after_pdf260_20260812.json`
selects 597 closed pairs (586 unique sources): 37 strict compiled pairs,
112 strict replay steps, zero strict replay residuals, and zero strict
operation rejection rate. Aggregate accounting is 723 steps with 440 replay
residuals over 456 partial and 104 blocked rows; the aggregate remains a
source/history coverage account, not an admitted-subset defect rate.

The reusable runner is `scripts/acquire_poland_official_pdfs.py`; its focused
selection/account tests pass, and it defaults to one worker after the earlier
archive concurrency race. The Poland shard now passes 186 tests. The affected
release gate is green for the continuation documentation/shard slice as
`20260812T134924Z-1834262` (boundary 47, tools/release 402 passed with one
expected skip, release hygiene green); the preceding full Poland slice gate
passed 186 Poland tests. The latest documentation gate is also green as
`20260812T141118Z-1943328` (boundary 47, tools/release 402 passed with one
expected skip, release hygiene green).

## Ordered next-work queue

The blueprint and this tracker are sufficient for the current implementation
horizon.  Work should continue in this order; each item is a bounded seam with
its own source witness and gate, not a license to widen replay by inference:

1. **Close the archive-backed history chain (Stage 5):** continue with
   explicitly bounded, category-specific rounds. Broad batch 400 expanded the
   all-category account to 98,682 requests, while the replay-relevant
   `Akty zmienione` lane is 14,382 after batch 460. Do not turn either
   account into an unbounded background crawl; select the next batch only after
   reviewing its relation/resource receipts, then re-run the pilot and account
   for every remaining absent-source residual.
2. **Reconcile checkpoint manifestations (Stage 6):** continue the bounded
   planner/executor over the measured target-present candidates, then compare
   only archived `/struct` + HTML pairs whose source extraction is complete;
   keep duplicate-id, missing landing/PDF, PDF-only, and ambiguous T/U rows
   outside replay with their receipts.
3. **Populate source-stack lanes (Stage 8):** run deliberate Sejm/ISAP/RPL/
   PPIoP/TK/EU batches into the farchive, preserving rate-limit, content-role,
   and missing-byte accounts; the four-lane smoke is transport evidence only,
   and production population is separate from parser authority.
4. **Widen typed effects (Stage 7):** address procedural savings dimensions
   and EU provision-level effects only when core execution dimensions and exact
   scope are witnessed; otherwise add residual classes and corpus canaries.
5. **Widen the parser from census witnesses (Stage 4):** add the next Polish
   construction family (including any one-marker list/table family) only with
   a canonical recognizer, typed carrier, negative/strict/no-leak tests, and a
   real source witness.

The queue can be reordered only when a new source authority, typed waist, or
blocking acquisition fact makes the dependency change explicit in this file.

## Current v1 boundary

The first executable slice intentionally covers DU/central acts and
regulations from the available archive, with typed `replace`, `insert`,
`repeal`, exact-text patches, straight renumbering, fixed/relative
commencement, and exact numeric range/list replacement where the source parser
proves a complete ordered enumeration.  A range/list without that complete
enumeration remains a typed residual and is never narrowed to the first or last
target. Tables/forms, broad cross-act placement, external triggers, global
inflection, savings/exception families, and other unsupported constructions
remain named residuals until a source witness and parser/lowering rule are
added.

## Evidence path for the next implementer

For one publication pair, start with the immutable archive account and detail
locators, inspect structure/HTML/PDF manifestations, verify the ELI relation
and article-to-target mapping, inspect `PLAmendmentExtractionReport`, then
inspect parser/lowering residuals and replay receipts.  A checkpoint is a
comparison witness only: it must never repair or overwrite replay state.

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

### Parser continuation: `uchyla się wyrazy` exact deletion

The next census-backed parser family admits the Polish table/list idiom
`uchyla się wyrazy „X”` as an exact typed `DELETE_TEXT` operation.  It is
handled by the existing exact-word deletion carrier before the generic
whole-unit repeal marker, so the quoted payload cannot be promoted to a
repeal or disappear.  The synthetic article witness and the real
`DU/2012/1389` clause are covered; the latter has no containing legal target
and therefore remains the named
`POLAND.AST.TEXT_DELETE_TARGET_MISSING` residual.  A mixed sentence payload is
still `POLAND.AST.FAMILY_NOT_ADMITTED`.  Lowering and strict replay tests prove
that the admitted variant uses the ordinary cardinality-checked text-patch
seam.  The benchmark
`.tmp/poland_replay_benchmark_after_uchyla_20260812.json` records 610 closed
pairs (593 unique sources), 89 strict compiled pairs, 289 strict replay steps,
and zero strict replay residuals/rejections.  Aggregate accounting is 1,811
steps with 967 replay residuals (0.533959); this remains a broad coverage
frontier, not a source-complete error rate.  The PDF lane stays closed; the
next work is bounded history/checkpoint acquisition and the remaining typed
lowering/replay/structural residual families.

### Parser and acquisition continuation after history batch 550

The target recognizer now rejects a false lexical marker inside Polish
`ustawie`/other inflected words by requiring a letter boundary after `art`,
`ust`, `pkt`, `ppkt`, and `lit`.  Source-heading disambiguation also accepts a
proven `§ N` paragraph heading, not only `Art. N`; the nested regulation target
remains typed and no raw-text fallback is introduced.  Parser tests are green
(34), and the real-shaped `DU/2011/676` article witness plus a regulation `§`
heading witness are pinned.

The bounded `history-amended-batch540-20260812` and
`history-amended-batch550-20260812` accounts fetched 89 and 94 requests,
respectively, retaining typed residuals and leaving category-only planner
accounts at 14,250 and 14,262 requests with zero planner residuals.  Relation
audits after those batches parse 33,476/33,493 detail locators and retain all
reciprocal, asymmetric, target-absent, and unpaired rows without audit
residuals.  Checkpoint slices `checkpoint-batch300`/`300b` and
`checkpoint-batch320`/`320b` completed their selected 20-candidate prefixes;
the latest residual-free index has 8,137 candidates, 1,228 pending preambles,
3,818 missing status dates, and 3,091 target-absent rows.

The newly exposed official-PDF rows were then fetched by
`official-pdf-batch50n-20260812` (3 exact PDFs) and
`official-pdf-batch50o-20260812` (5 exact PDFs).  The current benchmark
`.tmp/poland_replay_benchmark_after_pdf601_20260812.json` selects 626 closed
pairs (601 unique sources), with 101 strict compiled pairs and 304 strict
replay steps at zero strict residuals/rejections.  Aggregate accounting is
1,817 steps with 961 replay residuals (0.528894); the broad rate remains a
coverage frontier, not a completion claim.

The non-ELI Sejm source-stack lane was expanded with complete term-index
accounts for terms 1--11.  Terms 6--10 have populated print/process pages;
terms 1--5 and term 11 explicitly report empty print/process sides where the
API does so.  Each account is content-addressed, rate-limited, and
`replay_authorized=false`; PPIoP/TK, RPL, ISAP, and EU lanes remain blocked at
the explicit-locator/source-witness boundary after their smoke accounts.

The target-boundary/parser continuation is gated by
`20260812T154826Z-2431983`: ruff, typing, ownership, boundary 47, Poland 198,
and release hygiene are green.

### Structural source-heading continuation and acquisition round 570/360

The parser now carries the ELI leaf's structural heading through
`PLSourceClause.source_heading`.  A paragraph leaf nested under an enclosing
article therefore preserves its `§ N` source heading separately from the
article context; the parser skips that heading only when the typed structural
witness agrees, and otherwise retains `POLAND.AST.TARGET_CHAIN_AMBIGUOUS`.
The synthetic paragraph witness and the real-shaped `DU/1966/151` clause pin
this boundary.  The focused parser/lowering/replay/archival suite passes 64
tests and the full Poland shard passes 200; ruff, typing, and the regex gate
(65 passed, one expected xfail) are green.

History account `history-amended-batch570-20260812` fetched 90 requests and
retained 12 typed fetch/budget/max-round residuals.  The category-only plan
now accounts 24,733 rows and 14,394 requests with zero planner residuals; the
relation audit parses 33,527 detail locators and 170,926 relation rows with
zero audit residuals.  Checkpoint slices `checkpoint-batch340`/`340b` and
`checkpoint-batch360`/`360b` completed their 20-candidate prefixes (158
planned requests each in the first slices, all deferred continuations fetched
with zero failures); the residual-free checkpoint index remains 8,137
candidates with 1,228 pending preambles, 3,818 missing legal-status dates,
and 3,091 target-absent rows.

The newly exposed official-PDF rows were closed by
`official-pdf-batch50p` (four exact PDFs), `official-pdf-batch50r` (one exact
PDF), and empty-selection receipt `official-pdf-batch50q`/`50s`; no PDF lane
residual remains in the final benchmark.

The final read-only qualification snapshot is
`.tmp/poland_replay_benchmark_final_20260812.json`: 637 closed pairs (606
unique sources), 183 strict-clean compiled pairs, 386 strict replay steps,
zero strict replay residuals/rejections, and 341 partial plus 113 blocked
rows in the broad account.  Aggregate accounting is 1,926 operation steps,
987 replay residuals (0.512461), and 290 lowering residuals.  The remaining
lowering frontier is typed: annex/external-payload replacements, untyped
form/position insertions, mixed punctuation-plus-insert sentences, and four
non-monotone target chains.  None is promoted by this snapshot; the benchmark
remains evidence with `replay_authorized=false`.

The structural-heading continuation and documentation are gated by
`20260812T162832Z-2617074`: ruff, typing, ownership, boundary 47, Poland 200,
and release hygiene are green.

### Target-binding continuation: unique live structural context (2026-08-12)

The largest measured replay family is now handled by a phase-local, typed
target-binding seam.  `bind_poland_operation_targets(...)` runs after Polish
lowering and before dry-run/replay.  It keeps exact addresses unchanged; when
an explicit target/anchor/destination chain is absent as a root-relative path,
it recovers only a single full IR path whose `(kind, label)` suffix is an exact
match.  The recovery emits `POLAND.TARGET.LIVE_UNIQUE_CONTEXT` with original,
selected, and candidate addresses.  Multiple candidates emit
`POLAND.TARGET.LIVE_CONTEXT_AMBIGUOUS` and leave the operation untouched;
absence remains `POLAND.TARGET.EXACT_ABSENT`.  Insertions bind only their
existing parent/anchor context and keep the inserted slot vacant.  Binding
findings and residuals are serialized in the archive pilot; replay itself does
not reinterpret Polish prose or perform a late fallback.

Synthetic unique, ambiguous, and contextual-insert witnesses plus the real
`DU/2011/676 → DU/1996/350` target chain cover the seam.  The Poland shard now
passes 204 tests; ruff and typing are green.  The refreshed read-only benchmark
`.tmp/poland_replay_benchmark_binding_20260812.json` still selects 637 closed
pairs (606 unique sources), but raises the strict-clean subset to 250 pairs /
656 replay steps at zero strict replay residuals and lowers the broad account
to 347 replay residuals (0.180166) and 274 partial rows; 113 rows remain
blocked.  Aggregate operation accounting is unchanged at 1,926 operations,
with 1,578 applied.  The broad error rate is not a completion claim: 106
typed target-binding residual rows, lowering residuals, and historical/source
frontiers remain.  The benchmark remains evidence with
`replay_authorized=false`.

The next bounded history account, `history-amended-batch710-20260813`,
fetched 95 requests with seven typed residuals.  Its planner accounts 25,035
rows / 14,118 requests with zero planner residuals; the relation audit
accounts 33,746 parsed detail locators / 180,239 relation rows with zero audit
residuals (`reciprocal=28,708`, `reciprocal_missing=7,230`,
`target_absent_from_archive=88,864`, `unpaired_category=55,437`).  The
following `official-pdf-batch50n-20260813` fetched five exact PDFs with five
typed residuals and admitted `DU/2014/1778 -> DU/2013/1247` as one additional
strict-clean pair.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_history710_pdf50n_20260813.json`: 734
candidate pairs / 649 unique sources; 262 strict-clean pairs / 747 strict
replay steps with zero strict residuals and zero operation rejections; 349
partial and 123 blocked rows; 2,101 operations / 1,672 applied; 256 lowering
residuals; and 428 replay residuals (`0.203713`; operation rejection
`0.204188`).  This is a qualification-account expansion, not a replay
authorization change: `replay_authorized=false` remains invariant.

The bounded history continuation `history-amended-batch720-20260813` fetched
99 requests with three typed residuals.  Its planner accounts 25,101 rows /
14,184 requests with zero planner residuals; the relation audit accounts
33,763 parsed detail locators / 182,286 relation rows with zero audit
residuals (`reciprocal=29,120`, `reciprocal_missing=7,244`,
`target_absent_from_archive=89,537`, `unpaired_category=56,385`).  The exact
PDF closure `official-pdf-batch50o-20260813` fetched eight PDFs with eight
typed residuals and admitted `DU/1980/6 -> DU/1974/230` plus
`DU/1982/124 -> DU/1969/96`.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_history720_pdf50o_20260813.json`: 753
candidate pairs / 657 unique sources; 264 strict-clean pairs / 749 strict
replay steps with zero strict residuals and zero operation rejections; 364
partial and 125 blocked rows; 2,110 operations / 1,675 applied; 259 lowering
residuals; and 434 replay residuals (`0.205687`; operation rejection
`0.206161`).  The report remains evidence only (`replay_authorized=false`).

The binding continuation is gated by
`20260812T165019Z-2706026`: ruff, typing, ownership, boundary 47, Poland 204,
release hygiene, and the affected shard all pass.

### Compound punctuation/insertion continuation and bounded acquisition (2026-08-12)

The parser/lowering waist now admits one narrowly witnessed compound family:
`kropkę/średnik/przecinek zastępuje się ... i dodaje się <same-level unit>`.
`PLCompoundOperation` preserves the ordered punctuation text patch and sibling
insertion as typed steps under `PLInstructionKind.COMPOUND_SEQUENCE`; lowering
expands those steps into ordinary canonical operations with one source group.
The recognizer requires one unquoted punctuation pair, one unquoted insertion
marker, a monotone containing target chain, one same-level inserted target, and
one quoted payload.  Other compound clauses, including annex/form/table
payloads and multi-target text changes, remain typed residuals.  Synthetic
positive/negative tests and the real-shaped `DU/2013/1451` witness cover the
family; replay uses only the lowered steps and does not rescan prose.

The read-only benchmark
`.tmp/poland_replay_benchmark_compound_sequence_20260812.json` selects 643
closed pairs (610 unique sources), with 259 strict-clean compiled pairs and
737 strict replay steps at zero strict residuals/rejections.  The broad account
now has 269 partial and 115 blocked rows, 271 lowering residuals, 1,964
operation steps, 1,606 applied operations, and 357 replay residuals (0.181772;
operation rejection 0.182281).  The aggregate residual rate is not a
completion claim: newly admitted compound steps expose source-history absence
and non-unique text selectors as replay residuals instead of hiding them in one
parser row.  No benchmark or binding finding grants replay authority.

Bounded acquisition also advanced without launching an unbounded crawl:
`history-amended-batch580-20260812` fetched 80 requests and retained 14,417
remaining requests with 12 typed fetch/budget residuals; the category planner
accounts 24,753 rows and 14,382 requests, while the relation audit accounts
33,542 parsed detail locators and 171,849 relation rows with zero audit
residuals.  Checkpoint slices `checkpoint-batch380`/`380b` completed their
20-candidate prefix (158 planned requests; all deferred continuations fetched
with zero failures); the residual-free index has 8,137 candidates, including
1,228 pending preambles, 3,818 missing legal-status dates, and 3,091
target-absent rows.  Official-PDF `50t`/`50u` supplied four fetched
out-of-scope-link observations followed by an empty selector receipt; no PDF
selector row is silently treated as a source fact.

The affected gate is green as `20260812T172119Z-2830702`: ruff, typing,
ownership, boundary 47, Poland 210, and release hygiene pass.  The regex gate
also remains green (65 passed, one expected xfail).

### Position insertions and anchor-safety continuation (2026-08-12)

The census-backed `poz. N` family is now admitted only as a frontend-local
`PLTargetKind.POSITION`.  In the real `DU/2013/590 → DU/2013/39` witness those
positions are labelled `SUBSECTION` nodes in the target IR, so the target and
anchor bind to that exact kind; ordinary citation scanning still skips
`poz.` unless the surrounding `po`/`się` insertion grammar proves the role.
The nearby table wording `po pozycji dotyczącej ...` remains
`POLAND.AST.INSERT_TARGET_MISSING`.  No replacement/range meaning is inferred
from the position label.

Replay now also rejects an insert whose declared contextual anchor is absent
(`POLAND.REPLAY.INSERT_ANCHOR_ABSENT`) instead of falling back to a root-level
insert.  This closes a mutation-boundary hole exposed by the real position
clause: the typed operation remains conserved and blocking, while unrelated
root state is left unchanged.  The safety test is strict-mode and asserts the
named residual.

The refreshed read-only benchmark
`.tmp/poland_replay_benchmark_position_anchor_safe_20260812.json` selects 643
closed pairs (610 unique sources).  It has 258 strict-clean compiled pairs and
730 strict replay steps at zero strict replay residuals/rejections.  The broad
account is 270 partial and 115 blocked rows, 243 lowering residuals, 1,991
operation steps, 1,583 applied operations, and 407 replay residuals (0.204420;
operation rejection 0.204922).  The increase from the preceding position
snapshot is the expected accounting of previously unsafe root-fallback
attempts; no benchmark output grants replay authority.  Remaining residuals
are typed historical/source-chain absence, target binding, annex/form/table
payloads, and other unadmitted grammar families.

The full Poland shard passes 214 tests after this continuation.  The affected
gate is green as `20260812T174032Z-2919702` (ruff, typing, ownership, boundary
47, Poland 214, and release hygiene); the separate regex gate remains 65
passed with one expected xfail.  This closes the implementation slice, not the
Poland frontend: historical target absence, checkpoint/source-stack locator
frontiers, and unadmitted legal-language families remain typed blockers.

### Position part-context continuation (2026-08-12)

The real target structure showed why the first position lane remained
blocked: `DU/2013/39` publishes `§ 1` in one ELI `part` and its numbered
`poz.` list in a sibling `part`.  The parser now emits the typed rule
`POLAND.AST.INSERT_POSITION`; target binding may use that rule only to match a
single exact-label, root-level `subsection` anchor in the flattened IR.  The
recovery is named `POLAND.TARGET.POSITION_PART_CONTEXT`; multiple root
candidates remain `POLAND.TARGET.POSITION_PART_CONTEXT_AMBIGUOUS`, and an
ordinary `POLAND.AST.INSERT_UNIT` operation cannot enter this lane.  The
inserted slot remains vacant until the bound anchor is proven, and replay then
uses the ordinary sorted root insertion.  No raw text, label-only fallback, or
other target family is widened.

The archive pilot now closes the real position witnesses
`DU/2013/590 → DU/2013/39` (eight inserts) and
`DU/2014/641 → DU/2013/39`; synthetic positive/negative binding tests and an
archive-shaped sibling-part fixture cover the production path.  The refreshed
read-only benchmark
`.tmp/poland_replay_benchmark_position_part_20260812.json` selects 643 closed
pairs (610 unique sources), with 260 strict-clean compiled pairs and 745 strict
replay steps at zero strict replay residuals/rejections.  The broad account is
268 partial and 115 blocked rows, 243 lowering residuals, 1,991 operation
steps, 1,599 applied operations, and 391 replay residuals (0.196384; operation
rejection 0.196886).  Target-binding residual rows fall to 105 and replay
residual rows to 122; all remaining gaps stay typed and
`replay_authorized=false`.

The full Poland shard now passes 217 tests.  The affected gate is green as
`20260812T175600Z-2987728` (ruff, typing, ownership, boundary 47, Poland 217,
and release hygiene), and the separate regex gate remains 65 passed with one
expected xfail.  This closes the typed position seam; the
historical/source-chain, checkpoint/source-stack, annex/form/table, and
unadmitted grammar frontiers remain explicit blockers.

### Repeal-list conservation and sequence anchor continuation (2026-08-12)

The real `DU/2015/1928` clause `uchyla się art. 136 i art. 137` exposed a
conservation hole: the singular repeal carrier retained only the final target.
The parser now emits the named residual
`POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED` with both source labels preserved;
no repeal is lowered until a canonical repeal-list carrier exists.

Replay now admits one narrower, typed sequence recovery:
`POLAND.REPLAY.INSERT_AFTER_REPEALED_ANCHOR`.  It fires only when the exact
anchor path was successfully repealed earlier in the same canonical operation
stream and the insertion has the same declared parent (or carries that parent
only on its typed anchor).  The recovery contextualizes the vacant target and
enters the ordinary sorted-insert seam; historical absence, failed prior
operations, and cross-parent anchors remain blocking.  The strict synthetic
regression and real rows `DU/2011/676`, `DU/2014/1962`, `DU/2014/950`, and
`DU/2016/1302` cover the production path.

Benchmark `.tmp/poland_replay_benchmark_repeal_anchor_20260812.json` retains
643 closed pairs / 610 sources: 262 strict-clean pairs and 757 strict replay
steps at zero strict residuals and rejections.  Broad accounting is 266
partial and 115 blocked rows, 2,003 operations, 1,611 applied operations,
238 lowering residuals, and 391 replay residuals (0.195207; operation
rejection 0.195706).  The account remains evidence with
`replay_authorized=false`; annex/form/table payloads, historical/source-chain
absence, binding ambiguity, and unadmitted grammar families remain blockers.

The affected gate for this continuation is green as
`20260812T182924Z-3141314`: ruff, typing, ownership, boundary 47, Poland 221,
and release hygiene all pass.  The separate regex gate remains 65 passed with
one expected xfail.

### Acquisition closure repair and source-complete benchmark (2026-08-12)

The bounded `Akty zmienione` history lane advanced with
`history-amended-batch590-20260812`: 90 requests fetched in one round, 14,599
request/resource rows remain, and 12 fetch/budget/max-round residuals are
retained.  Its category planner now accounts 24,822 rows and 14,556 requests
with zero planner residuals; the relation audit accounts 33,559 parsed detail
locators and 172,971 relation rows with zero audit residuals.

Checkpoint accounting exposed a label/offset gap: the artifact named
`checkpoint-batch380` covered the offset-400 slice.  The missing target-present
prefixes at offsets 280, 300, 320, 340, 360, and 380 were therefore acquired as
explicit repair slices, each with a bounded first pass and a continuation.  In
total they fetched 948 requests with zero failures and zero residuals after
continuation; their content-addressed reports are the paired
`.tmp/poland_checkpoint_batch{280,300,320,340,360,380}_repair[_b]_20260812.json`
artifacts.  The offset-400 report is retained as
`.tmp/poland_checkpoint_batch400_20260812.json` and was already complete with
no missing requests.  The rebuilt index
`.tmp/poland_checkpoint_index_20260812_after_repairs.json` remains residual-free
at 8,137 candidates: 1,228 pending preambles, 3,818 missing legal-status dates,
and 3,091 target-absent rows.  Manifestation bytes remain evidence-only; no
checkpoint is promoted to replay.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_history590_checkpoint_repairs_20260812.json`
selects 645 closed pairs (612 unique sources), with 262 strict-clean compiled
pairs and 757 strict replay steps at zero strict replay residuals/rejections.
The broad account is 267 partial and 116 blocked rows, 2,003 operations,
1,611 applied operations, 238 lowering residuals, and 391 replay residuals
(0.195207; operation rejection 0.195706).  The two newly selected pairs add
only typed source-admission/official-PDF blockers; the compiled and replay
figures are unchanged.  The benchmark remains `replay_authorized=false` and
does not establish completion: historical/source-chain absence,
annex/form/table payloads, target binding, and unadmitted grammar families are
still explicit frontiers.

### Source-complete repeal-list carrier (2026-08-12)

The source-explicit same-level formula `uchyla się art. 136 i art. 137` now
has one typed `PLTargetListMember` per target under
`PLInstructionKind.REPEAL_LIST` (`POLAND.AST.REPEAL_TARGET_LIST`).  Lowering
projects those members into ordered singular repeal operations in one group;
replay therefore consumes two independently bounded targets and cannot lose a
sibling.  The recognizer admits only a complete same-level token stream joined
by the explicit Polish conjunctions `i`/`oraz`.  Mixed-level chains, commas
without a proved conjunction, trailing unproved targets, and malformed members
remain `POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED`; no singular fallback is
allowed to drop a target.

The real `DU/2015/1928` witness now compiles seven operations and applies all
seven with no replay residual.  The real mixed-chain `DU/1950/46` witness and
synthetic comma/malformed negatives remain conserved residuals.  The focused
parser/lowering/replay tests pass 79 and the full Poland shard passes 225;
strict replay and no-authority assertions cover the new carrier.

The qualification benchmark
`.tmp/poland_replay_benchmark_repeal_list_20260812.json` selects 645 closed
pairs / 612 unique sources, with 261 strict-clean compiled pairs and 756 strict
replay steps at zero strict replay residuals/rejections.  Broad accounting is
268 partial and 116 blocked rows, 1,998 operations, 1,613 applied operations,
245 lowering residuals, and 384 replay residuals (0.192192; operation rejection
0.192693).  The operation/replay counts decrease versus the prior snapshot
because previously admitted mixed repeal prose is now conservatively retained
as typed lowering residuals; this is an accounting correction, not an oracle
optimization.  `replay_authorized=false` remains invariant.

The affected gate is green as `20260812T190218Z-3303776` (ruff, typing,
ownership, boundary 47, Poland 225, and release hygiene); the separate regex
gate remains 65 passed with one expected xfail.

### Bounded history-600 and checkpoint-preamble audit (2026-08-12)

The next replay-relevant history round,
`history-amended-batch600-20260812`, fetched 92 requests, retained 14,535
request/resource rows, and emitted 10 typed fetch/budget/max-round residuals.
The category planner is now 24,837 rows / 14,490 requests with zero planner
residuals; the relation audit is 33,576 parsed detail locators / 174,010
relation rows with zero audit residuals.  Re-running the replay benchmark after
this round selected the same 645 pairs and produced the same qualification
figures as the repeal-list snapshot, so the newly fetched history did not yet
close a replayable source gap.

The post-repair checkpoint-preamble account
`.tmp/poland_checkpoint_preamble_after_repairs_20260812.json` is conserved but
not promotable: 33,576 metadata rows and 8,137 checkpoint candidates yielded
1,861 parsed rows and 40,143 residuals, distributed as one exact join, 511
explicit preamble/ELI disagreements, 16 ELI amenders absent from preambles,
three preamble IDs absent from the ELI graph, and 1,330 target-absent source
accounts.  This closes the audit lane as a measured source/metadata frontier;
checkpoint text remains comparison evidence and never repairs replay state.

### Typed publication-citation boundary (2026-08-12)

The archived `DU/1921/447 -> DU/1920/494` clause exposed a target-scope
recognizer error: the old publication citation `Dz. Ust. Rz. P.` was scanned as
the nested target `ust. rz` after the real `Art. 9` target.  The parser now has
one bounded publication-citation recognizer and carries the typed
`PLTargetCitationBoundary` witness under the named rule
`POLAND.AST.TARGET_CITATION_BOUNDARY`.  Only target-like `Ust.` tokens inside
the proved citation span are excluded; ordinary `art. 9 ust. 2` scope and a
real target appearing after a citation remain admitted.  The boundary is
serialized as evidence and lowering emits it as a nonblocking finding; it
never grants replay authority or reparses source text downstream.

The real archive row now binds to `section 9`, compiles one operation, and
applies it without a replay residual.  Synthetic positive/negative parser
cases and a lowering assertion cover the production path.  The refreshed
qualification report
`.tmp/poland_replay_benchmark_citation_boundary_20260812.json` selects 645
closed pairs / 612 unique sources, with 262 strict-clean compiled pairs and
757 strict replay steps at zero strict replay residuals/rejections.  Broad
accounting is 267 partial and 116 blocked rows, 1,998 operations, 1,614
applied operations, 245 lowering residuals, and 383 replay residuals
(`0.191692`; operation rejection `0.192192`).  The report remains evidence
with `replay_authorized=false`; historical/source-chain absence,
annex/form/table payloads, target-binding gaps, and unadmitted grammar
families remain explicit blockers.

The affected gate is green as `20260812T192845Z-3416506` (ruff, typing,
ownership, boundary 47, Poland 228, and release hygiene); the separate regex
gate remains 65 passed with one expected xfail.

### Current residual-frontier disposition (2026-08-12)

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

### Continuation: compound content-wrap and explicit renumber lanes (2026-08-12)

The parser/lowering/replay seam now owns two additional source-witnessed
constructions.  The exact formula “dotychczasową treść oznacza się jako ust. 1
i dodaje się ust. 2 w brzmieniu …” is represented as an ordered typed sequence:
one `RENUMBER_UNIT` content-wrap operation followed by one `INSERT_UNIT` child.
Replay admits only the named `POLAND.AST.RENUMBER_CONTENT_TO_CHILD` witness,
moves the existing content below the new paragraph, and refuses occupied or
deeper destinations.  Long balanced Polish quoted payloads are scanned by a
bounded envelope scanner; ranges and multiple inserted labels remain the
typed `POLAND.AST.COMPOUND_RENUMBER_INSERT_UNADMITTED` residual.

The separate same-level formula “dotychczasowy pkt/ust. N oznacza się jako
pkt/ust. M” now has a source-unit recognizer and preserves the explicit parent
chain in lowering.  Cross-level variants remain
`POLAND.AST.RENUMBER_DESTINATION_LEVEL_MISMATCH`; no generic renumber fallback
is widened.  Positive/negative parser, nested lowering, and strict replay
tests cover both lanes.  The Poland shard passes 237 tests; the regex safety
gate passes 65 tests with one expected xfail.

The refreshed benchmark
`.tmp/poland_replay_benchmark_direct_20260812.json` still selects 645 closed
pairs / 612 unique sources.  Its strict-clean subset is 259 pairs / 744 replay
steps with zero replay residuals and zero operation rejections.  Broad
accounting is 270 partial and 116 blocked rows, 1,997 operations, 1,614
applied operations, 252 lowering residuals, and 382 replay residuals
(`0.191287`; operation rejection `0.191788`).  The three multi-child wrap
clauses that the old recognizer admitted as singular renumbers are now
conserved residuals; this is a source-faithfulness correction, not a score
optimization.  `replay_authorized=false` remains invariant.

The bounded acquisition lane also advanced as
`history-amended-batch630-20260812`: 91 requests fetched in one round, 11
typed residuals, and 14,553 remaining request/resource rows.  The category
planner after the batch accounts 24,888 source rows / 14,508 requests with
zero planner residuals.  The relation audit after the batch accounts 33,610
parsed detail locators / 175,008 relation rows with zero audit residuals.
The acquisition frontier remains open but bounded; the unchanged replay
benchmark shows this slice supplied no new source-complete target pair.

The affected implementation gate `20260812T204244Z-3816004` is green: ruff,
ty, ownership, boundary 47, the Poland shard (237 tests), and release hygiene
all pass.  The separate regex gate is also green (65 passed, one expected
xfail).  No operation is replay authority, and no completion claim is made.

### Acquisition continuation and PDF closure (2026-08-13)

The bounded history lane continued with `history-amended-batch680-20260812`
(95 fetched, seven typed residuals) and `history-amended-batch690-20260813`
(92 fetched, ten typed residuals).  The latest category planner accounts
24,994 source rows / 14,226 requests with zero planner residuals; the latest
execution account reports 14,274 requests still remaining.  The relation audit
accounts 33,712 parsed detail locators / 177,773 relation rows with zero audit
residuals (`reciprocal=28,276`, `reciprocal_missing=7,213`,
`target_absent_from_archive=87,678`, `unpaired_category=54,606`).

Two small exact-publication PDF batches closed newly selected source gaps:
`official-pdf-batch50k-20260813` fetched 10 PDFs (10 typed residuals), and
`official-pdf-batch50l-20260813` fetched eight PDFs (eight typed residuals).
The latter admitted the real pair `DU/1960/163 -> DU/1950/108`; it moved from
`partial` with `POLAND.EXTRACTION.OFFICIAL_PDF_MISSING` to `compiled` without
any parser or replay fallback.  The PDF account remains evidence only.

The latest read-only benchmark is
`.tmp/poland_replay_benchmark_after_history690_pdf50l_20260813.json`: 709
candidate pairs / 636 unique sources; 260 strict-clean pairs / 745 strict
replay steps with zero strict residuals and zero operation rejections; 328
partial and 121 blocked rows; 2,004 operations / 1,615 applied; 254 lowering
residuals; and 388 replay residuals (`0.193613`; operation rejection
`0.194112`).  The report has no remaining official-PDF-missing finding in the
selected set, and `replay_authorized=false` remains invariant.  The history
lane is still open and rate-limited; the new source rows mostly widen typed
source/target frontiers rather than silently changing legal state.

The next history slice, `history-amended-batch700-20260813`, fetched 93
requests with nine typed residuals.  Its planner accounts 25,016 rows / 14,160
requests with zero planner residuals, and the relation audit accounts 33,729
parsed detail locators / 178,308 relation rows with zero audit residuals.  The
following exact-PDF closure, `official-pdf-batch50m-20260813`, fetched eight
PDFs with eight typed residuals and admitted one additional strict-clean pair.

The newest benchmark is
`.tmp/poland_replay_benchmark_after_history700_pdf50m_20260813.json`: 723
candidate pairs / 644 unique sources; 261 strict-clean pairs / 746 strict
replay steps with zero strict residuals and zero operation rejections; 339
partial and 123 blocked rows; 2,005 operations / 1,616 applied; 254 lowering
residuals; and 388 replay residuals (`0.193516`; operation rejection
`0.194015`).  The selected set has no official-PDF-missing residual, and the
report remains `replay_authorized=false`.

### Bounded history bundle and PDF closure (2026-08-13)

The five-round history bundle `history-amended-batches730-770-20260813`
fetched 473 requests with 33 typed residuals and left 14,060 requests.  The
planner accounts 25,193 rows / 14,016 requests with zero planner residuals;
the relation audit accounts 33,824 parsed detail locators / 184,603 relation
rows with zero audit residuals (`reciprocal=29,524`, `reciprocal_missing=7,270`,
`target_absent_from_archive=91,211`, `unpaired_category=56,598`).

The follow-up `official-pdf-batch50p-20260813` fetched 25 exact PDFs with 25
typed residuals and supplied the missing source witness for four newly
compiled pairs: `DU/1956/61 -> DU/1950/458`, `DU/1974/230 -> DU/1960/303`,
`DU/1974/230 -> DU/1971/249`, and `DU/1982/80 -> DU/1960/67`.

The newest benchmark is
`.tmp/poland_replay_benchmark_after_batches730_770_pdf50p_20260813.json`:
813 candidate pairs / 682 unique sources; 268 strict-clean pairs / 756 strict
replay steps with zero strict residuals and zero operation rejections; 420
partial and 125 blocked rows; 2,200 operations / 1,727 applied; 271 lowering
residuals; and 472 replay residuals (`0.214545`; operation rejection
`0.215000`).  The account remains evidence only (`replay_authorized=false`),
and the history lane remains open and rate-limited.

The next five-round history bundle `history-amended-batches780-820-20260813`
fetched 482 requests with 24 typed residuals and left 14,126 requests.  Its
planner accounts 25,335 rows / 14,052 requests with zero planner residuals;
the relation audit accounts 33,888 parsed detail locators / 188,661 relation
rows with zero audit residuals (`reciprocal=30,126`, `reciprocal_missing=7,306`,
`target_absent_from_archive=93,994`, `unpaired_category=57,235`).

The exact-PDF closure `official-pdf-batch50q-20260813` fetched 30 PDFs with 30
typed residuals.  It supplied the missing source witness for six compiled
pairs: `DU/1975/91 -> DU/1960/168`, `DU/1975/91 -> DU/1960/309`,
`DU/1975/91 -> DU/1961/320`, `DU/1975/91 -> DU/1966/151`,
`DU/1975/91 -> DU/1974/141`, and `DU/1984/34 -> DU/1974/115`.

The newest benchmark is
`.tmp/poland_replay_benchmark_after_batches780_820_pdf50q_20260813.json`:
884 candidate pairs / 714 unique sources; 274 strict-clean pairs / 771 strict
replay steps with zero strict residuals and zero operation rejections; 481
partial and 129 blocked rows; 2,422 operations / 1,868 applied; 321 lowering
residuals; and 551 replay residuals (`0.227498`; operation rejection
`0.228737`).  Only three exact-PDF gaps and three typed missing-link cases
remain in the selected set; `replay_authorized=false` remains invariant.

### History bundle 830–870 and PDF-link frontier (2026-08-13)

The 830–870 history bundle `history-amended-batches830-870-20260813`
fetched 462 requests with 44 typed residuals and left 13,992 requests.  Its
planner accounts 25,452 rows / 13,962 requests with zero planner residuals;
the relation audit accounts 33,950 parsed detail locators / 190,234 relation
rows with zero audit residuals (`reciprocal=30,390`, `reciprocal_missing=7,339`,
`target_absent_from_archive=95,090`, `unpaired_category=57,415`).

The exact-PDF closure `official-pdf-batch50r-20260813` fetched 18 PDFs with 18
typed residuals and admitted nine additional pairs:
`DU/1974/116 -> DU/1968/6`, `DU/1974/231 -> DU/1960/309`,
`DU/1974/231 -> DU/1962/54`, `DU/1974/280 -> DU/1968/6`,
`DU/1975/232 -> DU/1968/6`, `DU/1977/43 -> DU/1972/114`,
`DU/1977/43 -> DU/1974/117`, `DU/1984/268 -> DU/1980/111`, and
`DU/1984/268 -> DU/1982/267`.  The subsequent
`official-pdf-batch50s-20260813` empty-selection receipt proves that no more
exact PDF links are selectable for this benchmark; the remaining three PDF
blockers are typed `POLAND.EXTRACTION.OFFICIAL_PDF_LINK_MISSING` rows.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_batches830_870_pdf50r_20260813.json`:
956 candidate pairs / 732 unique sources; 283 strict-clean pairs / 801 strict
replay steps with zero strict residuals and zero operation rejections; 537
partial and 136 blocked rows; 2,476 operations / 1,906 applied; 323 lowering
residuals; and 567 replay residuals (`0.228998`; operation rejection
`0.230210`).  The account remains evidence only
(`replay_authorized=false`).

### History bundle 880–920 and PDF continuation (2026-08-13)

The 880–920 history bundle `history-amended-batches880-920-20260813`
fetched 462 requests with 44 typed residuals and left 14,038 requests.  Its
planner accounts 25,589 rows / 13,980 requests with zero planner residuals;
the relation audit accounts 34,015 parsed detail locators / 192,296 relation
rows with zero audit residuals (`reciprocal=30,774`, `reciprocal_missing=7,364`,
`target_absent_from_archive=96,236`, `unpaired_category=57,922`).

The exact-PDF closure `official-pdf-batch50t-20260813` fetched nine PDFs with
nine typed residuals and admitted three additional pairs:
`DU/1975/234 -> DU/1971/116`, `DU/1983/165 -> DU/1981/122`, and
`DU/1986/180 -> DU/1964/59`.  Four selected rows remain exact-PDF gaps and
four remain typed `POLAND.EXTRACTION.OFFICIAL_PDF_LINK_MISSING` source cases.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_batches880_920_pdf50t_20260813.json`:
982 candidate pairs / 742 unique sources; 286 strict-clean pairs / 807 strict
replay steps with zero strict residuals and zero operation rejections; 560
partial and 136 blocked rows; 2,513 operations / 1,933 applied; 326 lowering
residuals; and 577 replay residuals (`0.229606`; operation rejection
`0.230800`).  The account remains evidence only (`replay_authorized=false`).

### History bundle 930–970 and PDF continuation (2026-08-13)

The 930–970 history bundle `history-amended-batches930-970-20260813`
fetched 496 requests with ten typed residuals and left 13,950 requests.  Its
planner accounts 25,736 rows / 13,896 requests with zero planner residuals;
the relation audit accounts 34,076 parsed detail locators / 195,269 relation
rows with zero audit residuals (`reciprocal=31,096`, `reciprocal_missing=7,410`,
`target_absent_from_archive=98,680`, `unpaired_category=58,083`).

The exact-PDF closure `official-pdf-batch50u-20260813` fetched 40 PDFs with 40
typed residuals and admitted nine additional pairs:
`DU/1973/89 -> DU/1972/114`, `DU/1983/176 -> DU/1982/210`,
`DU/1983/176 -> DU/1982/216`, `DU/1983/318 -> DU/1982/51`,
`DU/1983/318 -> DU/1982/56`, `DU/1983/318 -> DU/1983/176`,
`DU/1985/141 -> DU/1982/57`, `DU/1985/174 -> DU/1983/165`, and
`DU/1989/104 -> DU/1970/134`.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_batches930_970_pdf50u_20260813.json`:
1,108 candidate pairs / 782 unique sources; 295 strict-clean pairs / 821
strict replay steps with zero strict residuals and zero operation rejections;
673 partial and 140 blocked rows; 2,734 operations / 2,088 applied; 385
lowering residuals; and 643 replay residuals (`0.235187`; operation rejection
`0.236284`).  Six exact-PDF gaps and four typed missing-link cases remain;
`replay_authorized=false` remains invariant.

### History bundle 980–1020 and PDF continuation (2026-08-13)

The 980–1020 history bundle `history-amended-batches980-1020-20260813`
fetched 477 requests with 29 typed residuals and left 14,024 requests.  Its
planner accounts 25,924 rows / 13,866 requests with zero planner residuals;
the relation audit accounts 34,149 parsed detail locators / 199,954 relation
rows with zero audit residuals (`reciprocal=31,848`, `reciprocal_missing=7,457`,
`target_absent_from_archive=100,969`, `unpaired_category=59,680`).

The exact-PDF closure `official-pdf-batch50w-20260813` fetched 28 PDFs with 28
typed residuals and admitted 14 additional pairs:
`DU/1935/200 -> DU/1932/221`, `DU/1935/200 -> DU/1933/173`,
`DU/1973/283 -> DU/1968/15`, `DU/1980/8 -> DU/1962/54`,
`DU/1982/125 -> DU/1981/124`, `DU/1983/185 -> DU/1965/92`,
`DU/1987/181 -> DU/1979/7`, `DU/1987/181 -> DU/1983/185`,
`DU/1987/181 -> DU/1984/25`, `DU/1988/254 -> DU/1982/54`,
`DU/1988/254 -> DU/1983/188`, `DU/1989/175 -> DU/1961/320`,
`DU/1989/175 -> DU/1984/241`, and `DU/1989/23 -> DU/1980/111`.

The latest benchmark is
`.tmp/poland_replay_benchmark_after_batches980_1020_pdf50w_20260813.json`:
1,206 candidate pairs / 810 unique sources; 309 strict-clean pairs / 844
strict replay steps with zero strict residuals and zero operation rejections;
753 partial and 144 blocked rows; 2,929 operations / 2,200 applied; 436
lowering residuals; and 726 replay residuals (`0.247866`; operation rejection
`0.248890`).  The report remains evidence only (`replay_authorized=false`).

### History bundle 1030–1070 and official-PDF closure (2026-08-13)

The bounded history bundle `history-amended-batches1030-1070-20260813`
fetched 262 requests and retained 244 typed residuals, leaving 13,730 planned
requests.  The planner accounts 26,090 rows / 13,896 requests with zero
planner residuals; the relation audit accounts 34,185 parsed detail locators /
201,766 relation rows with zero audit residuals.  The residual breakdown is
238 fetch residuals, five request-budget residuals, and one max-round residual.
Of the fetch residuals, 237 are HTTP 404 `NOT_FOUND` source absences and one is
HTTP 503; this is a typed upstream/source frontier, not permission to guess a
historical artifact or silently retry forever.

The exact-PDF closure `official-pdf-batch50x-20260813` fetched eight PDFs with
eight typed `POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE` residuals.  Each residual is
the same privacy-policy PDF exposed by a journal landing page outside the
exact year/position path.  The batch supplied the missing PDF witness for four
compiled pairs: `DU/1958/40 -> DU/1950/173`, `DU/1989/24 -> DU/1982/214`,
`DU/1989/24 -> DU/1984/129`, and `DU/1989/24 -> DU/1985/137`.

The newest benchmark is
`.tmp/poland_replay_benchmark_after_history1030_1070_pdf50x_20260813.json`:
1,234 candidate pairs / 819 unique sources; 314 strict-clean pairs / 854
strict replay steps with zero strict residuals and zero operation rejections;
773 partial and 147 blocked rows; 2,963 operations / 2,219 applied; 438
lowering residuals; and 741 replay residuals (`0.250084`; operation rejection
`0.251097`).  The selected population now has six typed
`POLAND.EXTRACTION.OFFICIAL_PDF_MISSING` rows and four
`POLAND.EXTRACTION.OFFICIAL_PDF_LINK_MISSING` rows; the four newly closed rows
are no longer PDF-corroboration pending.  The report remains evidence only
(`replay_authorized=false`).

### History batch 1080 and official-PDF selector exhaustion (2026-08-13)

The one-round continuation `history-amended-batch1080-20260813` fetched 95
requests and retained seven typed residuals: five HTTP 404
`POLAND.ACQUISITION.NOT_FOUND` structure requests, one explicit request-budget
receipt, and one max-round receipt.  No new publication details were
discovered.  The refreshed planner accounts 26,114 rows / 13,836 absent
requests with zero planner residuals; the relation audit accounts 34,202
detail locators / 202,279 relation rows with zero audit residuals.

The newly exposed exact-PDF closure `official-pdf-batch50y-20260813` fetched
nine PDFs with nine typed `POLAND.JOURNAL.PDF_LINK_OUT_OF_SCOPE` residuals and
closed three pairs: `DU/1982/269 -> DU/1982/122`, `DU/1984/187 -> DU/1962/54`,
and `DU/1985/181 -> DU/1963/114`.  The following
`official-pdf-batch50z-20260813` account selected zero publications and
retained zero residuals, proving that no further exact PDF link is selectable
for the current archive snapshot.

The newest benchmark is
`.tmp/poland_replay_benchmark_after_batch1080_pdf50y_20260813.json`:
1,258 candidate pairs / 828 unique sources; 317 strict-clean pairs / 857
strict replay steps with zero strict residuals and zero operation rejections;
794 partial and 147 blocked rows; 2,972 operations / 2,225 applied; 439
lowering residuals; and 744 replay residuals (`0.250336`; operation rejection
`0.251346`).  Six typed `POLAND.EXTRACTION.OFFICIAL_PDF_MISSING` rows, four
`POLAND.EXTRACTION.OFFICIAL_PDF_LINK_MISSING` rows, and two corroboration
pending findings remain; no unhandled benchmark exceptions occurred and the
report remains evidence only (`replay_authorized=false`).

### History batch 1100 (2026-08-13)

The next one-round `Akty zmienione` closure slice
`history-amended-batch1100-20260813` fetched 98 of 100 attempted requests and
discovered 17 previously absent publication details.  It retained 13,905
unique request/resource rows under the explicit budget and emitted two
upstream structure 404 residuals, one request-budget receipt, and one
max-round receipt.  Its content-addressed archive account is
`pl://history-closure/history-amended-batch1100-20260813/728447fa85dd54980b956f0123f4f75512555d0720331c1341d4e8d6949db64e.json`;
the local execution report is
`.tmp/poland_history_amended_batch1100_20260813.json`.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_history1100_20260813.json` now selects
1,392 candidate pairs / 839 unique sources (the archive grew), with 343
strict-clean pairs / 899 strict replay steps at zero strict residuals and
rejections.  The total account is unchanged for the previously selected
operations: 3,060 operations / 2,323 applied, 411 lowering residuals, and 734
replay residuals (`0.239869`; operation rejection `0.240850`).  The expanded
selection has 151 blocked and 898 partial rows, including 103 official-PDF
corroboration-pending rows; no newly fetched source silently acquired replay
authority.

The following bounded continuation,
`history-amended-batch1120-20260813`, fetched 95 requests and discovered 17
additional publication details.  It retained 13,808 unique request/resource
rows and emitted five upstream structure 404 residuals, one explicit budget
receipt, and one max-round receipt.  Its content-addressed account is
`pl://history-closure/history-amended-batch1120-20260813/ad25a17f51d2f278d0de68ebca8f53cedc21603d1717705e01fb634d8ee5977c.json`;
the local report is `.tmp/poland_history_amended_batch1120_20260813.json`.

The post-batch benchmark
`.tmp/poland_replay_benchmark_after_history1120_20260813.json` selects 1,444
candidate pairs / 855 unique sources.  The strict-clean subset remains 343
pairs / 899 steps at zero residuals and rejections; the total operation account
remains 3,060 operations / 2,323 applied, 411 lowering residuals, and 734
replay residuals (`0.239869`; rejection `0.240850`).  The larger selection
retains 152 blocked and 949 partial rows, including 134 PDF-corroboration
pending findings.  This confirms acquisition progress without conflating newly
observed but uncorroborated history with replay authority.

The next bounded continuation, `history-amended-batch1140-20260813`, fetched 96
requests and discovered 17 additional publication details.  It retained 13,902
unique request/resource rows and emitted four upstream structure 404 residuals,
one explicit budget receipt, and one max-round receipt.  Its content-addressed
account is
`pl://history-closure/history-amended-batch1140-20260813/d9e1749e4d19d6143b4818a8a26cb6baf2f6f2a2115cc838ae2caea83fea0592.json`;
the local report is `.tmp/poland_history_amended_batch1140_20260813.json`.

The post-batch benchmark
`.tmp/poland_replay_benchmark_after_history1140_20260813.json` selects 1,471
candidate pairs / 866 unique sources.  The strict-clean subset remains 343
pairs / 899 steps at zero residuals and rejections; the total operation account
remains 3,060 operations / 2,323 applied, 411 lowering residuals, and 734
replay residuals (`0.239869`; rejection `0.240850`).  The expanded selection
retains 153 blocked and 975 partial rows, including 147 PDF-corroboration
pending findings.  The newly discovered records therefore increase acquisition
coverage but do not become replay authority without corroboration.

One further bounded continuation, `history-amended-batch1160-20260813`, fetched
95 requests and discovered 17 additional publication details.  It retained
13,827 unique request/resource rows and emitted five upstream structure-404
residuals, one explicit budget receipt, and one max-round receipt.  Its
content-addressed account is
`pl://history-closure/history-amended-batch1160-20260813/7512ea765d2193735cedf7321d603cc2c11866bc859b3aa61e5707504f14f486.json`;
the local report is `.tmp/poland_history_amended_batch1160_20260813.json`.

The post-batch benchmark
`.tmp/poland_replay_benchmark_after_history1160_20260813.json` selects 1,497
candidate pairs / 871 unique sources.  The strict-clean subset remains 343
pairs / 899 steps at zero residuals and rejections; the total operation account
remains 3,060 operations / 2,323 applied, 411 lowering residuals, and 734
replay residuals (`0.239869`; rejection `0.240850`).  The expanded selection
retains 155 blocked and 999 partial rows, including 162 PDF-corroboration
pending findings.  Three successive bounded slices have therefore shown a
stable acquisition pattern—new partial source records without new strict-clean
replay pairs—so further history closure remains an open acquisition lane rather
than a parser authorization gate.

### Leaf-owned multi-target scope (2026-08-13)

The archive pilot now resolves multi-target acts at the structural leaf rather
than applying an article-wide title match. `POLAND.EXTRACTION.TITLE_CITATION_TARGET`
owns an exact title witness; `POLAND.EXTRACTION.PUBLICATION_CITATION_TARGET`
owns the bounded `Dz. U. ... poz. N` journal witness; and `target_element_ids`
records the exact source leaves admitted for the requested related act. If a
leaf carries more than one target witness, the named pre-action drafting
precedence rule selects only a unique chapeau candidate; ties remain
`POLAND.EXTRACTION.UNIT_TARGET_SCOPE_UNRESOLVED`.

The regression includes a synthetic two-leaf compound act and real archive
witnesses including `DU/1919/516 -> DU/1919/335`,
`DU/1933/247 -> DU/1923/924`, and both separate leaves of
`DU/1961/33` (`DU/1932/357` and `DU/1959/167`). The target repro and the
Poland archive/parser/lowering/replay suite pass (103 tests); ruff and ty are
clean.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_leaf_scope_20260813.json` selects the same
1,258 pairs / 828 sources and raises strict-clean pairs from 317 to 340 (876
strict replay steps, zero strict residuals/rejections). Partial rows fall to
771 and the aggregate replay residual rate falls to `0.243135`; 304 article
scope residuals and 13 explicitly ambiguous leaf-scope residuals remain. This
is a coverage improvement, not a claim that the Poland frontend is complete;
replay remains evidence-only (`replay_authorized=false`).

### Exact-word deletion variant (2026-08-13)

The canonical amendment parser now admits the source-attested lexical form
`skreśla się końcowe wyrazy` inside the existing exact-word deletion family.
It remains typed, requires the same quoted payload and target proof, and does
not admit `końcowe zdanie`; the synthetic positive/negative tests and the real
`DU/1962/158 -> DU/1959/167` repro pass. That target now has one applied
operation and no lowering/replay residual.

The refreshed benchmark
`.tmp/poland_replay_benchmark_after_leaf_scope_delete_words_20260813.json`
reports 341 strict-clean pairs / 877 strict replay steps at zero strict
residuals/rejections, 770 partial and 147 blocked rows, 2,988 operations /
2,258 applied, 454 lowering residuals, and 727 replay residuals
(`0.243307`; operation rejection `0.244311`). The report remains evidence-only.

### Format-aware Farchive storage (2026-08-13)

The archive audit found that all 91,730 blobs had `(none)` storage class even
though the bytes were 21,843 PDFs, 18,972 HTML payloads, 50,092 JSON payloads,
556 ZIPs, 266 UTF-8 text payloads, and one empty response. This was a storage
metadata defect, not a legal-source defect. `src/lawvm/poland/storage.py`
defines the byte-owned `POLAND.STORAGE.*` classifier, and
`scripts/classify_poland_farchive.py` applied NULL-only classes in bounded
transactions with zero conflicts. Future ELI/source-stack/history/checkpoint
writes pass the same class to Farchive.

The applied dictionary maintenance is recorded in
`notes/POLAND_FARCHIVE_STORAGE_POLICY.md`: JSON and HTML dictionaries completed;
a PDF dictionary was trained and its bounded repack stopped after 16,000
blobs because the sampled gain was only about 2.2%; ZIP and text remain
vanilla zstd. The storage policy remains non-semantic and
`replay_authorized=false`.

### Operand-before-marker exact deletion (2026-08-13)

The canonical parser now owns the historical Polish deletion spelling in
which the quoted operand precedes the action marker, for example
`w art. 54 w ust. 1 wyrazy: „...” skreśla się`. The production is deliberately
narrow: one quoted operand, one adjacent `skreśla się` marker, punctuation-only
tail, and a strictly outer-to-inner target chain. Multi-operand clauses and
same-level target lists remain named residuals
(`POLAND.AST.TEXT_DELETE_PREFIX_COMPOUND_UNADMITTED` and
`POLAND.AST.TEXT_DELETE_PREFIX_TARGET_AMBIGUOUS`). The real
`DU/1982/113 -> DU/1965/102` clause is covered alongside synthetic positive,
compound-negative, and target-list-negative witnesses.

The focused parser/lowering suite passes 77 tests; the affected CI gate passes
Ruff, ty, ownership, boundary 47, all 255 Poland-shard tests, and release
hygiene. The refreshed full-corpus report
`.tmp/poland_replay_benchmark_after_delete_prefix_20260813.json` raises the
strict-clean population from 341 to 344 pairs (885 strict replay steps, still
zero strict replay residuals/rejections). The aggregate account becomes
3,019 operations / 2,280 applied, 423 lowering residuals, and 736 replay
residuals (`0.243789`; operation rejection `0.244783`). The aggregate rate is
slightly higher because source-attested operations that previously stopped at
lowering now reach exact target/text binding and retain their rejection
receipts; this is an accounting expansion, not a license to weaken exact
target checks. Replay remains evidence-only (`replay_authorized=false`).

### Compound exact-word replacement pairs (2026-08-13)

The parser/lowering seam now also owns a bounded compound replacement family:
two through four complete quoted old→new pairs joined by source-explicit
connectors, including the historical elliptical `... oraz wyrazy „old” -
wyrazami „new”` spelling. Each pair is carried as a typed ordered
`PLCompoundOperation` and lowered without re-reading the clause. `wstawia się`
payload groups remain residual because insertion cardinality and anchor
semantics are a different family; mixed replacement/deletion clauses are
explicitly conserved as residuals. Synthetic tests and real witnesses from
`DU/1960/70 -> DU/1939/476` and `DU/1975/234 -> DU/1964/59` cover the seam.

The focused parser/lowering suite passes 81 tests; the final affected gate
passes Ruff, ty, ownership, boundary 47, all 259 Poland-shard tests, and
release hygiene. The refreshed benchmark
`.tmp/poland_replay_benchmark_after_compound_replace_20260813.json` keeps 344
strict-clean pairs / 885 strict replay steps at zero strict residuals and
rejections. The aggregate account improves to 3,037 operations / 2,296
applied, 414 lowering residuals, and 738 replay residuals (`0.243003`;
operation rejection `0.243991`). The two additional replay receipts are in
already-partial rows and remain exact target/text failures; no fallback or
replacement recovery was introduced. Replay remains evidence-only
(`replay_authorized=false`).

### Exact-word insertion after quoted anchors (2026-08-13)

The parser/lowering seam now owns the source-attested construction in which
one or more quoted words are inserted after a quoted anchor, for example
`po wyrazach „aplikacji sądowej” wyrazy „lub prokuratorskiej”`. A single pair
is carried as `POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS`; two through four
complete pairs, including the elliptical second-pair spelling in
`DU/1967/55 -> DU/1963/309`, are carried as the ordered compound rule
`POLAND.AST.TEXT_INSERT_AFTER_EXACT_WORDS_COMPOUND`. Lowering adds the
source-required separator only for this typed family; the quoted payloads
remain exact source text and replay never re-scans the clause. Punctuation or
mixed semantic clauses fall through to the incumbent typed family, preserving
the negative witness from the `Art. 51` comma-plus-word construction.

The focused parser/lowering suite passes 88 tests. The affected gate passes
Ruff, ty, ownership, boundary 47, all 266 Poland-shard tests, and release
hygiene. The definitive archive-wide report
`.tmp/poland_replay_benchmark_after_compound_insert_20260813.json` selects
1,258 candidate pairs / 828 unique sources: 345 strict-clean pairs and 892
strict replay steps with zero strict replay residuals and zero operation
rejections. The total accounting surface is 3,044 operations / 2,303
applied, 410 lowering residuals, and 738 replay residuals
(`0.242444`; operation rejection `0.243430`), with 147 blocked and 766
partial rows. These aggregate residual rates describe the admitted plus
incomplete archive account, not a defect rate for the strict-clean subset;
the benchmark remains evidence-only (`replay_authorized=false`).

### Terminal exact-text insertion (2026-08-13)

The parser/lowering/replay seam now owns the bounded source construction
`na końcu dodaje się wyrazy/zdanie ...` (including the witnessed inverse
ordering `dodaje się na końcu`).  One quoted payload and one monotone target
chain become `POLAND.AST.TEXT_INSERT_AT_END_EXACT`; lowering carries a typed
`APPEND` patch with the `TEXT_END` selector and an explicit word-boundary
separator.  Multiple quotes, punctuation, replacement, deletion, and other
mixed actions remain with their existing typed residual families.  Replay
handles only this explicit sentinel carrier; it does not rescan source text.

The affected gate passes Ruff, ty, ownership, boundary 47, all 271
Poland-shard tests, and release hygiene.  The archive-wide report
`.tmp/poland_replay_benchmark_after_terminal_insert_20260813.json` selects
1,258 candidate pairs / 828 unique sources: 349 strict-clean pairs and 897
strict replay steps with zero strict replay residuals and zero operation
rejections.  The total account is 3,057 operations / 2,314 applied, 397
lowering residuals, and 740 replay residuals (`0.242067`; operation rejection
`0.243049`), with 147 blocked and 762 partial rows.  This remains an
evidence-only qualification surface (`replay_authorized=false`).

### Section-child existing-content wrap (2026-08-13)

The existing-content wrap recognizer now covers the source-attested section
child form `w art. 7 dotychczasową treść oznacza się jako § 1 oraz dodaje się
§ 2 w brzmieniu: „§ 2. ...”`.  Admission is intentionally narrower than a
generic `oznacza się`: the source must prove one explicit article/section
parent, same-level child labels `1` then `2`, one balanced quoted payload whose
first label is `§ 2`, and no mixed action tail.  The typed production emits a
`RENUMBER_CONTENT_TO_CHILD` followed by one `INSERT_UNIT` under
`POLAND.AST.COMPOUND_SECTION_RENUMBER_INSERT`; ranges, multiple children, and
compound clauses remain conserved residuals.  Synthetic parser, lowering, and
strict replay tests include the positive section witness and a mixed-tail
negative.

The refreshed full archive formula census
`.tmp/poland-census-section-20260813/pl_amendment_formula_census.json` scanned
12,617 publications and 278,693 HTML units.  The targeted
`COMPOUND_RENUMBER_INSERT_UNADMITTED` residual fell from 94 to 67, while all
other source units remain accounted for.  The closed-pair benchmark was
unchanged because this historical shape is outside its 1,258 source-complete
candidate pairs: `.tmp/poland_replay_benchmark_after_section_wrap_20260813.json`
still has 352 strict-clean pairs / 913 strict replay steps with zero strict
residuals and rejections, and aggregate 3,082 operations / 2,339 applied,
389 lowering residuals, and 740 replay residuals (`0.240104`; operation
rejection `0.241077`).  Replay remains evidence-only
(`replay_authorized=false`).

### Punctuation replacement followed by same-target text insertion (2026-08-13)

The punctuation compound recognizer now admits the source-attested text form
`kropkę zastępuje się przecinkiem i dodaje się słowa/wyrazy „...”` when the
insertion has no structural sibling label.  It emits two ordered typed steps:
`POLAND.AST.TEXT_REPLACE_PUNCTUATION`, then
`POLAND.AST.TEXT_INSERT_AFTER_PUNCTUATION` with an explicit `TEXT_END` append
selector.  Only lexical word/sentence nouns, one quoted payload, and a
punctuation-only tail are accepted; structural `pkt`/`ust` insertions,
multiple actions, and mixed tails remain with the existing residual family.
The real corpus census reduced `COMPOUND_PUNCTUATION_INSERT_INVALID` from 647
to 641; the six admitted clauses are retained in
`.tmp/poland-census-punctuation-text-20260813/pl_amendment_formula_census.json`.

The archive-wide benchmark
`.tmp/poland_replay_benchmark_after_punctuation_text_insert_20260813.json`
remains unchanged because these historical clauses are outside the current
1,258 source-complete candidate pairs: 352 strict-clean pairs / 913 strict
replay steps have zero strict residuals and rejections, with aggregate 3,082
operations / 2,339 applied, 389 lowering residuals, and 740 replay residuals
(`0.240104`; operation rejection `0.241077`).  Replay remains evidence-only
(`replay_authorized=false`).

### Explicit numeric repeal ranges (2026-08-13)

The canonical parser now admits a numeric range only when its source action is
an exact repeal marker, for example `art. 73-76 skreśla się`.  Endpoints are
ordered and bounded, then elaborated as a typed `REPEAL_LIST` with one exact
member per label (`POLAND.AST.REPEAL_RANGE_ENUMERATED`); absent members remain
individual replay receipts.  Replacement ranges still require a complete
source-enumerated payload and retain `POLAND.AST.RANGE_REQUIRES_ENUMERATION`.
The real `DU/1960/70 -> DU/1939/476` range and synthetic negative/positive
witnesses cover the seam.

The affected gate passes Ruff, ty, ownership, boundary 47, all 275
Poland-shard tests, and release hygiene.  The archive-wide report
`.tmp/poland_replay_benchmark_after_repeal_range_20260813.json` selects 1,258
candidate pairs / 828 unique sources: 352 strict-clean pairs and 913 strict
replay steps with zero strict replay residuals and zero operation rejections.
The total account is 3,076 operations / 2,333 applied, 392 lowering
residuals, and 740 replay residuals (`0.240572`; operation rejection
`0.241547`), with 147 blocked and 759 partial rows.  Replay remains an
evidence-only qualification surface (`replay_authorized=false`).

### Unquoted exact citation replacement (2026-08-13)

The canonical parser now admits the narrowly attested Polish citation
replacement construction in which two citation nouns and one `zastępuje się`
marker surround token-only citation spans, for example
`w ust. 5 powołanie art. 57 ust. 2 pkt 2 zastępuje się powołaniem art. 57 ust. 1 pkt 2`.
The old and new spans are carried as typed `PLTextPayload` values under
`POLAND.AST.TEXT_REPLACE_EXACT_CITATION`; the target scan is completed before
the first citation noun, so `art./ust./pkt` tokens inside the cited operands
cannot hijack the containing target. Extra prose, mixed actions, and citation
lists remain typed residuals rather than being guessed into text patches. The
real `DU/1985/167 -> DU/1982/113` witness and a negative extra-prose witness
cover the seam.

The affected gate passes Ruff, ty, ownership, boundary 47, all 278
Poland-shard tests, and release hygiene in run
`20260813T164119Z-815868`. The definitive archive-wide report
`.tmp/poland_replay_benchmark_after_citation_replace_20260813.json` selects
1,258 candidate pairs / 828 unique sources: 352 strict-clean pairs and 913
strict replay steps with zero strict replay residuals and zero operation
rejections. The total accounting surface is 3,077 operations / 2,334 applied,
391 lowering residuals, and 740 replay residuals (`0.240494`; operation
rejection `0.241469`), with 147 blocked and 759 partial rows. This is an
evidence-only qualification surface (`replay_authorized=false`); one quoted
citation-list form remains an intentional residual pending a typed citation
list carrier.

### Quoted citation-list/range replacement (2026-08-13)

The quoted citation form left by the prior slice is now admitted through a
separate typed production.  It requires exactly two citation nouns, one
`zastępuje się` marker, two quoted operands, and a small scanner proof that
each operand is a target-token chain followed only by numeric list/range
continuations (for example `ust. 1, 2 i 4` or `ust. 1-4`).  Prose qualifiers,
mixed actions, repeated-level ambiguity, and malformed continuations remain
`POLAND.AST.FAMILY_NOT_ADMITTED`; the raw quote is carried as evidence and is
not reinterpreted after parsing.  The rule is
`POLAND.AST.TEXT_REPLACE_EXACT_CITATION_QUOTED`.  The motivating
`DU/1985/167 -> DU/1982/113` clause now lowers and replays as one exact text
patch, with no new replay residual.

The focused parser/lowering/replay suite passes 127 tests, and the Poland
shard passes 285 tests.  The definitive archive-wide report
`.tmp/poland_replay_benchmark_after_quoted_citation_20260813.json` selects
1,258 candidate pairs / 828 unique sources: 352 strict-clean pairs and 913
strict replay steps with zero strict replay residuals and zero operation
rejections.  The total account is 3,078 operations / 2,335 applied, 390
lowering residuals, and 740 replay residuals (`0.240416`; operation rejection
`0.241391`), with 147 blocked and 759 partial rows.  This remains an
evidence-only qualification surface (`replay_authorized=false`).

### Pre-marker same-level repeal lists (2026-08-13)

The parser now owns the source-attested inverse repeal ordering
`art. 219 i art. 225 skreśla się`, where same-level targets precede the repeal
marker.  The production requires one marker, a punctuation-only tail,
same-level typed target tokens, and explicit `i`/`oraz` connectors; malformed
connectors and mixed tails remain with incumbent residual families.  Each
target is emitted as its own `PLTargetListMember` under
`POLAND.AST.REPEAL_TARGET_LIST_PREMARKER`, so replay cannot collapse or widen
the sibling list.  The real `DU/1985/167 -> DU/1982/113` edge gained two
operations and lost its range residual; its six unrelated replay receipts
remain unchanged.

The focused parser/lowering/replay suite passes 131 tests.  The final affected
gate passes ruff, ty, ownership, boundary 47, Poland 289, and release hygiene
in run `20260813T180131Z-1254932`.  The narrowed
archive-wide report
`.tmp/poland_replay_benchmark_after_premark_repeal_narrowed_20260813.json`
selects 1,258 candidate pairs / 828 unique sources: 352 strict-clean pairs
and 913 strict replay steps with zero strict replay residuals and zero
operation rejections.  The total account is 3,080 operations / 2,337 applied,
389 lowering residuals, and 740 replay residuals (`0.240260`; operation
rejection `0.241234`), with 147 blocked and 759 partial rows.  This remains an
evidence-only qualification surface (`replay_authorized=false`).

### Plural-section repeal lists (2026-08-13)

The parser now admits the exact numeric plural-section construction
`w art. 13 §§ 2, 3 i 4 skreśla się` (and its marker-before-list counterpart)
under `POLAND.AST.REPEAL_PLURAL_SECTION_LIST`.  It requires a typed containing
target, at least two numeric labels, only comma/`i`/`oraz` connectors, and a
punctuation-only tail.  Mixed qualifiers such as `oraz oznaczenie § 1` remain
`POLAND.AST.REPEAL_TARGET_LIST_UNADMITTED`; no parent article or sibling is
silently consumed.  The census witness is retained from the historical
amendment corpus and has parser/lowering/replay synthetic coverage.

The focused parser/lowering/replay suite passes 135 tests.  The archive-wide
report `.tmp/poland_replay_benchmark_after_plural_section_repeal_20260813.json`
selects 1,258 candidate pairs / 828 unique sources: 352 strict-clean pairs
and 913 strict replay steps with zero strict replay residuals and zero
operation rejections.  The total account is 3,082 operations / 2,339 applied,
389 lowering residuals, and 740 replay residuals (`0.240104`; operation
rejection `0.241077`), with 147 blocked and 759 partial rows.  This remains an
evidence-only qualification surface (`replay_authorized=false`).

### Full-form structural insertions and payload-boundary guard (2026-08-13)

The canonical target scanner now accepts source-attested full-form
`ustęp`/`punkt`/`podpunkt` nouns alongside their abbreviations, but only when
the label passes the bounded numeric/legal-label validator.  The real
`DU/1927/298` paragraph insertions and `DU/1971/115` point insertion now carry
typed `INSERT_UNIT` targets; `ustęp następujący` remains
`POLAND.AST.INSERT_TARGET_MISSING`, and `punkty 4a i 4b` remains the named
`POLAND.AST.INSERT_TARGET_LIST_UNADMITTED` residual rather than narrowing to
the first label.  The parser/lowering/replay slice passes 149 focused tests.

The same scanner now admits the witnessed inflected parent form `artykule 15`
and legal suffix label `ustęp 3bis`, plus the parenthesized abbreviation
`ust. (2)`.  These are lexical representations of the same explicit target,
not new replay families; malformed and unenumerated variants remain residual.
The downstream parser/lowering/replay slice now passes 153 focused tests.

The generic insertion seam also now bounds target scanning at the first
payload colon/quote.  Before this guard, a target-looking label inside a
quoted payload could be mistaken for the inserted unit; the old archive
observations were therefore false-clean target guesses.  The guard removes
those silent target hijacks and retains their source text as
`POLAND.AST.INSERT_TARGET_MISSING` or the explicit list residual.

The refreshed census
`.tmp/poland-census-full-form-insert-20260813/pl_amendment_formula_census.json`
scans 12,617 publications / 278,693 HTML units and accounts 36,716
observations plus 241,977 residuals.  Compared with the prior snapshot,
observations decrease by 388 exactly where the payload-boundary guard removes
unwitnessed targets; the residual account grows correspondingly.  The largest
insertion residuals are now `INSERT_TARGET_MISSING` 775 and
`INSERT_TARGET_LIST_UNADMITTED` 214, with the full-form positive witnesses
retained as typed observations.  This is a conservation/safety correction,
not permission to promote quoted payload context into legal scope.

The closed benchmark
`.tmp/poland_replay_benchmark_after_full_form_insert_20260813.json` remains
zero-residual for its strict-clean subset (343 pairs / 899 replay steps), while
the total account is 3,060 operations / 2,323 applied, 411 lowering residuals,
734 replay residuals, and aggregate replay/rejection rates `0.239869` /
`0.240850` across 1,258 selected pairs (147 blocked, 768 partial).  The
strict-clean population is smaller because the former false-clean target
guesses are now explicitly residual; replay remains evidence-only.

### Semicolon-separated full-unit replacements (2026-08-13)

Three historical numeric replacement clauses use `otrzymuje brzmienie; „…”;`
instead of the ordinary colon separator.  The parser now admits only one
balanced Polish-quoted payload immediately after that semicolon and only a
punctuation-only tail.  Relative targets (`ustęp przedostatni`), unquoted
semicolon payloads, and mixed actions remain
`POLAND.AST.REPLACE_UNIT_INCOMPLETE`.  The real `DU/1958/1` witness has parser,
lowering, and strict replay coverage; the focused parser/lowering/replay slice
passes 157 tests.

The affected gate run `20260813T203304Z-1994886` is green (ruff, ty, ownership,
boundary 47, Poland 315, and release hygiene).  The fresh benchmark
`.tmp/poland_replay_benchmark_after_semicolon_replace_20260813.json` selects
1,497 candidate pairs / 871 unique sources and raises the strict-clean subset
to 344 pairs / 903 steps at zero strict residuals and rejections.  The total
account is now 3,061 operations / 2,324 applied, 410 lowering residuals, and
734 replay residuals (`0.239791`; operation rejection `0.240771`).  This is a
single source-witnessed syntax gain; replay remains `replay_authorized=false`.

### Residual frontier after the 2026-08-13 parser slices

The refreshed full-archive census
(`.tmp/poland-census-after-semicolon-20260813/pl_amendment_formula_census.json`)
scans 12,662 publications / 285,129 HTML units and remains total-accounting
rather than a percent-parsed claim: 226,436 non-amendment/unsupported-family
rows and 9,061 HTML-missing rows are retained as residuals.  Among source
clauses that do reach the typed amendment families, the largest unresolved
lanes are target-chain ambiguity (5,077), full-unit replacement incompleteness
(1,999 after the semicolon separator admission), replacement-range enumeration
(928), punctuation+structural insertion shapes (641), insertions without an
explicit inserted target (776, plus 216 explicit multi-target insertion
residuals), mixed-level repeal lists (338), and compound text deletion (262).
These witnesses are heterogeneous (multiple actions, missing parent scope,
table/annex material, or unproved range/list semantics); no broad fallback is
justified.  The payload-boundary guard specifically demonstrates why the prior
388 apparent insertions were not source-faithful.  The next safe work is
therefore source/history closure and
family-specific witnesses, not widening replay from residual prose.  The
latest benchmark (`.tmp/poland_replay_benchmark_after_semicolon_replace_20260813.json`)
selects 1,497 candidate pairs / 871 unique sources and has 344 compiled pairs
/ 903 strict steps at zero strict residuals and rejection.  Its aggregate
account is 3,061 operations / 2,324 applied and 734 replay residuals
(`0.239791`; operation rejection `0.240771`), with replay still
`replay_authorized=false`.

### Exact quoted sentence/word/digit deletion and payload-conservation guard (2026-08-14)

The exact-delete lexical prefilter now admits three source-witnessed operand
nouns that belong to the existing typed text-patch family: `zdanie`, `słowa`,
and `cyfrę` (alongside the prior `wyrazy`/`uchyla się wyrazy` forms).  The
production still requires one quoted payload and a source-explicit target; the
payload is lowered to the same `TEXT_PATCH`/`DELETE` seam and replay does not
re-scan Polish prose.  Real witnesses are retained from `DU/1950/349`
(`art. 847` sentence), `DU/1950/309` (`§ 2 pkt 2` words), and
`DU/1956/199` (`art. 6 ust. 1` digit), with parser, lowering, and strict replay
coverage.

The first census pass found a conservation hazard: a mixed clause could borrow
a later replacement quote and falsely present the earlier sentence deletion as
typed.  The parser now emits `POLAND.AST.TEXT_DELETE_PAYLOAD_NOT_ADJACENT` when
the sole quote is not immediately after the deletion noun, and
`POLAND.AST.TEXT_DELETE_PAYLOAD_MISSING` when a sentence/word/digit deletion
has no quote.  This prevents a deletion noun from falling through to
`REPEAL_UNIT`, preserving the complete source clause as a residual.  A mixed
`DU/2012/95` witness and an unquoted sentence negative pin both guards.

The guarded full census
`.tmp/poland-census-after-delete-nouns-guard-20260814/pl_amendment_formula_census.json`
scans 12,662 publications / 285,129 HTML units and records 37,137
observations / 247,992 residuals.  Relative to the semicolon snapshot, 39
unsafe observations are removed and become named payload residuals (35 missing
payload, 12 non-adjacent; overlapping family counts account for the net
delta); no raw text is promoted to replay authority.

The affected gate is green after the optional-span check: Ruff, ty,
ownership, boundary 47, Poland 322, and release hygiene.  The definitive
benchmark
`.tmp/poland_replay_benchmark_after_delete_guard_20260814.json` selects all
1,497 candidate pairs / 871 unique sources: 412 compiled pairs / 1,036
strict steps with zero strict replay residuals and operation rejections.  The
aggregate account is 3,403 operations / 2,551 applied, 474 lowering residuals,
and 849 replay residuals (`0.249486`; operation rejection `0.250367`), with
155 blocked and 930 partial rows.  This is a safety/conservation correction,
not completion: 2,019 blocking residuals remain and replay remains
evidence-only (`replay_authorized=false`).

### Hash-bound auxiliary official PDFs (2026-08-14)

Official-journal landing pages can list the publication body together with a
cover or auxiliary scan.  The archive-pilot PDF seam now admits this shape only
when exactly one archived landing-listed PDF is byte-identical to the ELI API
PDF.  That link remains the selected corroborating source; every other listed
PDF is retained as a nonblocking `POLAND.EXTRACTION.OFFICIAL_PDF_AUXILIARY`
finding.  Zero API-byte matches or multiple matches remain the blocking
`POLAND.EXTRACTION.OFFICIAL_PDF_AMBIGUOUS` residual.  The synthetic
`DU/2011/676` two-link witness and the existing byte-disagreement negative pin
the rule, so no link is silently discarded.

The affected gate passes Ruff, ty, ownership, boundary 47, Poland 323, and
release hygiene.  The refreshed benchmark
`.tmp/poland_replay_benchmark_after_auxiliary_pdf_selection_20260814.json`
retains 1,497 candidate pairs / 871 unique sources and 412 compiled pairs /
1,036 strict steps at zero strict replay residuals and rejections.  Its
aggregate operation account is unchanged at 3,403 operations / 2,551 applied,
474 lowering residuals, and 849 replay residuals (`0.249486`; operation
rejection `0.250367`), while blocking residuals fall to 2,015 and the account
records two auxiliary-PDF findings.  The source lane is therefore more
complete without changing replay authority (`replay_authorized=false`).
