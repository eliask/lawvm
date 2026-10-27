# Switzerland native multilingual frontend — implementation handoff

> **Status (2026-08-12):** The implementation tranche is complete under this
> non-normative handoff.  Source/alignment/dry-run, persisted-manifest
> hydration, evidence projections, and read-only CLI seams are exercised;
> replay remains deliberately blocked and no public schema is frozen.
> This document does not freeze a public schema, authorize replay, establish
> corpus coverage, or decide that any one Swiss language expression controls
> another. It records the implementation order and reliance gates for agents.
>
> **Inspected implementation base:** `feafb9eee6b113cf96fb5d32bd503e0e56eca291`
> on branch `lawvm.ch`, plus the uncommitted Switzerland tranche-1 files listed
> below. Implementation lanes must pin the eventual committed integration base,
> not this pre-handoff hash.
>
> **Corpus evidence point:** the resumed broad frontier remains epoch
> `20260811T162921Z` in `data/switzerland.farchive` and
> `data/switzerland/manifests/`. After the manifest-identity stability fix it
> rehydrated successfully, advanced to 10,305 cumulative requests, and stopped
> at a per-invocation request budget. The current status is
> `request_budget_exhausted` with `hydration_blocked=false`; it is resumable
> evidence, not a coverage percentage or replay claim.
>
> **Latest evidence:** targeted OC/CC cohorts live under
> `data/switzerland/epochs/20260812-*`; the broad resumable manifest is
> `data/switzerland/manifests/` and the latest targeted source-complete fixture
> remains under `data/switzerland/epochs/20260812-oc-2025-178-cohort-final/`.
>
> **Acquisition default:** the resumable `ch-corpus acquire` request budget is
> now 1,000,000 requests per invocation. The 10,305-request receipt below is a
> historical run made under the former 10,000-request default; the budget remains
> an explicit operator override and checkpoint stop, not an upstream quota.

**Continuation receipt (2026-08-12):** the resumed all-lane acquisition crossed
the former SPARQL locator conflict at 10,893 requests. The changed response is
now preserved at a content-addressed `...-revision-<sha256>.json` locator under
the same farchive epoch, with blocking `ch_sparql_snapshot_revision` evidence;
the crawler continued instead of overwriting bytes or stopping. A subsequent
resume prioritizes Official Compilation (`oc/`) source works before Classified
Compilation (`cc/`) versions, and the partial-bundle path now uses an indexed
abstract→version lookup rather than scanning every version for every dirty
transition. At the latest checkpoint observed during this continuation, 10,956
requests and 2,724 cached artifacts were accounted with `hydration_blocked=false`
and `stopped_reason=""` (active run). These are acquisition/evidence counts,
not replay authority or coverage claims.

**Latest live observation (2026-08-12):** the same capped all-lane process is
still active under `systemd-run` with `hydration_blocked=false` and an empty
`stopped_reason`; the frontier has advanced to 13,005 cumulative requests,
5,633 archived graph/source snapshots, and 3,951 cached artifact hashes. The
manifest has 11,713 rows and `data/switzerland.farchive` is about 306 MB. A
read-only XML census over the first 120 available artifacts parsed 118 files
across `de`, `fr`, and `it`, accounting for 511,348 source units (two files were
unreadable). This remains source/alignment evidence only: `replay_authorized`
and `authorizes_mutation` are both false, and the crawler has not made a broad
source-completeness or replay claim.

**Storage-class correction (2026-08-12):** artifact acquisition now derives the
Farchive compression bucket from the concrete media type: XML → `xml`, PDF/PDF-A
→ `pdf`, HTML → `html`; SPARQL result snapshots use `json`. The class is a
low-cardinality compression/dictionary key, not a legal-role or replay flag.
Existing `binary` blobs are not silently relabeled; the resumed worker uses the
format-shaped classes for newly stored bytes, and a separately recorded
migration handles only blobs with an unambiguous witness.

The legacy archive was explicitly reclassified from its artifact manifest under
`lawvm.ch.storage_class_migration.v1`: 3,580 XML blobs and 371 PDF blobs were
relabeled, with 9 binary blobs left untouched because no unambiguous manifest
witness exists. Farchive integrity verification passed before that old archive
was removed for the clean reset below; the active run does not use those bytes.
That migration changed compression metadata only.

**Clean-crawl reset (2026-08-12):** the old `data/switzerland.farchive` and its
storage-class backup were removed after the prior writer exited. The prior
266-MB manifest/checkpoint set was moved to
`data/switzerland/manifests.pre_reset_20260812`; the active manifest directory
is new and empty at launch. The replacement crawl is running under a 16-GB
`systemd-run` cap at epoch `20260812T193938Z`; its launch checkpoint had 12
requests, `ontology` complete, `hydration_blocked=false`, no stop reason, and
seven JSON/SPARQL blobs. A transient timeout was retained as typed evidence and
the same epoch was resumed with a 180-second timeout and bounded retries.

**Vocabulary-page correction (2026-08-12):** the first clean vocabulary pages
exposed an endpoint quirk: without a set-level projection, one binding was
returned 100 times in a page. The archived raw responses and
`ch_vocabulary_duplicate_row` receipts made the duplication observable; the
query now uses `SELECT DISTINCT` before the typed multilingual keyset cursor.
The change has a synthetic query regression and was resumed in the same epoch,
not by deleting or rewriting the earlier snapshots. After resumption the
frontier reached 48 requests and 714 typed vocabulary rows, with no stop reason
or hydration block. The run remains acquisition evidence only.

This plan is governed by `AGENTS.md` (incl. §5), `docs/AGENT_CLIENTS.md`,
`notes/LAWVM_PIPELINE_CONTRACT.md`,
`notes/CROSS_JURISDICTION_ARCHITECTURE.md`,
`notes/DISCIPLINE_GATES.md`, and
`notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md`. The source assessment and
initial Swiss scope are in `notes/pro_on_lawvm_ch_start_2026-08-11.md`.

## 1. Executive decision

Build Switzerland as **one legal work/event identity with three independent,
authoritative expression compiler lanes**:

```text
Fedlex Work / impact / legal-time subject
  ├── de expression: source -> parse -> payload -> dry-run -> timeline -> state root
  ├── fr expression: source -> parse -> payload -> dry-run -> timeline -> state root
  └── it expression: source -> parse -> payload -> dry-run -> timeline -> state root
                 \        |        /
                  typed n-ary alignment and admission account
                  (no preferred language; no merged state root)
```

“Native multilingual” means all of the following:

1. German, French, and Italian are separate `LegalExpressionRef` subjects.
2. Each expression has its own exact manifestations, source units, parse
   account, payload, replay state, timeline, findings, residuals, and roots.
3. A shared **admitted semantic effect** exists only after independent
   language-local candidates agree on the exact action, target, time, and
   compatible payload structure under a typed checker. The source/event
   occurrence and every blocked candidate remain visible before admission.
4. Payload text remains expression-local. There is no synthetic translated
   payload and no text-equality requirement.
5. Missing or divergent language evidence blocks the multilingual transition
   claim. Two-of-three agreement is not a majority vote.
6. Cross-language artifacts are evidence/accounting compositions. They never
   become a shared “multilingual legal state” or a portable replay permit.

The first provisional operation family remains **whole-article replacement**,
because it offers the smallest closed mutation boundary. It is provisional,
not selected by fiat: Work Package 1 must first produce a source-complete OC/CC
fixture cohort showing real positive and negative witnesses in all three
languages. If it does not, bank the source/alignment work and select the
simplest family the cohort actually supports.

## 2. What the acquired corpus actually establishes

The current run is useful for a Classified Compilation XML schema census and a
large non-claim transition inventory, but it is not yet a broad
source-complete amendment-transition corpus.

| Observed artifact | Epoch count / state |
| --- | ---: |
| Requests consumed | 10,305 cumulative; latest invocation ended at its bounded request budget |
| Archived graph/source snapshots | 5,220 |
| Cached / newly stored legal artifacts | 2,689 / 0 in the latest resume |
| Impact witnesses / inventory rows | 19,219 / 19,219 |
| Consolidation-version rows | 20,234 |
| Ontology rows | 500, explicitly page-capped |
| Vocabulary concepts / raw rows | 35 / 10,000, explicitly page-capped |
| Diagnostics / findings | 91,946 / 81,090 |
| Accepted inventory candidates | 0 |
| Transition candidates / bundles | 18,611 / 18,610 (all `source_complete=false`; current IDs reconcile) |
| Completed lanes / terminal state | impacts, ontology, versions, vocabularies / `request_budget_exhausted` |

The counter differences above are checkpoint/accounting mismatches that WP1
must reconcile, not quantities to average or silently choose between.

### Implementation/validation ledger (2026-08-12)

The first implementation tranche now owns the planned source/alignment/dry-run
waists in `src/lawvm/switzerland/`: typed work/expression/source records,
required-expression policy, lossless AKN token/source units, zero/one/many
source resolution, one DE/FR/IT parser per initial whole-article replacement
family, n-ary alignment/admission, expression-local lowering and dry-run,
timeline/agreement/effect-terminal accounting, source dossiers, strict-profile
gates, replay/evidence projections, and a bounded `ch-corpus census` command.
These objects report `replay_authorized=False`; no Swiss replay claim is open.

Validation receipts:

- real AKN census over the archived CC XML parses the DE/FR/IT sample
  losslessly (article-to-core-section mapping, original-byte token coverage,
  and no unknown elements in the sampled Fedlex vocabulary);
- an earlier real tiny `--lane all --limit 1` probe completed all five
  acquisition lanes with `requests=13`, `snapshots=7`, `artifacts_stored=6`,
  and `stopped_reason=limit_reached` under a 24 GiB `systemd-run` cap;
- the latest fresh tiny probe completed all five lanes with
  `requests=11`, `snapshots=5`, `artifacts_cached=6`, and
  `stopped_reason=limit_reached` under the same cap;
- the earlier full five-lane launch is checkpointed as epoch
  `20260811T210108Z` under `data/switzerland/epochs/`; it archived ontology
  plus the first vocabulary page, then was operator-stopped while the next
  upstream keyset request remained pending. Its state records
  `operator_stopped`, the incomplete frontier, and the control diagnostic;
- the prior `20260811T205242Z` attempt is retained as a typed
  `vocabulary_cursor_stalled` observation that motivated the multilingual
  label-aware cursor fix. These are acquisition observations, not coverage
  claims.

Focused Swiss tests (including synthetic multilingual cursor, admission,
terminal-account, dry-run, operator-stop, receipt/proof, evidence-projection,
CLI, resume, source-bound occurrence, and live-fixture verification witnesses)
pass; that initial tranche's suite was 71 passed under a 12 GiB
`systemd-run --user --scope` cap.  Affected CI is green for ruff, ty, boundary
guards, and the starter shard (144 passed, one skipped); it remains the
integration gate before any replay promotion.

#### Current tranche bank (2026-08-12, after the targeted OC/CC cohort)

The following implementation seams are now present and tested, with all
carriers retaining `authorizes_mutation=False` and
`replay_authorized=False`:

- `CHRenderedFormat`, explicit manifestation work/relation selection, and
  resolved enclosing-consolidation witnesses prevent URL-order or format-order
  choices.  Auxiliary ENG/ROH manifestations are retained as nonblocking
  `ch_auxiliary_manifestation_ignored` diagnostics; an unknown non-auxiliary
  language remains blocking.
- The source tree now normalizes nested AKN document/body wrappers only at the
  source→IR waist, maps AKN `article`/`title` names to core `section`/`part`
  address kinds, and records the `Art. 24`-style article-number normalization
  as a named source finding.  Token coverage remains byte-exact.
- The single DE/FR/IT modification parser family owns AKN `mod` references and
  quoted structures.  Target selection preserves all rejected clauses and can
  rebind a parser-local `section:<label>` candidate to an exact language-local
  nested address supplied by `CHSourceUnitIndex`; replay never broadens a path.
- Cross-language alignment/admission compares a stable target subject key
  (work + structural leaf), not translated ancestor labels, while lowering
  carries one exact target address per expression.  This keeps three roots and
  three state histories; it is not a majority vote or merged multilingual
  state.
- The production admission seam now requires a `CHSourceDossier`-bound
  `CHSourceBoundAdmissionRequest`: one exact impact identity, OC affecting
  work, CC target/version/date, all three archived OC manifestation URIs and
  modification-unit spans, the exact alignment/account universes, and the
  required-expression policy cells.  A source-free surface admission remains
  available for synthetic parser tests, but the production vertical uses the
  source-bound checker.  Cross-work, swapped-alignment, wrong-manifestation,
  incomplete-dossier, and missing-impact witnesses remain typed
  `blocked_occurrence_association` residuals; the admitted core now correctly
  records the OC affecting work while each realization retains its exact
  manifestation and artifact witness.  The evidence packet projects this
  binding without making it a permit.  This is evidence-only and does not
  authorize replay.
- Rendered HTML/PDF co-witness bytes are retained in `CHSourceDossier` without
  attempting XML parsing or turning a valid publication into an unreadable-XML
  failure.

Real source evidence is archived in
`data/switzerland/epochs/20260812-oc-2025-178-html/` and
`data/switzerland/epochs/20260812-cc-1984-1122-20250101-current/`.  The
production-path real regression parses the OC 2025/178 DE/FR/IT amendment,
binds CC article 24 through each language's translated ancestor path, admits
one exact occurrence, and applies three expression-local dry-runs with clean
mutation-boundary receipts (`tests/test_switzerland_real_vertical.py`).
The same real fixture now assembles a typed before/after/source bundle from
the archived 20250101 and 20250401 CC checkpoints; `CHSourceDossier` closes
all twelve DE/FR/IT source cells (including the retained rendered co-witnesses)
and emits three non-authorizing replay evidence rows with classified
observed-checkpoint agreement relations.  The full-state CC comparison is allowed to remain a
typed agreement residual; it is not used to rewrite replay.
The bounded all-lane acquisition probe was rerun under a 24 GiB systemd scope:
`requests=11`, `snapshots=5`, `artifacts_cached=6`, all five lanes completed,
`stopped_reason=limit_reached`, and no replay claim.
After manifest-hydration changes, a fresh post-change tiny all-lane probe also
completed all five lanes under the same cap (`requests=13`, `snapshots=7`,
`artifacts_stored=6`, one non-claim transition bundle, and
`stopped_reason=limit_reached`).  The resulting bundle remained
`source_complete=false` with explicit before/after/publication residuals; it
is acquisition evidence, not a promotion witness.
The final post-change tiny all-lane receipt is
`data/switzerland/epochs/20260812-tiny-final/manifests/`: all five lanes
completed, `requests=13`, `snapshots=7`, six content-addressed artifacts were
cache hits, one impact and one version were accounted, and the explicit
`limit_reached` stop left `authorizes_mutation=False` and
`replay_authorized=False`.  No acquisition process remains running.  The
shared archive is `data/switzerland.farchive` (approximately 94.4 MB at this
evidence point).
The current source census over the three OC XML witnesses reports 2,567 units,
`mod=84`, `quotedStructure=84`, languages `de/fr/it`, and no unknown elements;
the three CC current XML witnesses report 13,804 units, no unknown elements,
and only the named article-number/AKN-to-section findings.

The read-only replay audit now closes every distinct target label in the
source-complete fixture instead of dropping unsupported rows.  Under a 9 GiB
`systemd-run --user --scope` cap,
`uv run lawvm -j ch ch-corpus replay-audit` reports 20 target groups, 2
replayable groups, 0 replay errors (`0/2`), and 18 typed blockers.  `35b` is
an exact whole-article repeal and `35c` is an exact partial-article replay;
the latter carries the compare-only rules
`ch.replay_audit.editorial_metadata_only.v1` and
`ch.replay_audit.repeal_marker_shape.v1` for CC history-block/ellipsis shape.
`32d` remains explicitly blocked because its DE/FR quoted structures say
“Italian text only”; the parser emits
`ch.parser.{de,fr}.language_only_text.v1` rather than inventing a no-op or
mutating those language lanes.  The audit is evidence only and keeps
`authorizes_mutation=False` and `replay_authorized=False`; it is not a public
replay promotion.

A fresh full all-lane run was then started as a single worker under an 80 GiB
systemd scope in
`data/switzerland/epochs/20260812-full-live/manifests/`.  After observation it
was operator-stopped (no process remains): ontology completed, 75 vocabulary
rows were accounted, `requests_consumed=3`, and the checkpoint records
`stopped_reason=operator_stopped` plus
`ch_acquisition_operator_stop`.  This is a resumable acquisition receipt, not
a coverage or replay result.

To close the first source-completeness witness without pretending the broad
frontier was covered, the runner was resumed with an explicit OC source-work
selector and one manifestation cohort.  The final sequential, single-worker
epoch is
`data/switzerland/epochs/20260812-oc-2025-178-cohort-final/manifests/`:
18 SPARQL/file requests, six graph/version/source snapshots, 12 unique legal
artifacts, 24 typed impact witnesses, 73 version rows, and 12 append-only
bundle revisions.  The tracked fixture selects the sole complete revision
(`bundle_id=sha256:cc6e096ebe0769fe025596da4de80592470e8c6c8047eb584d3f9912f21e057c`)
and its exact transition key.  The fixture verifier rehydrates every nested
typed witness, checks all artifact IDs/digests/byte lengths against
`data/switzerland.farchive`, builds the normal source dossier, and confirms
the DE/FR/IT before/after/source cells.  It emits one semantic-equivalence-
proved `CHIdentityCrosswalk` per archived artifact only after those exact
digest checks.  Publication rows are content-ID
deduplicated; old incomplete bundle revisions remain in JSONL as evidence and
are not overwritten.  All selector and fixture checks ran under a 24 GiB
`systemd-run --user --scope` cap and retain
`authorizes_mutation=False`/`replay_authorized=False`.

The latest change-scoped CI gate passed ruff, ty, shard ownership, boundary
guards, and the starter shard (118 passed, one skipped).  Its tools CLI shard
reached 744 passed, 3 skipped, and 2 xpassed before the existing unrelated
catalog failures for
`no_fallback_payload_unmapped_target_kind` (Norway) and
`fi.timeline.exact_subitem_node_projection.v1` (Finland); no Swiss test or
Swiss rule was implicated.

A fresh affected gate after the live-fixture verifier landed again passed
ruff, ty, shard ownership, boundary guards, the Swiss starter shard (125
passed, one skipped), and the tools audit shard (401 passed, one skipped).  The
tools CLI shard stopped at three pre-existing catalog residuals after 746
passed, three skipped, and two xpassed:
`no_fallback_payload_unmapped_target_kind` (Norway),
`nz_chain_replay_archived_base_version_unavailable` (New Zealand), and
`fi.timeline.exact_subitem_node_projection.v1` (Finland).  These failures are
outside the Swiss paths; no Swiss test or Swiss rule failed.

The following former tranche blockers are now closed as typed, non-authorizing
seams: persisted JSONL rows are rehydrated and identity-validated before a
resume; the source profile has distinct before/after Classified Compilation
cells; each dry-run carries a core mutation-boundary proof beside its write
receipt and observed-write audit; replay evidence projects terminal rows,
independent expression roots, and optional observed-checkpoint agreements; and
the read-only `ch-transition`, `ch-source-tree`, `ch-diagnose-phase`,
`ch-dry-run`, and `ch-evidence` CLI surfaces are registered.  Resume tests
prove that impact/inventory rows are not duplicated.  These projections never
feed semantics back into replay.

The resumed broad manifest exposed one identity-evolution seam: an earlier
tranche hashed `resolved_consolidation_uri` and multilingual impact labels into
the impact ID.  Those are enrichment, not graph identity, so current
`CHImpactWitness` IDs exclude them.  Existing enriched rows are admitted only
through a named old→new crosswalk with semantic-equivalence evidence (the
fixture verifier records the impact and bundle migrations); malformed IDs
remain blocking.  This keeps the broad archive resumable without re-keying
legal subjects or deleting the old evidence.

The latest Swiss gate is 61 tests green; the capped affected gate is green for
ruff, ty, shard ownership, boundary guards, and the starter shard.  No Swiss
replay claim is opened by these acquisition or identity migrations.

The broad v0 manifest now contains 18,422 transition candidates/bundles, all
still non-complete and therefore zero source-complete transition bundles; a
deliberately targeted OC/CC cohort is now banked as one source-complete
transition: `data/switzerland/epochs/20260812-oc-2025-178-cohort-final/manifests/`
contains the exact bundle pinned by
`jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json` (21
impact witnesses, six unique OC XML/rendered publication witnesses, and
before/after classified XML in all three required languages).  This closes
the acquisition/source-completeness witness for the first slice, not the
promotion gate.  A reviewed Swiss whole-article claim profile and exact
before/after/CC agreement cohort are not approved; parser residuals and
source-pathology rows remain blocking; and the affected CI/integration gate
must be clear.  No parser residual, source gap, or oracle comparison may be
converted into replay authority while those rows remain open.

The broad non-claim ledger is now quantified rather than inferred from the
stop marker: every one of the 18,422 bundles retains typed missing-source
reasons (`ch_missing_public_xml`, all three publication XML/rendered gaps,
`ch_resulting_consolidation_unresolved`, and DE/FR/IT after-expression and
rendered-disagreement residuals); 16,681 also retain a missing-before-
expression residual and 596 a before-consolidation residual.  The frontier is
therefore an incomplete manifestation/source-evidence queue, not a parser or
replay failure.  Duplicate impact bindings now consume a bounded invocation's
row limit after cursor advancement, so a one-row resume probe cannot issue an
unnecessary follow-up request; this is pinned by the legacy-identity resume
regression.

#### Continuation tranche (2026-08-12, stopped-run and identity hardening)

The stopped-run path now assembles `transition_bundles.jsonl` from any valid
partial in-memory frontier before returning its resumable receipt.  The named
nonblocking diagnostic `ch_partial_bundle_checkpoint` records that assembly;
hydration failures still block assembly, and the resulting bundles remain
`source_complete=false`/non-authorizing.  A production-path operator-stop
regression proves that an impact present immediately before interruption is not
lost from the derived ledger.

`CHConsolidationVersion.version_id` is now intrinsic graph/time identity
(version URI, abstract, applicability interval, publication date).  Expression
artifact IDs remain nested evidence and may be enriched later without changing
the version or transition identity.  Legacy artifact-sensitive IDs are accepted
only through the named `ch_manifest_version_identity_crosswalk` diagnostic;
fixture verification emits explicit CC-version identity migrations with
semantic-equivalence evidence.  Existing source-complete fixture verification
continues to pass with those two CC crosswalks visible.

A one-request targeted impact probe for OC `2025/178` confirms the live query's
`legalResourceSubdivisionIsPartOf` witness resolves
`.../art_61a/20250401` to the exact enclosing CC version; no URI-suffix resolver
was added.  The broad v0 archive remains untouched and its unresolved rows stay
typed residuals until an explicit source-work refresh is run.

At this earlier identity-hardening checkpoint, the Swiss suite was 74 passed
under a 12 GiB systemd scope.  The latest
affected gate is green for ruff, ty, shard ownership, 47 boundary tests, the
starter shard (147 passed, one skipped), and release hygiene.  No replay claim
or mutation authorization is opened.

The shared frontier was then hydrated under an 8 GiB cap as a qualification:
`hydration_blocked=false`, 19,219 impacts, 20,234 versions, and 2,689
artifacts.  No artifact or semantic source row was fetched or changed; legacy
identity observations were conserved as typed diagnostics.  The earlier
`manifest_hydration_blocked` receipt is therefore historical, not the current
resumable state.  Hydration now indexes inventory rows by impact identity
(rather than scanning the accumulated list) and deduplicates repeated
diagnostic receipts across resumes.  The final Swiss suite is 75 passed; the
affected starter shard is 148 passed and one skipped, with all other affected
gates green.

The next WP3 alignment tranche is now landed locally.  `CHAlignmentSubject` is
a typed structural key (target work, explicit level, leaf kind, and leaf
label); translated prose, DOM/file order, source `eId`, and a preferred
language remain outside the grouping rule.  Each source-unit row now carries
its typed relation plus counterpart unit IDs and candidate proof references.
The n-ary partition exposes `exact`, `split`, `merge`, `missing`,
`ambiguous`, `blocked`, and `unchecked` rows without converting any of them
into replay authority.  `CHExpressionAlignment.to_jsonable()` and the
evidence packet project the explicit universes, members, rows, proof refs,
residuals, and both non-authorizing flags.  A two-unit DE split against one FR
and one IT unit produces DE `split` rows and FR/IT `merge` rows; divergent
targets produce `missing`, and unresolved/multiple candidate sets remain
`ambiguous`.

At the earlier alignment/status checkpoint, the Swiss suite was 83 passed under
a 12 GiB systemd scope.  The latest
Swiss-scoped portions of the affected gate are green for ruff, ty, shard
ownership, 47 boundary tests, and the starter shard (156 passed, one skipped).
The shared `tools_cli_debug` shard still stops on the pre-existing Finland
catalog residual `fi.timeline.exact_subitem_node_projection.v1`; no Swiss test
or Swiss rule failed.  The alignment
identity remains permutation-invariant over the three language-account input
orders, and split/missing rows remain non-admitting.  This tranche strengthens
the evidence partition only; it does not promote a replay claim.

The operator status surface now projects the resumable acquisition checkpoint
alongside the static capability report.  `ch-corpus status --json` exposes the
manifest directory, farchive path, epoch, cumulative request observation,
completed lanes, stop reason, hydration state (or an explicit unknown-field
residual for legacy checkpoints), and both non-authorizing flags.  Missing or
malformed checkpoint fields remain typed status residuals; status never
interprets a stop marker as coverage or replay authority.

The source-complete transition carrier now rejects a complete bundle whose
official publication artifacts are not bound to an impact's OC source work,
whose before/after Classified Compilation artifacts are not bound to their
exact version URI, or whose source-expression artifacts come from another
work.  These are source-contract failures with synthetic witnesses; the
existing real OC/CC fixture remains valid.  This closes a cross-subject
substitution path before dossier/admission, without changing replay scope.

The acquisition frontier now persists `hydration_blocked` on every checkpoint.
New runs therefore distinguish a cleanly hydrated stop from a hydration-blocked
stop in the status projection; old v0 checkpoints remain explicitly unknown and
carry `ch.status.frontier_field_missing:hydration_blocked`.  Malformed values
are rejected with `ch_frontier_checkpoint_invalid`, replaced by a fresh typed
frontier, and retained as a diagnostic rather than crashing construction.  The
status projection also distinguishes a malformed present hydration value
(`ch.status.frontier_field_invalid:hydration_blocked`) from a missing legacy
field, and human-readable status prints `hydration: blocked|clear|unknown`.

The original broad epoch's stored legal artifacts were all `classified_xml`:
890 complete `de`/`fr`/`it` resource groups plus one one-language resource;
that manifest had 890 German, 891 French, and 890 Italian XML artifacts.  The
later targeted epochs add the OC 2025/178 XML+HTML triplet and selected CC
current XML triplets described above.  These are strong structure/source
witnesses, not evidence that a general OC/CC transition cohort or before/after
bundle is complete.  The archived uncompressed artifact-byte total for the
original broad epoch is 489,408,869 bytes.
The one incomplete resource is CC
`1983/1205_1205_1205/20110401`, for which only French was acquired.

The parser waist now preserves bounded suffixed article labels such as
`32dbis`, `32eter`, and `35bbis` in all three language lanes.  A shared
single-pass article-reference scanner closes German `und`, French `et`, and
Italian `e`/comma sequences; real clauses such as `Art. 35b und 35bbis` are
therefore emitted as the typed residual
`ch.parser.<lang>.target_ambiguous` with no target or payload candidate.  The
suffix classifier is explicitly bounded (`{0,12}` letters), compiled through
the regex-safety prefilter, and covered by a long near-miss/conjunction timing
regression.  The archived OC 2025/178 vertical now proves exact `32dbis`
resolution plus non-admitting multi-target rows in DE/FR/IT.  This closes a
source-language truncation path without widening replay authority.  The full
Swiss suite at this checkpoint is 97 passed and the starter shard is 170
passed, one skipped, under 12 GiB `systemd-run` scopes.

The acquisition graph repair tranche now binds the vocabulary endpoint's
`ORDER BY` to the complete multilingual cursor key (scheme, concept, notation,
label language, label), so a resumed page cannot silently cross a language row
boundary.  The impact query retains an unbound `historicalImpact` row for the
typed `ch_historical_flag_unresolved` inventory finding.  Version hydration no
longer chooses the earliest publication when one version URI carries
conflicting applicability/publication bindings; it emits
`ch_version_binding_ambiguous` and leaves that version unresolved.  The
source-bound admission guard independently rejects unresolved historical,
information-source, impact-type, or target-subdivision metadata before an
occurrence can be associated.  These are conservation and claim-boundary
repairs only; no replay permit or source-completeness claim is widened.  The
affected CI gate is green for ruff, ty, shard ownership, 47 boundary tests,
the 170/1 starter shard, and release hygiene.

The zero accepted rows are explained, not mysterious:

- all 19,219 impact rows currently have an unresolved impact-type label;
- all 19,219 currently lack typed target-subdivision type/label fields;
- 485 also report an unresolved resulting consolidation;
- the broad vocabulary query reached unrelated schemes before the impact-type
  scheme because it is capped and not keyset-paginated;
- the original broad-epoch `_impact_from_row` projection assigned
  `target_subdivision_type=None`, `target_subdivision_label=None`, and no
  resolved vocabulary label by construction; the current targeted query keeps
  those fields and a multilingual impact-type label set as typed evidence;
- the manifestation lane sorts a combined backlog of historical CC versions
  and OC source works, so the 10,000-request budget was spent on CC history
  before the in-scope OC source cohort;
- `impactConsolidatedBy` is retained as an exact raw resource URI and the
  targeted query now records the enclosing version when
  `legalResourceSubdivisionIsPartOf` proves it; missing/ambiguous enclosing
  paths remain residuals rather than URI-suffix guesses.

Additional conserved corpus irregularities are implementation fixtures, not
noise to filter away:

- 11,717 `ch_missing_public_xml` diagnostics cover 1,797 distinct, primarily
  historical CC versions across the required languages;
- the broad epoch's 1,770 `ch_manifestation_language_unresolved` rows are
  auxiliary ENG/ROH manifestations; the current candidate filter distinguishes
  them as nonblocking `ch_auxiliary_manifestation_ignored` rows rather than a
  missing required DE/FR/IT expression-policy cell;
- 16 version rows have invalid intervals and nine impact bindings are
  duplicated;
- impact dates extend into the future through 2040, so publication order or
  newest-version selection would contaminate legal-time state.

A second important corpus fact is that `impact_date >= 2022-05-30` does not
imply the affecting OC publication itself was published after the XML boundary.
The current impacts include older OC works with later effective dates. Initial
replay scope must therefore require an actually available OC XML source, not
use the effective-date filter as a proxy for source format.

### Consequence

Do not begin by writing a Swiss grafter against these 19,219 rows. First repair
the derived graph joins and acquisition priority, then curate a small exact
transition cohort. The existing archive bytes are valuable and must be reused;
no repair should discard or overwrite the v0 evidence.

## 3. Architectural inheritance from Finland

Finland supplies useful generic owners and useful warnings.

### Reuse these owners

- `lawvm.core.expression_account.LanguageTag`: open language identity.
- `LegalWorkRef` and `LegalExpressionRef`: expression identity is exactly work
  plus language.
- `ExpressionBuildContext`: grammar/build/source-lane provenance is not
  expression identity.
- `ExpressionAddressRef`, `SourceNodeOccurrenceRef`, and
  `AddressRealization`: source occurrence, legal address, and expression stay
  distinct.
- `CanonicalEffectOccurrenceCore` and `ExpressionEffectRealization`: a neutral
  effect occurrence with expression-local payload/provenance realizations.
- `LegalStateCoordinate`, `KeeperSnapshotCoordinate`, and
  `SourceObservationCoordinate`: legal time, keeper version, and acquisition
  observation are separate clocks.
- `ExpressionStateValue`, `ObservedStateClaim`, `ReplayedStateClaim`, and
  `ExpressionStateAgreement`: observed CC text and replay-derived state remain
  independent claims.
- `lawvm.core.expression_policy`: role-aware required-expression policy with
  typed citations, explicit conflicts, and reviewed-versus-strict activation.
- core canonical intents, `tree_ops`, timelines, replay conservation,
  mutation-boundary proofs, findings, and phase results.
- `lawvm.ingest.parallel_text_witness` for evidence-only invariant-token checks.

Use these Finland tests as patterns:

- `tests/test_fi_expression_source_access.py`: load-order independence,
  cache isolation, no missing-language fallback, expression-local oracle/PIT
  selection;
- `tests/test_fi_source_model.py`: typed language witnesses and no raw-XML
  semantic reach-back;
- `tests/test_fi_document_invariants.py`: source `eId` is not legal identity,
  duplicate nodes stay accounted, flat projections cannot drop nodes;
- `tests/test_fi_parallel_address_align.py`: total alignment partition,
  symmetry, collision handling, split/merge/one-sided rows;
- `tests/test_fi_parallel_snapshot_events.py`: snapshot/event binding and
  unresolved or multi-event states;
- `tests/test_parallel_corpus_determinism.py`: serial/parallel byte identity.

### Do not copy these Finland compromises

`src/lawvm/finland/expression_lane.py` currently supports a bounded lane in
which Finnish supplies operation-clause semantics and Swedish may supply the
payload body. That is useful migration infrastructure for Finland; it is not
the Swiss authority model. Switzerland must parse DE, FR, and IT independently.

`ParallelAddressBinding` in `core.expression_account` is also RC0 and hardcodes
FI/SV sides. Do not squeeze Switzerland into it, and do not casually add a
duplicate general core ontology. Work Package 0 must adjudicate one of two
additive paths:

1. generalize the existing core owner to n-ary expression members with a
   versioned crosswalk and retain the FI/SV facade; or
2. introduce a clearly transitional jurisdiction-local `CHExpressionAlignment`
   that uses existing core expression/address refs, has no replay authority,
   and carries an explicit promotion/deletion trigger once FI and CH prove the
   shared n-ary shape.

The second path is the conservative default until the core owner decision is
reviewed. A Switzerland lane must not independently modify an authority-bearing
core carrier.

## 4. Identity and temporal model

### 4.1 Work, expression, resource, manifestation, exemplar

Keep these identities distinct:

```text
Fedlex abstract Work URI
  -> language Expression URI
    -> format Manifestation URI
      -> exact current/previous exemplar URI + retrieved bytes + SHA-256

Fedlex consolidation abstract Work URI
  -> applicability-dated legal-resource/version URI
    -> language Expression URI
      -> Manifestation -> exemplar bytes
```

The exact Fedlex ELI Work URI is the external source identity. Add one tested,
one-to-one adapter to `LegalWorkRef`; do not derive identity from a citation,
systematic-collection number, XML label, URL sort order, or `eId`. Store the
exact external URI alongside the core ref so the codec is reversible.

Current `CHArtifactWitness.work_uri` can contain either an abstract OC work or
an applicability-dated CC resource because it records the resource passed to
the manifestation query. Do not silently change v0 semantics. Introduce a v1
source-record carrier that names both:

```text
abstract_work_uri
legal_resource_uri                 # version/publication resource queried
expression_uri
manifestation_uri
exemplar_uri + relation
artifact_digest + archive locator
```

Emit a v0-to-v1 crosswalk after checking semantic equivalence. The v0 manifest
remains immutable evidence.

Expression identity is derived as `<LegalWorkRef>@<LanguageTag>`. Parser
profile, AKN schema profile, acquisition lane, version resource, manifestation,
and exemplar are provenance or coordinates, never expression identity.

### 4.2 Source-unit and legal identity

Source nodes and legal provisions are not the same identity.

- A source occurrence ID is bound to an exact artifact digest plus a canonical
  byte/token span and stable source discriminator.
- A unique publisher `eId` may be retained as a discriminator inside one exact
  artifact, but it is never cross-version or cross-language legal identity.
- XML traversal ordinal and lxml object identity are locators only. If no
  intrinsic/canonical-span discriminator exists, emit `identity_unresolved`.
- Legal addresses come from typed structural kinds, normalized labels, and
  parent scope. Duplicate/colliding addresses remain separate source
  occurrences and block exact target resolution; no sibling disappears.
- Cross-language address alignment is a typed relation, not shared node
  identity.

### 4.3 Four clocks, not one date

Retain separately:

1. OC enactment/publication metadata;
2. resolved legal effect/applicability time;
3. CC keeper version/applicability interval and publication time;
4. artifact acquisition/observation time.

Never select `/latest`, the newest publication date, or an opaque keeper tag as
legal point-in-time state. Bind a CC snapshot to legal time with a typed status
such as exact single event, no-semantic-change republication, multi-event,
unresolved, or contradicted.

### 4.4 Transition and occurrence identity

Preserve the raw `impactConsolidatedBy` resource separately from its resolved
enclosing version. The transition grouping key is:

```text
(target consolidation abstract work,
 resolved resulting consolidation version,
 resolved applicability date)
```

All impacts for that group must be accounted before replay. Effect occurrence
identity derives from stable graph/source discriminators—impact URI, exact
source-unit IDs, construction family, exact target subject, and effect time—not
an `expr#N` or list order.

Same-day non-commutative effects are ambiguous unless an explicit precedence
rule proves order. For the first family, require singleton transitions or
provably disjoint/commutative target sets; preserve all other groups as typed
blocked candidates.

## 5. Required expression policy

Keep source availability and legal requirement policy type-distinct:

1. `CHRequiredExpressionSourceProfile` is a non-authorizing acquisition and
   completeness profile. It says which DE/FR/IT source cells the current
   frontend profile needs in order to make a clean group claim.
2. `src/lawvm/switzerland/expected_expression.py` is the Swiss-local legal
   requirement registry over `lawvm.core.expression_policy`. Its results need
   authority citations and reviewed/strict status.

A convenience constant such as `CH_SUPPORTED_LANGUAGES` is parser/acquisition
metadata only. It must not become legal authority, manufacture an
`ExpressionRequirementResult`, or convert strict `UNKNOWN` into `required`.

The legal registry must evaluate independent
`(work, expression_role, language)` cells. At minimum distinguish:

- authentic enacted OC text;
- mandatory publication/rendered co-witness;
- keeper CC checkpoint;
- correction/rectification notice;
- official or auxiliary translation.

The initial non-authorizing federal-domestic source profile asks for `de`, `fr`,
and `it` OC and CC claim surfaces. Romansh and English remain separately
accounted auxiliary cells unless an authority-backed legal rule gives them a
different role. Encode the supporting official citation and proposition on
every legal rule. Start legal rules at `reviewed`, not `approved_for_strict`,
until the owner/legal review ratifies their exact scope and effective interval.
In strict evaluation, an unmatched or unapproved legal cell is `unknown`,
never silently required, exempt, or present.

Missing one required language blocks only claims whose scope requires that
language group. It does not erase the other expressions or silently substitute
one of them.

## 6. Canonical Swiss waists

Planning names below are not public schema freezes. Before adding a type, search
for and reuse the existing owner. Every stage result carries
`value + evidence + residuals + findings + coverage + authority`.

| Phase / waist | Input | Output | Key conservation / authority rule |
| --- | --- | --- | --- |
| Acquire / source identity | exact Fedlex request and lane | `CHArchivedSourceArtifactV1` + raw snapshot | bytes and metadata only; no semantics |
| Clean / source record | archived bytes + graph facts | `CHSourceDossier` | every required expression/artifact cell has a terminal status |
| Parse / token structure | one exact XML artifact | `CHTokenTape` + lossless `CHSourceDocument` | every element, attribute, text/tail span is owned, benign, or residual |
| Extract / source syntax | typed source document | affected-law blocks, clause units, payload units, temporal units | no lxml object escapes; no operative span disappears |
| Normalize / language surface | language-local typed units | `CHLanguageSurfaceAccount` | normalization is witnessed and cannot authorize replay |
| Elaborate / claim set | surface AST + graph target candidate + source tree | `CHLanguageOperationCandidate` or typed residual | one parser per language/family; candidate only |
| Cross-expression admission | DE/FR/IT candidate accounts + alignment + source policy | `CHCrossLanguageOperationAdmission` | no majority vote; exact subject/action/time and compatible shape required |
| Lower / canonical op | admitted occurrence + one expression realization | expression-local closed `LegalOperation`/intent | payload remains language-local; no unresolved hints |
| Dry-run / apply receipt | exact expression base head + phase-local request | candidate state + receipt + observed-write audit + mutation proof | per-expression exact subject/state admission; no portable permit |
| Timelines | admitted occurrences + receipts | three expression timelines and roots | shared occurrence IDs, independent text states |
| Adjudicate | replayed/observed expression states | per-expression agreement + cross-expression residual account | CC and other expressions are fallible comparison surfaces |
| Emit | committed dossier | deterministic projections/certificates | projections are re-derivable and never replay input |

### 6.1 Source dossier

`CHSourceDossier` should contain typed tuples, not dynamic mappings crossing a
phase boundary:

```text
transition subject
impact witnesses and exact raw snapshot roots
resolved target abstract work and target subdivision candidate set
raw consolidated-by resource and resolved enclosing version proof
OC expression cells for de/fr/it (XML + rendered)
before-CC expression cells for de/fr/it
after-CC expression cells for de/fr/it
expression-policy results
artifact/source coverage account
source findings and residuals
```

One source-complete simple transition normally needs three OC XML, three OC
rendered co-witnesses, three before-CC XML, and three after-CC XML artifacts,
plus graph/vocabulary/ontology snapshots. Multiple affecting OC publications
increase the source cells; do not collapse them.

### 6.2 Expression-local surface candidate

Each `CHLanguageOperationCandidate` must carry:

```text
language and expression ref
source manifestation/unit/span IDs
impact/source-event association
construction family and parser rule ID
typed action
typed target work + explicit-level LegalAddress candidate set
typed temporal surface and derivation
payload source unit and structure account
source excerpt for unresolved text
candidate disposition and blocking residual IDs
```

It has no replay-authorized flag that a later phase may trust. It is evidence
input to admission.

### 6.3 N-ary alignment

The canonical Swiss alignment must not encode German as the left or reference
side. A planning shape is:

```text
CHExpressionAlignment(
    work_ref,
    legal_time_or_snapshot_scope,
    member_universes=(
        CHExpressionAlignmentUniverse(de_ref, source_unit_ids, addresses),
        CHExpressionAlignmentUniverse(fr_ref, source_unit_ids, addresses),
        CHExpressionAlignmentUniverse(it_ref, source_unit_ids, addresses),
    ),
    members=(
        CHExpressionAlignmentMember(de_ref, addresses, member_status),
        CHExpressionAlignmentMember(fr_ref, addresses, member_status),
        CHExpressionAlignmentMember(it_ref, addresses, member_status),
    ),
    relation,              # exact | split | merge | missing | kind_mismatch |
                           # collision | ambiguous | unresolved
    basis,
    proof_refs,
    residual_ids,
)
```

Serialization order may be canonical `de, fr, it`; control flow and identity
must be permutation-invariant. Pairwise views are projections from this n-ary
account, not three rival sources of truth.

The carrier must include the explicit per-expression source-unit/address
universes being aligned. Every universe member appears exactly once in a typed
partition row: `matched`, `split`, `merge`, `missing`, `collision`,
`ambiguous`, `blocked`, or `unchecked`. A list of matched rows plus a count is
not a conservation proof, and an alignment object without its universes is
invalid.

Alignment may use:

- exact Work/Expression/Manifestation graph identity;
- typed source-language metadata;
- exact version/legal-time binding;
- typed structural kind and language-local normalized legal label;
- typed parent path;
- explicit Fedlex subdivision relations and source references.

Alignment may not use translated prose equality, similar text length, DOM
position, file order, a German anchor, or source `eId` equality as legal
identity. Same canonical address is a structural alignment fact, not proof of
semantic equivalence.

### 6.4 Cross-language operation admission

Use a closed disposition enum. Suggested states include:

```text
admitted
blocked_source_incomplete
blocked_required_expression
blocked_occurrence_association
blocked_action_divergence
blocked_target_divergence
blocked_time_divergence
blocked_payload_shape_divergence
blocked_alignment_ambiguous
blocked_same_moment_conflict
blocked_parser_residual
manual_frontier
unsupported_family
```

Admission requires all of these:

1. the exact source/event occurrence is common and proved;
2. each required expression was independently parsed by its owning parser;
3. action family agrees exactly;
4. target work, level, and address correspond under a typed alignment;
5. effect time agrees or has a named shared-instrument derivation on every
   expression realization;
6. each payload is owned by the exact clause and structurally valid for the
   action;
7. payload structures are compatible for the family without requiring text
   equality;
8. no blocking source, parse, identity, alignment, or precedence residual is
   in scope.

The result admits a **shared occurrence core plus three expression
realizations**. It must not choose one language's payload or parse as canonical.
At the apply seam, exact-state phase-local admission is still required. This
cross-language account is not a serialized capability.

Before the parser fan-out, WP4 must specify the typed result contract that WP6
will implement. `CHCrossLanguageOperationAdmission` (or a separately reviewed
core extension) must carry the language-independent occurrence ID, action,
exact typed target, effect time, required-expression result set, alignment
proof refs, and exactly one expression realization for every admitted
expression. `CanonicalEffectOccurrenceCore` alone is insufficient because it
does not own action, target, or alignment semantics; comparison-only parallel
projections are also insufficient and can never authorize replay. The
admission object is a phase-local result bound again at the exact apply state,
not a portable or author-carried permit. Blocked language-local candidates and
their dry-run evidence remain in the dossier even when no clean group is
admitted.

## 7. Acquisition and corpus repair before semantic coding

### 7.1 Preserve and version the current epoch

- Treat the current JSONL files as an immutable v0 epoch observation.
- Do not append a logically new epoch into the same derived row set without an
  explicit epoch/run identifier and deduplication account.
- Continue storing exact bytes in `data/switzerland.farchive`; keep derived
  epoch outputs under `data/switzerland/`.
- Build v1 manifests from the existing raw snapshots and targeted gap-fills.
- Record every v0-to-v1 identity/status crosswalk and reject collisions.

### 7.2 Fix graph acquisition in this order

1. **Relevant vocabulary closure.** Query the exact schemes/concept URIs
   referenced by impact rows first, especially impact type, information source,
   subdivision type, legal-resource type/genre, language, and format. Then run
   deterministic keyset pagination for the broader vocabulary census. Every
   page has `ORDER BY`, cursor state, snapshot digest, and a visible cap row.
2. **Ontology closure.** Snapshot the official JOLux ontology artifact if
   available and separately record the exact predicates used by production
   queries. A 500-triple arbitrary page is a census sample, not ontology
   closure.
3. **Impact enrichment.** Extend the impact query/derived join to retain target
   subdivision class/type and label through typed graph properties. Do not parse
   `/art_61` or another URI suffix to invent the label.
4. **Resulting-version resolution.** Resolve a raw `impactConsolidatedBy`
   subdivision/resource to its enclosing applicability-dated consolidation
   version with an explicit path proof. Preserve unresolved/multiple candidates.
5. **Domestic-scope classification.** Resolve legal-resource genre/taxonomy and
   account separately for domestic federal law, treaties, cantonal
   constitutions, and unknowns. URI prefix alone is not the scope proof.
6. **Source-format classification.** Determine actual OC XML/rendered
   availability. A later impact date is not a source-XML witness.
7. **Priority scheduling.** Fetch source-complete candidate OC works first,
   followed by only their needed before/after CC versions. Broad historical CC
   schema sampling remains a separate lane with its own budget.

Every manifestation, source-version, and resulting-version join must use a
typed zero/one/many resolver. Zero candidates and multiple candidates retain
the complete candidate set and emit blocking diagnostics such as
`ch_manifestation_candidate_ambiguous` or
`ch_source_version_binding_ambiguous`. Lexicographic-first `sorted(...)[0]`,
`next(...)`, and a direct map lookup that silently chooses or drops a candidate
are forbidden at these joins. Replace the current occurrences of those shapes
in `corpus_acquisition.py`; do not preserve them as compatibility behavior.

### 7.3 Network discipline

Retain one conservative network worker and an explicit delay until measured
latency/429 evidence justifies more concurrency. Use per-lane request budgets,
bounded retries with typed 403/429/5xx outcomes, and deterministic resumable
cursors. The CLI budget is per invocation; the checkpoint's cumulative request
count is evidence only and must not consume the next invocation's allowance.
While a run is active, the checkpoint clears the prior stop marker; the final
receipt writes `complete`, `limit_reached`, or a typed stop reason. A budget
stop is an incomplete frontier, never “complete.”

### 7.4 Fixture cohort gate

Produce a checked-in fixture manifest (locators + hashes + expected roles, not
invented legal facts) for roughly 12–20 transitions including:

The first banked manifest currently pins one source-complete transition and
retains the other targeted bundle revisions as typed incomplete evidence.  The
remaining 11–19 rows below are a WP1 expansion target; do not label the current
single fixture as broad transition coverage.

- Fedlex OC 2025/178 as an acquisition/assembly witness, without assuming its
  operation family before parsing. A concrete graph row is
  `.../oc/2025/178/legal-analysis/LegalResourceImpact/2`, targeting article 61
  of CC `1984/1122_1122_1122`, effective 2025-04-01, with impact type URI
  `.../vocabulary/impact-type/1`. The corresponding after-CC
  `1984/1122_1122_1122/20250401` DE/FR/IT XML triplet, before-CC `20250101`
  triplet, and OC XML/rendered triplets are now archived and pinned in the
  source-complete fixture; the operation family remains unpromoted until its
  clauses are independently parsed and admitted;
- at least two real candidates for the proposed first family;
- one insertion and one repeal candidate retained as unsupported until their
  family is implemented;
- one same-date multi-impact group;
- one current/previous exemplar case;
- one missing-language or malformed source case;
- one correction/rectification coincidence;
- one conditional/delegated commencement case;
- one cross-language structural divergence;
- one older OC source lacking XML.

Every row has a terminal source disposition. At least one fixture must fire
each current blocking gate through the production path.

## 8. Akoma Ntoso source model

### 8.1 Schema census

Use the acquired CC triplets for a bounded, memory-capped census and add the
targeted OC cohort before freezing any grammar. Stratify by OC/CC, language,
year, document kind, size, and presence of headings, lists, tables, annexes,
notes, footnotes, prior exemplars, and unknown markup.

Emit:

```text
namespace/schema-profile counts
element/attribute inventory
unknown-element and unknown-attribute rows
text/tail/span coverage
source-ID presence, uniqueness, and collision rows
source-ID stability observations across versions/languages
structural kind and label shapes per language
table/annex/note/reference shapes
cross-language address-alignment account
XML/rendered comparison account for the OC fixture cohort
```

This census is evidence, not a parser coverage claim.

The first bounded 60-artifact sample (20 per required language) already gives
a useful starting hypothesis: all parsed successfully as AKN 3.0 with
`{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}akomaNtoso` containing one
direct `act`. Fedlex extension attributes used `http://fedlex.admin.ch/` and
`xml:lang`. Frequent structures included `article`, `paragraph`, `item`,
`blockList`, `level`, `chapter`, `title`, `section`, `part`, `table`/`tr`/`td`,
`authorialNote`, `ref`, `heading`, `num`, and `content`. This sample supports a
single AKN-profile starting adapter while requiring typed structural variants;
it does not prove the remaining 2,611 artifacts or any OC artifact share the
same profile.

### 8.2 Lossless ingest boundary

Implement the Swiss AKN adapter in `src/lawvm/switzerland/source_tree.py` and
related local types. lxml may exist only inside acquisition/ingest and
oracle/projection adapters. Post-ingest parse, normalize, elaborate, lower,
replay, and timeline code consumes typed source units, token spans, IR nodes,
indexes, and diagnostics—never lxml nodes or a raw XML fallback.

Parse every corpus artifact through
`lawvm.core.xml_parse.parse_corpus_xml(xml_bytes, recover=False)`. A known-broken
artifact may enter a separately named recovery lane, with its pathology and
recovered bytes/tree accounted; the production default never silently enables
recovery. Build `CHTokenTape` from the original bytes alongside the hardened
tree so comments, namespace spelling, CDATA/entity syntax, attributes, text,
and tail boundaries have a lossless partition/coverage proof. Raw
`etree.fromstring`, `itertext()`, or a rendered string cannot provide semantic
spans or totality evidence.

The source model must preserve:

- namespace/local element name and all attributes;
- exact artifact and source-span witness;
- `num`, heading, content, inline structure, text and tail ownership;
- tables, annexes, forms, notes, footnotes, and unknown markup;
- source occurrence identity and source `eId` witness;
- language, document role, Work/Expression/Manifestation provenance;
- child ordering as source evidence, without making position intrinsic identity;
- typed indexes with explicit zero/one/many lookup results.

Unknown markup survives as a typed source unit or residual. The adapter must
never flatten first and recover legal structure later. Parsed source trees are
immutable; all legal mutation goes through core `tree_ops` on `IRNode`.

Core `IRNodeKind` has no `ARTICLE`. For the first Swiss profile, map an exact
AKN `article` through the named jurisdiction-local ontology-normalization rule
`ch.source.akn_article_to_section.v1` to core `IRNodeKind.SECTION` and a
`LegalAddress` path element with kind `section`. Preserve the original AKN kind,
label, source `eId`, and source-unit ID as evidence. Emit a typed mapping
observation/coverage proof; emit a blocking finding for any incompatible or
unmapped structure, which strict mode rejects. Do not invent a Swiss core node
kind or target by raw `eId`; changing the core ontology requires a separate
cross-frontend owner review.

If any cache keys on a parsed source root, register it with the root-cache
eviction lifecycle and evict it in `finally` after the artifact's final effect.

## 9. Language-local parsing and payload ownership

Land the shared surface carrier before the language parsers. Suggested local
layout:

```text
src/lawvm/switzerland/amendment_surface.py
src/lawvm/switzerland/parsers/de.py
src/lawvm/switzerland/parsers/fr.py
src/lawvm/switzerland/parsers/it.py
src/lawvm/switzerland/payload_surface.py
```

Each language/family has exactly one canonical parser. The three parsers share
the output schema, not a bag of language words and not a single dominant
grammar. A lexical coordinate scanner may be shared when the token shape is
actually shared; legislative verbs, syntax, and drafting idioms remain local.

For each construction family:

- name the grammar/family before implementation;
- use a single-pass recognizer when the family would otherwise require three or
  more overlapping regex variants;
- use module-scope `compile_classifier_regex` only for true predicates and
  prefilters;
- preserve the full candidate set and source spans;
- emit typed residuals with a 300–400 character clause excerpt;
- recognize unsupported operation-shaped clauses so they are counted;
- keep shadow recognizers observation-only with explicit parity and deletion
  criteria;
- never let a raw-text fallback in elaboration/replay re-decide a parser miss.

Payload ownership comes from the exact OC clause/affected-law block and its
typed payload units. Adjacent CC diffs may diagnose or verify the result; they
never supply the operation or payload.

## 10. First family: guarded vertical slice

The provisional first vertical slice is one whole-article `REPLACE`:

1. identify the OC affected-law block in each expression;
2. parse one whole-article replacement clause independently in DE/FR/IT;
3. bind each graph target candidate to the language-local clause target;
4. extract exactly one language-local replacement article payload;
5. prove the n-ary target alignment and cross-language admission;
6. lower three closed operations tied to one shared occurrence core;
7. dry-run each against its exact immutable before-CC expression state;
8. emit three write receipts, observed-write audits, and mutation-boundary
   proofs;
9. compare each candidate after-state to its exact after-CC expression;
10. emit the n-ary effect/residual account;
11. enable the family in actual replay only after its promotion gate passes.

The supported profile is deliberately narrow:

- one whole article target;
- exact coverage;
- no facet or partial payload;
- fixed effect date;
- no move/renumber/lineage effect;
- no correction coincidence;
- singleton or proved-disjoint same-day group;
- all three required expression sources and exact before/after states present.

Anything outside the profile raises/emits
`ch_unsupported_operation_profile` or a more specific residual. Do not widen
the first carrier to anticipate every future family.

### Family promotion gate

Promotion requires:

- a synthetic positive and nearby negative in each language;
- real source-complete positive witnesses in the frozen cohort;
- parser residual, strict-mode, no-leak, and production guard-liveness tests;
- exact source-unit and target-address evidence;
- predicted node-level change on the minimal reproduction;
- per-expression mutation-boundary proof with no undeclared path;
- per-expression observed/replayed comparison with every residual classified;
- complete n-ary admission and totality accounts;
- saved-run comparison with every regression above the declared threshold
  investigated;
- adversarial Codex/sol review iterated to clear on admission/apply code.

Oracle agreement is a guard, not the objective. A CC discrepancy may classify
as LawVM defect, manual frontier, source pathology, compare-shape/editorial
residue, or oracle-suspect. It must never silently rewrite replay.

## 11. Replay, timelines, and public composition

Replay consumes the admitted expression-local operations only. It does not
parse prose, reinterpret graph labels, infer a missing language, or consult the
after-CC diff for semantics.

Each expression produces independently:

```text
base ExpressionStateValue
ApplyResolvedOpRequest bound to exact state head
WriteReceipt + ObservedWriteAudit + MutationBoundaryProof
replayed ExpressionStateValue
ProvisionTimeline / migration events
ReplayedStateClaim
ExpressionStateAgreement against observed after-CC state
```

The group product contains three component roots and separate address, effect,
and residual account roots. It contains no `multilingual_state_root`.
Persistence/publication of a clean group result happens only when all required
components have terminal checked statuses. Partial branch results remain
visible evidence; they do not masquerade as a clean group.

Moves, renumbers, reparenting, label rebirths, and correction events remain
unsupported until explicit migration/lineage semantics are implemented and
tested. No address rekey may pretend identity continuity.

Expression-scoped certificates follow the versioned design in
`notes/CERTIFICATE_EXPRESSION_SUBJECT_DESIGN_V1.md`; do not modify
`lawvm.certificate.v0` or publish v1 from synthetic fixtures alone. A future
Swiss composition should reference three separately checked expression
certificates plus n-ary address/effect/residual accounts.

## 12. Invariant and finding catalogue

These are stable planning rule IDs. Register only when a production producer,
enforcement disposition, and fire drill land together.

| Rule ID | Meaning | Strict behavior |
| --- | --- | --- |
| `ch.source.totality.v1` | every acquired artifact/source unit is accepted, benign, residualized, rejected, or a violation | block unowned input |
| `ch.source.graph_identity_exact.v1` | Work/resource/expression/manifestation/exemplar identities and crosswalk are exact | block ambiguous/colliding crosswalk |
| `ch.source.relevant_vocabulary_closed.v1` | every load-bearing concept URI resolves in the pinned snapshot | block unknown concept |
| `ch.source.resulting_version_binding.v1` | raw consolidated-by resource resolves to one exact version | block zero/multiple candidates |
| `ch.scope.domestic_federal.v1` | every corpus row has a typed domestic/treaty/cantonal/unknown disposition | block scope unknown for replay |
| `ch.expression.required_languages.v1` | DE/FR/IT requirement and presence cells are total; no fallback | block required missing/unknown cell |
| `ch.expression.identity_derived.v1` | expression identity is work + language; build/source provenance excluded | reject forged/mismatched identity |
| `ch.source_unit.identity_intrinsic.v1` | no ordinal/lxml identity crosses the source waist | block unresolved semantic identity |
| `ch.source_tree.partition.v1` | XML elements/attributes/text/tails form a total owned partition | block unowned span |
| `ch.source.akn_article_to_section.v1` | exact AKN article nodes map through the witnessed Swiss ontology adapter to core section nodes | block incompatible/unmapped shape |
| `ch.source_root.lifecycle.v1` | source-root caches are evicted after last use | fail lifecycle test |
| `ch.alignment.permutation_invariant.v1` | DE/FR/IT ordering cannot change alignment/account result | fail contradiction |
| `ch.alignment.exact_subject.v1` | alignment cannot widen scope or infer identity from prose/position | block ambiguous alignment |
| `ch.alignment.collision_visible.v1` | duplicate/normalized-colliding labels never delete a source occurrence | block exact targeting |
| `ch.alignment.universe_partition.v1` | every member of every expression universe has exactly one terminal alignment row | block incomplete/duplicate partition |
| `ch.parser.conservation.<lang>.<family>.v1` | every clause/candidate has one terminal disposition | block unowned candidate |
| `ch.parser.no_representation_reachback.v1` | later phases cannot reparse raw text after the owning parser | hard failure in guard |
| `ch.admission.all_required_expressions.v1` | all required expression candidates participate | block missing/partial set |
| `ch.admission.no_majority_vote.v1` | 2/3 agreement cannot defeat a divergent third expression | block divergence |
| `ch.admission.one_occurrence_subject.v1` | admitted action/target/time belongs to one exact occurrence | block competing claim |
| `ch.replay.per_expression_boundary.v1` | each expression reports writes within target/migration/recovery bounds | strict reject/rollback |
| `ch.replay.failed_op_no_write.v1` | failed/skipped operations cannot mutate any expression tree | strict reject/rollback |
| `ch.effect_terminal.coverage.v1` | every source occurrence, rejection, orphan, duplicate, and missing row has exactly one terminal status | block clean publication |
| `ch.timeline.coordinate_separation.v1` | legal, keeper, publication, and acquisition clocks never collapse | block ambiguous PIT claim |
| `ch.parallel.account_totality.v1` | exact/split/merge/missing/ambiguous/blocked/unchecked partitions are total | block clean account |
| `ch.parallel.no_merged_root.v1` | group composition cannot emit one multilingual state root | construction failure |
| `ch.projection.no_authority.v1` | projection/viewer rows cannot authorize mutation | reject projection |

Swiss-local source pathology and compare-shape IDs already present in
`notes/pro_on_lawvm_ch_start_2026-08-11.md` should be reused rather than
renamed. Generic replay violations should use the shared registry.

## 13. Work packages and dependency order

### WP0 — bank tranche 1 and freeze the owner map

**Serial owner:** integration lead.

Deliver:

- commit/review the existing Switzerland acquisition-only implementation;
- register this note and the Swiss frontend spec surfaces;
- record the exact module owner map and forbidden duplicate carriers;
- decide CH-local transitional versus generalized n-ary alignment;
- freeze v0 epoch hashes and the fixture-manifest schema;
- run whole-graph module-role, shard, naming, notes, regex, and firewall ratchets
  required by the touched files.

Bank when the source-only tests are green and every current artifact explicitly
reports `authorizes_mutation=false`, `replay_authorized=false`.

Stop if this work requires a new portable permit, public schema freeze, or a
second authority spine.

### WP1 — graph/queue repair and transition cohort

**Own:** `switzerland/acquisition*`, `inventory.py`, `transitions.py`, source
manifests, and focused tests. **Do not touch:** parser/replay/core admission.

Deliver the repairs in section 7, a versioned v0-to-v1 crosswalk, deterministic
targeted acquisition, and the 12–20 transition fixture manifest.

Bank condition is met for the first source-complete transition: all required
OC/CC expression cells are pinned by the tracked fixture, the v0→v1 identity
crosswalk is emitted by the verifier, and every non-complete targeted bundle
revision remains typed.  Expanding the fixture to the planned 12–20 transition
cohort is still WP1 follow-on work. Zero accepted rows after this repair is a
diagnosis failure, not a reason to weaken the classifier.

### WP2 — AKN census and typed source model

**Own:** new Swiss source-tree/source-unit modules, schema-census tool, fixtures,
and tests. **Do not touch:** semantic parser, lowering, replay.

Deliver the lossless adapter, token/source partition certificate, typed indexes,
identity collision account, language witness, strict hardened-parser boundary,
AKN-to-core ontology mapping account, schema census, and cache lifecycle.

Bank when real DE/FR/IT CC and OC artifacts pass the production ingest path,
unknown markup survives, and a deliberately malformed/colliding source fires
the public diagnostic.

### WP3 — expression policy and n-ary structural alignment

**Own:** Swiss identity adapter, expected-expression registry, transitional
alignment/account if chosen, and tests. **Core changes require separate owner
review.**

Deliver total `(work, role, language)` cells, independently built expression
trees/states, exact/missing/split/merge/ambiguous alignment rows, symmetry and
permutation tests, explicit per-expression alignment universes with an exact
terminal partition, and a source-only cross-language structure report. Keep the
non-authorizing source profile separate from reviewed legal-policy results.

Bank when a real triplet and an incomplete/colliding triplet both have complete
accounts. Do not call this semantic parity.

### WP4 — shared amendment surface contract

**Serial owner:** frontend semantic waist owner.

Deliver the language-neutral surface AST, payload ownership carrier, candidate
disposition enum, residual types, occurrence association contract, and
the typed `CHCrossLanguageOperationAdmission` result contract (without an
implementation or authorizing instance), plus synthetic family fixtures. No
language parser starts before this contract lands.

Stop if the proposed carrier contains free-text replay hints, implicit address
levels, dynamic semantic dictionaries, or an author-set authorization flag.

### WP5-DE / WP5-FR / WP5-IT — independent parser lanes

After WP4 lands, run three disjoint worktree lanes in parallel. Each lane owns
only its language parser, language fixtures, and tests. It may not edit the
shared AST, finding registry, lowering, replay, core, or another language lane.

Each lane delivers the first-family parser, total clause account, real corpus
witness, negative/strict tests, adversarial regex/recognizer performance test,
and typed unsupported/residual handling.

Bank a parser lane on its independent evidence. Do not enable replay when only
one or two language lanes are green.

### WP6 — cross-language admission and lowering

**Serial owner:** one admission/lowering owner.

Integrate all three candidate lanes, n-ary alignment, exact occurrence/target
binding, payload structure compatibility, and expression-local canonical
lowering. Add 2-of-3 adversarial tests, forged/cross-state subject tests, and
complete terminal accounting.

This code is authority-adjacent. Run iterative adversarial Codex/sol review
before committing and again after every substantive fix until clear.

### WP7 — dry-run, apply receipts, and timelines

**Serial owner:** one replay/timeline writer.

Drive the real core apply seam for each expression, emit mutation proofs and
agreements, retain partial failures, and add group accounting. Add a Swiss
terminal-account owner analogous in shape—not semantics—to Finland's
`effect_terminal_account.py`: every source occurrence, rejected operation,
orphan audit, duplicate, and missing row receives exactly one closed terminal
status plus a coverage proof. Accepted counts or `len(rows)` equality are not
closure. The first pass is dry-run only. Actual family replay stays
feature/profile-blocked until the full promotion gate in section 10 passes.

### WP8 — evidence, diagnostics, and projections

**Own:** dossier assembly, explain/diagnose/census CLI, deterministic JSONL or
SQLite projections, and review packets. **Do not touch:** admission/apply
semantics.

Suggested commands after the owners exist:

```text
lawvm -j ch ch-corpus status
lawvm -j ch ch-corpus census
lawvm -j ch ch-transition show <transition-id>
lawvm -j ch ch-source-tree <artifact-id>
lawvm -j ch ch-diagnose-phase <transition-id> --language de|fr|it
lawvm -j ch ch-dry-run --family article-whole-replace --corpus <manifest>
lawvm -j ch ch-evidence export <transition-id>
```

Every projection states checked and unchecked classes, exact source roots, and
maximum/excluded claim. Projection output is never read back as semantic input.

### WP9 — family expansion

Add explicit article insertion, then explicit article repeal, only after the
whole-article replacement family passes. Repeat the same parser/admission/
dry-run/promotion sequence. Paragraph, heading, item, move/renumber, global
substitution, table, annex, correction, and contingent-time families remain
separate frontiers.

## 14. Proposed repository map

Reuse existing files rather than moving them gratuitously:

```text
src/lawvm/switzerland/
  sources.py                       # existing v0 evidence carriers
  acquisition.py                   # existing transport/farchive seam
  corpus_acquisition.py            # existing orchestrator; repair/split carefully
  inventory.py                     # existing total source classifier
  transitions.py                   # existing source-only bundle assembler
  identity.py                      # Work/resource/expression adapters + crosswalks
  expected_expression.py           # Swiss policy registry
  required_expression_profile.py   # non-authorizing source-completeness profile
  source_dossier.py                # source-complete typed waist
  source_tree.py                   # lossless AKN ingest adapter
  source_units.py                  # typed units/index/coverage
  alignment.py                     # transitional n-ary account, if adjudicated
  amendment_surface.py             # shared surface AST and candidate account
  payload_surface.py               # exact payload ownership/shape
  parsers/
    de.py
    fr.py
    it.py
  cross_language_admission.py
  lowering.py
  dry_run.py
  replay.py
  timeline.py
  agreement.py
  effect_terminal_account.py       # terminal occurrence/apply conservation
  evidence.py
  fixture_manifest.py               # tracked source-only cohort verifier/crosswalk
  strict_profile.py

src/lawvm/tools/
  switzerland.py                   # extend existing CLI facade
  switzerland_census.py            # bounded source/schema census if it stays cohesive

tests/
  test_switzerland_*.py            # follow current shard convention
  fixtures/switzerland/            # small synthetic/static fixtures only

data/switzerland.farchive          # exact bytes; do not relocate
data/switzerland/
  manifests/                       # current v0 epoch
  epochs/<epoch>/                  # proposed versioned derived manifests
  evidence/                        # rebuildable projections

jurisdictions/switzerland/fixtures/
  <fixture-manifest>.json           # tracked locators/hashes/status expectations
```

Do not create every listed module before it owns a real waist. Keep a cohesive
module until the rule of three proves a split.

## 15. Test matrix and verification

Every meaningful semantic change needs:

1. a synthetic unit isolating the construction/invariant;
2. a real-corpus regression on the motivating OC/CC transition and language;
3. finding/residual and coverage assertions;
4. a nearby negative case;
5. strict-mode behavior;
6. a no-leak assertion for synthetic markers, source IDs, ordinals, and raw
   fallback data;
7. a production-path guard-liveness test;
8. downstream parser/replay/timeline integration tests where applicable.

Additional multilingual properties:

- all six permutations of DE/FR/IT input order yield byte-identical canonical
  accounts;
- missing-language fallback is impossible in every direction;
- caches and negative caches are language- and manifestation-isolated;
- one language's source `eId`, text, or state root cannot rekey another;
- 2-of-3 agreement with one divergent member blocks admission;
- exact-address, split, merge, missing, collision, and ambiguous rows partition
  the aligned universe;
- every per-expression source-unit/address universe member appears exactly once
  in the alignment partition;
- serial and parallel census/projection output is byte-identical;
- observed CC and replayed state claims cannot be interchanged;
- a failed operation leaves all three input trees byte/root identical;
- source occurrences, rejected operations, orphan audits, duplicates, and
  missing rows close exactly once in the terminal effect account;
- no group output contains a merged multilingual state root.

Run the target reproduction first. If the predicted node is byte-identical,
re-diagnose before broad testing.

Potentially heavy individual corpus, parser, test-shard, lint, or type-check
commands must use a generous systemd scope, for example:

```bash
systemd-run --user --scope -p MemoryMax=24G \
  uv run pytest tests/test_switzerland_source_tree.py -q

systemd-run --user --scope -p MemoryMax=24G \
  uv run lawvm -j ch ch-corpus census --db data/switzerland.farchive

systemd-run --user --scope -p MemoryMax=24G \
  uv run ruff check src/lawvm/switzerland tests/test_switzerland_*.py
```

For this Switzerland task, the user's explicit RAM-safety instruction overrides
the normal full-CI exception in `AGENTS.md` §3.6 / `scripts/ci.sh`: **every heavy command, including
the full `./scripts/ci.sh`, must run under `systemd-run --user --scope` with a
generous `MemoryMax`**. Use 24G for an individual shard/corpus command and a
larger integration cap appropriate to the 96GB host (for example 80G) for full
CI so xdist has headroom. If the user systemd scope is unavailable, stop and
report the blocked heavy command rather than running it ungated. Per lane, run
the affected gate as:

```bash
systemd-run --user --scope -p MemoryMax=24G \
  ./scripts/ci.sh --affected <touched paths>
```

The integration/reliance merge runs the required whole-graph ratchets and full
CI in the larger capped scope.

## 16. Agent-lane protocol

Before parallel implementation:

1. commit the integration base and verify its whole-graph ratchets;
2. record the exact commit hash;
3. create every worktree from that hash, not stale `origin/master`;
4. recreate required gitignored farchive links read-only;
5. give each lane explicit owned and forbidden paths;
6. serialize merges and rerun affected gates after each merge.

Safe parallel work begins only after the relevant shared waist lands. The
recommended wave is:

```text
serial: WP0 owner map and base
  -> parallel: WP1 acquisition repair | WP2 source census/ingest preparation
  -> serial: integrate source identity/dossier
  -> WP3 alignment + WP4 surface contract
  -> parallel: WP5-DE | WP5-FR | WP5-IT
  -> serial: WP6 admission/lowering
  -> serial: WP7 replay/timeline
  -> parallel-safe after contracts: WP8 projections/tooling
```

Do not resume an implementation subagent into the main checkout. Spawn a fresh
isolated lane for follow-on implementation. A lane that discovers a shared
contract defect stops and reports it instead of editing another lane's owner.

## 17. Scaffold stop, bank, parity, and deletion triggers

### Stop

- a source/alignment scaffold needs a generic multilingual ontology to validate
  itself;
- a language lane needs another language's parser or payload to pass;
- alignment requires translation guesses, nearest-date pairing, position, or a
  preferred language;
- a canonical op still contains “probably target,” broad hints, free text, or
  unresolved language choice;
- replay would need to inspect raw OC/CC text or a diff after the typed parser;
- a public schema/permit/root would be frozen from synthetic fixtures;
- same-day conflict would be resolved by iteration or registry order.

### Bank

- one real three-language artifact group passes exact acquisition, expression
  identity, lossless ingest, structural alignment, and total residual accounting;
- one real transition dossier closes every required source cell;
- each independent language parser closes its first-family fixture without
  borrowing semantics;
- the dry-run predicts and proves the intended node-level mutation in all three
  expressions.

### Parity / replacement

- a shadow recognizer remains observation-only until corpus parity criteria are
  met and its incumbent retirement is named;
- a CH-local n-ary alignment carrier is promoted to core only after the FI/CH
  owner review proves the shared shape and a semantic-equivalence crosswalk;
- a temporary source/diff viewer is replaced by the canonical dossier
  projection before any consumer relies on it.

### Delete

- duplicate language tokenizers once the canonical scanner owns their family;
- viewer-side or script-local checkers once the Python evidence account emits
  the same rows;
- v0 compatibility adapters only after all consumers migrate through an
  explicit crosswalk; retain the immutable v0 evidence itself.

## 18. Open owner decisions

These are bounded decisions, not permission to guess:

1. Does the existing FI/SV core `ParallelAddressBinding` become a versioned
   n-ary carrier, or does CH first prove the shape locally?
2. What exact authority citation, work-kind scope, and effective interval
   promote DE/FR/IT expression requirements from reviewed to strict-approved?
3. Which JOLux properties provide the authoritative target-subdivision
   type/label and consolidated-by-enclosing-version paths in observed data?
4. What is the exact domestic-federal taxonomy predicate and its unknown
   disposition?
5. When XML and rendered OC manifestations disagree, what source-priority rule,
   if any, is legally supportable?
6. Are source IDs stable within/across OC, CC versions, and languages, and where
   are they merely artifact-local witnesses?
7. What proves ordering for non-commutative same-day impacts?
8. How do source-file revisions, legal corrigenda, and CC editorial changes
   differ in the graph and XML?
9. Does the source-complete cohort actually support whole-article replacement
   as the lowest-risk first family?
10. What real-corpus/migration/checker evidence is required before publishing an
    expression-certificate successor or n-ary composition schema?

Until decided, each item is a typed residual or a planning fork. None has a
default that grants replay.

## 19. Definition of done for the first Swiss vertical slice

The first vertical slice is done only when:

- exact Fedlex source identities and artifact hashes are reproducible from the
  local farchive;
- the in-scope denominator is a source fact, not recognized-parser output;
- required DE/FR/IT source cells and all missing/unsupported rows are conserved;
- each expression has an independent lossless typed source tree and parse
  account;
- target/action/time/payload candidates are independently parsed and aligned;
- cross-language admission has no preferred-language or majority path;
- the three expression-local operations are closed before replay;
- the exact before state, apply receipt, mutation proof, after state, and CC
  agreement/residual exist for each expression;
- the group account references three independent roots and no merged root;
- the alignment universes and effect-terminal inventory each close exactly once;
- strict, negative, no-leak, guard-liveness, real-corpus, downstream, and
  determinism tests pass;
- affected CI, whole-graph ratchets, and iterative adversarial review are clear;
- the CLI/evidence projection explains the full source-to-residual path without
  reading projection rows back into semantics.

That resolves one operation-family question. It does not make Switzerland, or
even post-2022 Swiss federal law, “done.” Subsequent work expands families and
classifies the remaining deterministic gaps, manual frontiers, source
pathologies, and oracle-suspect rows without weakening these boundaries.

## 20. Current continuation receipt (2026-08-12)

The broad acquisition checkpoint is resumable and non-authorizing:

```text
epoch                    20260811T162921Z
archive                  data/switzerland.farchive
manifest                 data/switzerland/manifests/
requests                 10305 cumulative
completed lanes          impacts, ontology, versions, vocabularies
stopped reason           request_budget_exhausted
hydration blocked        false
transition candidates    18611 (append-only; one historical receipt remains)
transition bundles       18610 (current candidate/bundle IDs reconcile)
source-complete bundles  0 in the broad manifest
```

New or resumed invocations default to a 1,000,000-request budget; pass
`--request-budget` to choose a smaller bounded run.

The broad lane therefore has no replayable source-complete denominator: its
missing Official Compilation XML, unresolved vocabulary/type labels, missing
before/after cells, and version/impact ambiguities remain typed acquisition or
source residuals. A bounded resume is safe; use a per-invocation request
budget and the required `systemd-run --user --scope -p MemoryMax=...` cap.

The deliberately banked OC 2025/178 → CC 1984/1122 fixture is the largest
source-complete local replay cohort currently available. Its read-only audit
is persisted at `data/switzerland/manifests/replay_audit_latest.json` and
reports:

```text
target groups           20
replayable groups       6
replay errors            0
blocked groups          14
error rate               0/6
```

The six exact rows are `35b`, `35bbis`, `35c`, `61a`, `61b`, and `65a` across
independent DE/FR/IT expression roots. The audit retains explicit comparison
rules for CC editorial metadata, repealed/editorial-only article shells,
source-label whitespace, quoted-structure context, and boundary whitespace;
these are adjudication projections only and never authorize replay. Target
`59` is retained as a three-language `target_migration_unowned` residual
because its containing section changes from Section 4 to Section 5. Targets
with missing before labels or unsupported/language-only clauses remain blocked
with all language-specific residuals conserved.

The payload seam now carries an exact before article number/heading when the
Official Compilation quoted structure omits that context, and admits a typed
single-label amendment-reference heading only when selector-bearing references
are absent. The source parser’s `32ebis`/`32eter` article-prefix recovery,
repeal-shell projection, migration guard, and boundary-whitespace projection
each have synthetic negative coverage plus the real fixture witness. This is
enough to close the current replay-audit denominator; it does not promote a
public replay profile or claim broad Swiss coverage.

## 21. Live acquisition continuation (2026-08-13)

The clean epoch `20260812T193938Z` is still resumable and non-authorizing. The
vocabulary lane completed at 77,105 multilingual typed rows after the cursor
was corrected to sort by the exact serialized
`scheme|concept|notation|language|label` key. The CLI and options now default
to the observed Fedlex page size of 2,000; the explicit one-million request
budget remains the safety valve. Labels with source padding are trimmed only
at the typed carrier boundary and retain a named
`ch_vocabulary_label_whitespace_normalized` receipt with the archived raw row.

The broad impact lane initially exposed a Fedlex quirk: an absent subdivision
label is returned as an empty literal. It is now represented as `None` only
for that optional field, with a nonblocking
`ch_impact_empty_optional_binding` receipt; the raw SPARQL row remains in the
farchive. The lane was replayed from its immutable cursor frontier and now
contains 18,699 typed impact/inventory rows. Existing
`ch_impact_row_unresolved` records are historical receipts from the pre-fix
pass and are not silently rewritten.

The all-lane scheduler also now reopens a previously completed versions or
manifestations lane when a later impact/version page adds work, emitting the
non-authorizing `ch_lane_reopened_for_new_work` orchestration receipt. This
keeps a targeted fixture completion bit from hiding newly discovered broad
work on resume.

At the latest live checkpoint the versions lane was continuing under the same
single-worker, one-second delay policy (4,926 version rows, 466 archived
artifact-manifest rows, 558 cumulative requests). Version/applicability and
before/after binding conflicts remain blocking typed residuals; they do not
authorize a guessed version. Manifestations follow versions in the ordered
all-lane run. The active farchive has format-shaped classes only (`xml`,
`html`, and `json` at this checkpoint); no legacy `binary` storage class is
being introduced by the new epoch.

The read-only source-complete fixture audit remains the largest replayable
cohort: 20 target groups, 6 replayable groups, and 0 replay errors (`0/6`).
Acquisition remains evidence-only (`replay_authorized=false`), and every
unsupported or unresolved lane is retained as a typed residual.

The manifestation selector now separates two source-pathology cases without
choosing either one: `ch_manifestation_candidate_ambiguous` is reserved for
duplicate exemplars of the same rendered format/relation, while
`ch_rendered_format_unresolved` records the common Fedlex shape where one
language/relation exposes distinct HTML/PDF/PDF-A co-witnesses and the run did
not pass `--rendered-format`. Both remain blocking, preserve the raw graph
snapshot, and grant no replay authority.

During the current background continuation the frontier has remained live
(`stopped_reason=""`): 5,845 cumulative requests, 18,514 queued manifestation
work items, and 1,926 concrete artifact witnesses at the latest check. The
archive reports 1,643 XML, 374 PDF, 3 HTML, and 3,167 JSON blobs, with no
`binary` storage class. No HTTP/transport failure has been added by this
continuation.

The frontier schema now also carries
`completed_manifestation_work_uris`. A normal resume skips only work whose
manifestation graph query parsed successfully and whose query snapshot was
archived; a failed graph request remains queued. An explicit
`--manifestation-work` selector deliberately revisits a completed URI. This
is an orchestration cursor only: artifact gaps and source-pathology findings
remain in their typed ledgers and no replay authority is implied.

If a later impact or version page adds evidence for a URI already in that
cursor, the entry is removed and requeued with the nonblocking
`ch_manifestation_work_reopened_for_new_evidence` receipt. This prevents the
resume optimization from masking a newly observed source revision.

`ch-corpus status --json` projects the queued and completed manifestation
work counts as read-only observations; absent counts in an older checkpoint
remain `null` rather than being inferred as completion.

The acquisition join seam also no longer relies on iterator order for two
singleton decisions: multilingual impact labels are admitted only after an
explicit cardinality check, and the resulting-version object is carried from
the already-proven zero/one resolver directly into bundle assembly.

**Exact resulting-version closure (2026-08-13):** the version lane now carries
the typed `resolved_consolidation_uri` witnesses into a bounded `VALUES`
query when the abstract-scoped `isMemberOf` lookup did not return the exact
dated CC resource. The closure admits a version only when its applicability
row maps to exactly one impact target abstract; missing rows remain
`ch_source_version_binding_unresolved`, and conflicting publication or
applicability rows remain `ch_version_binding_ambiguous`. The query never
derives a parent from a URI suffix and grants no replay authority. Synthetic
singleton/ambiguity coverage and the affected Swiss CI gate are green; the
existing broad epoch's historical unresolved receipts remain append-only and
will be revisited only by a new-code resumable invocation.

The bundle seam also treats duplicate artifact witnesses as a typed source
blocker rather than allowing `CHLanguageArtifactSet` construction to raise out
of the acquisition run. A language/role/relation collision emits
`ch_manifestation_artifact_ambiguous`, retains all artifact rows and raw bytes,
and leaves the transition non-claim. A production-path regression covers this
guard, and the full Swiss suite remains green.

The exact-version resolver also retains a per-run ambiguous-URI set. When a
candidate's exact rows conflict, the closure emits only
`ch_version_binding_ambiguous`; it does not add a second misleading
`ch_source_version_binding_unresolved` receipt for the same URI. Missing
applicability rows remain unresolved. This keeps the residual partition
disjoint while preserving every raw row.

**Reload receipt (2026-08-13):** the pre-repair worker was stopped at a typed
`operator_stopped` checkpoint after an uncaught duplicate-artifact contract
exception was observed. The new worker hydrated that same epoch, reopened the
legacy-completed version lane for 1,146 exact resulting URIs, admitted one
singleton version, and retained the remaining conflicts/misses as typed
receipts. It is now continuing the broad version lane under the 16-GB
`systemd-run` cap; the latest status is active, hydration clear, 11,399
requests, 18,516 queued manifestation works, and zero completed manifestation
works. No archive bytes or prior receipts were rewritten.

**Bounded CC-version query batching (2026-08-13):** the broad versions lane
now groups at most 25 independent target abstracts into one SPARQL request
(capped again by `--batch-size`). The query selects `?abstract` explicitly;
the response is partitioned by that binding before the existing per-abstract
zero/one validator runs. A missing or outside-batch abstract binding emits
`ch_version_row_unresolved`, and a version URI claimed by two target abstracts
emits `ch_version_binding_ambiguous` and is not admitted by iteration order.
The one-abstract tail retains the scalar query shape for targeted/fixture
compatibility. This reduces the broad graph-request count without changing
the source witness, applicability/publication ambiguity policy, or replay
authority. Synthetic batch, ownership, and cross-abstract-collision tests
are covered; the full Swiss suite is 131 passed and the affected CI gate is
green.

**Digest-checked manifestation resume (2026-08-13):** a resumed manifestation
work item now reuses an already hydrated artifact witness only when the graph
candidate matches its work/expression/manifestation/exemplar/relation/language
identity and the bytes at the witness locator hash to the recorded digest.
The non-authorizing `ch_manifestation_cached_witness_reused` receipt records
that no new HTTP request was needed. Missing bytes or a digest mismatch falls
through to the ordinary fetch path, which still classifies a changed locator
as `ch_manifestation_revision_ambiguous`; no cache hit can hide a revision.
The focused acquisition suite covers the positive reuse path with an
interrupting transport, and the replacement worker was restarted from the
typed `operator_stopped` checkpoint without dropping any queued work.

The cache-hit path also marks the witness's transition subject dirty before
returning. This closes a resumability edge where a valid hydrated artifact
could exist without triggering reassembly of a bundle that was partial at the
previous stop. The dirty mark is orchestration-only; transition construction
still requires the same typed source witnesses and remains non-authorizing.
The negative digest-mismatch regression proves stale bytes still take the
revision-ambiguity path. The full Swiss suite is now 133 passed and the
affected gate remains green.

**Selector-scoped manifestation revisits (2026-08-13):** the resumable
manifestation cursor is keyed by work URI for the broad default pass, but an
explicit evidence selector changes what must be observed. `--rendered-format`
therefore revisits completed Official Compilation (OC) works, while
`--relation current|previous` revisits completed OC and Classified Compilation
(CC) works. Classified rows remain XML-only, so a rendered-format selector
does not cause needless CC requests. The rule is orchestration-only and does
not choose a legal representation or grant replay authority; two production
path regressions pin the OC/CC split. Targeted acquisition tests now pass
with 135 Swiss tests before the next full gate.

**Live continuation check (2026-08-13):** the replacement worker remains
active under `MemoryMax=16G`, with clear hydration and no stop reason. The
latest checkpoint has 16,305 cumulative requests, all four graph lanes
complete, 2,060 completed manifestation works, and 18,516 queued CC works.
The farchive has 11,060 locators and typed storage classes (`xml` 5,811,
`json` 4,688, `pdf` 374, `html` 3); no `binary` class is present. The
read-only replay audit remains 0 errors among 6 replayable groups (14 groups
remain explicitly blocked). The Swiss-focused affected gate is green; a
broad invocation also exercised 742 tests before stopping on unrelated,
pre-existing Norway/Finland rule-catalog drift, which remains outside this
frontend change.

**Post-reload live check (2026-08-13):** the repaired worker rehydrated the
same epoch without a hydration block, re-ran the bounded exact-version
closure, and resumed the manifestation lane. The checkpoint now records
16,907 requests, all four graph lanes complete, 2,175 completed manifestation
works, and 18,516 queued CC works. The farchive has 11,544 locators and only
typed `xml`, `json`, `pdf`, and `html` classes. Replay-audit remains `0/6`
errors with 14 blocked groups; acquisition remains non-authorizing.

**Ambiguity-preserving bundle diagnostics (2026-08-13):** bundle assembly now
checks the typed acquisition diagnostic ledger before emitting its generic
missing-after-version residual. If the exact resulting URI already has a
blocking applicability/publication ambiguity, assembly leaves that ambiguity
as the source-binding classification instead of relabeling it as a
subdivision-path gap. The version remains absent from the bundle and the
transition remains non-claim; this is diagnostic conservation only. A
production assembly regression covers the path, and the focused test gate is
green. The change is loaded by the next resumable worker invocation; the
currently active worker continues safely on its already-archived evidence.

**Explicit paragraph insertion in article payloads (2026-08-13):** the
source-complete OC 2025/178 fixture exposed a typed payload gap for article 49:
all three source clauses quote paragraph `1bis`, while the prior classified
article has no such paragraph. `payload_from_partial_article_modification`
now replaces existing quoted paragraphs as before, but inserts an explicitly
quoted, previously absent paragraph into the witnessed prior article when its
label is absent. The insertion is deterministic, sorted within the paragraph
children, and carries the named normalization rule
`ch.payload.partial_article.insert_missing_paragraph.v1`; no sibling or text
is synthesized. Synthetic insert and existing-paragraph negative tests plus
the real fixture regression pass. The read-only replay audit moved from six to
seven replayable target groups with zero divergent groups (13 remain typed
blocked). The worker was then reloaded from the same checkpoint under
`MemoryMax=16G`; hydration cleared and the exact-version closure is active.

**Explicit paragraph-range repeal (2026-08-13):** the source-complete
OC 2025/178 fixture exposes `Art. 32e Abs. 3–6 Aufgehoben` (DE), `Art. 32e,
al. 3 à 6 Abrogés` (FR), and `Art. 32e cpv. 3–6 Abrogati` (IT). A shared
bounded range recognizer expands only that finite written range; the typed
payload helper requires one unlabeled repeal-marker paragraph, resolves the
prior article uniquely, and removes only the named direct paragraph children.
It emits `ch.payload.partial_article_repeal.remove_repealed_paragraphs.v1`;
malformed ranges, missing before paragraphs, mixed marker/content, and
ambiguous targets remain blocked. Replay comparison alone omits the
source-shaped range marker under
`ch.replay_audit.repealed_paragraph_range_marker.v1`; replay state is never
changed by that projection rule. Synthetic positive/negative tests and the
real DE/FR/IT target reproduction pass. Swiss tests are 143 passed and the
affected CI gate is green. The fixture audit is now 8 replayable groups, 0
errors, and 12 typed blocked groups (`0/8`). The worker was controlled-stopped
from its 19,764-request checkpoint and is ready to resume under the 16-GB
`systemd-run` cap.

**Explicit whole-article insertion (2026-08-13):** the same source-complete
fixture explicitly declares `Art. 32ebis und 32eter Einfügen vor dem
Gliederungstitel des 5. Kapitels` (DE), `Insérer les art. 32ebis et 32eter
avant le titre du chap. 5` (FR), and `Inserire gli art. 32ebis e 32eter prima
del titolo del Capitolo 5` (IT). The language parsers now admit a full quoted
article as `INSERT` only when that declaration names the singleton label and
the before classified text proves the label is absent. The payload remains
source-owned and emits `ch.payload.whole_article_insert.quoted_article.v1`;
the witnessed dry-run inserts at the exact after-state parent and rejects an
occupied or unresolved target. Cross-language admission/lowering now carries
the typed INSERT action. Because the quoted insertion has no publisher
article-number history, comparison alone omits that editorial `num` witness
under `ch.replay_audit.inserted_article_num_editorial.v1`, alongside
`ch.replay_audit.insert_target_absent_before.v1`; legal replay never reads
after-text to build the payload. Synthetic multilingual declaration and
negative tests, an insertion boundary test, the full Swiss suite, ruff, ty,
and the real fixture reproduction pass. The read-only audit is now 10
replayable groups with zero errors (`0/10`) and 10 typed blockers. The live
worker remains active under `MemoryMax=16G` and is independent of this replay
audit.

## 22. Current replay/acquisition receipt (2026-08-13, post-iteration)

The latest read-only audit of the banked OC 2025/178 → CC 1984/1122 fixture
is now:

```text
target groups           20
replayable groups       19
replay errors            0
blocked groups           1
error rate              0/19
replay_authorized       false
```

Three source-owned families were closed without widening target scope:

- Article 53 keeps the targetless “heading after Article 53” clauses as
  nonblocking scope receipts instead of treating them as article mutations.
- Article 53a is admitted as a typed insertion only when the quoted article is
  bracketed by the adjacent source heading-placement rows; the after-state
  publisher section metadata is compared through a named editorial rule.
- Article 61 replays the two same-date item impacts in source-event order in
  DE/FR/IT, rebasing the later item payload onto the current article so the
  earlier item replacement cannot be reverted.

Article 59 is the sole remaining blocker. The source sequence separately
migrates the former Article 59 to 58a, inserts a new Section 5 heading, and
then supplies a new Article 59. The before/after target parent therefore
changes from Section 4 to Section 5. Until a typed placement/rebirth payload
and lineage witness own that compound source sequence, all three language
lanes retain `ch.replay_audit.target_migration_unowned.v1`; no after-state text
is used to guess an insertion or continuity.

The focused Swiss suite is 83 passed, and the affected gate is green through
ruff, type checks, shard ownership, boundary guards (47 passed), the starter
shard (247 passed, one documented skip), and release hygiene. The acquisition
worker remains active and non-authorizing in epoch `20260812T193938Z`:

```text
requests consumed                 32,589
completed manifestation work      11,430
queued manifestation work         10,278
hydration blocked                  false
stopped reason                     ""
completed lanes                    impacts, ontology, versions, vocabularies
```

## 23. Current replay/acquisition receipt (2026-08-14, Article 59 closure)

The section-rebirth family is now source-owned and replayed exactly across all
three authentic language lanes.  The parser requires the adjacent sequence
``former Article 59 → Section 5 placement → new Article 59``; the payload keeps
all six source-unit witnesses, inserts the complete Section 5 wrapper at its
explicit parent write target, and carries a same-label rebirth normalization
rule.  Lowering uses that typed write target rather than a late address
fallback.  The audit now reports:

```text
target groups           20
replayable groups       20
replay errors           0
blocked groups          0
error rate              0/20
replay_authorized       false
```

Article 59 agreements carry
`ch.replay_audit.section_rebirth_compound_insert.v1`; German/French publisher
section-history labels remain comparison-only editorial metadata.  Synthetic
positive/negative rebirth tests, the real fixture audit, and the focused Swiss
suite pass.  The acquisition worker remains active and non-authorizing; the
latest live checkpoint is 32,637 requests, 11,460 completed manifestation
works, 10,248 queued works, with hydration unblocked and no stop reason.  A
subsequent status poll during the CI gate advanced the same live epoch to
34,890 requests, 12,859 completed works, and 8,849 queued works; hydration
remains unblocked and the stop reason remains empty.

## 24. Current replay/acquisition receipt (2026-08-14, fresh completion audit)

The live broad pass is still an acquisition frontier, not a replay failure:
the current `data/switzerland/manifests/transition_bundles.jsonl` rows have
not yet acquired source-complete before/after manifestation witnesses, while
the pinned OC 2025/178 → CC 1984/1122 fixture remains independently
replayable.  A fresh read-only audit still reports:

```text
target groups           20
replayable groups       20
replay errors           0
blocked groups          0
error rate              0/20
replay_authorized       false
```

The resumable manifestation lane is healthy and was left running.  Its latest
checkpoint during this audit records 35,382 requests, 13,195 completed
manifestation works, and 8,513 queued works; all graph lanes are complete,
hydration is unblocked, and `stopped_reason` is empty.  No new frontend rule
was warranted by this poll: broad bundles remain source-incomplete rather than
exposing a typed replay divergence, and the existing Article 53 scope receipts
remain the only nonblocking audit residuals.

## 25. Current acquisition frontier and resumability repair (2026-08-14)

The live broad epoch remains active and non-authorizing.  The latest poll
records 37,175 requests, 14,277 completed manifestation works, and 7,431
queued works; graph lanes are marked complete, hydration is unblocked, and no
stop reason is present.  The checkpoint also retains 1,145 exact resulting
version URIs in `unresolved_version_uris` despite the legacy `versions`
completion bit.  A live exact-URI probe shows at least the pinned 2025-04-01
version has conflicting publication-date rows, so those residuals are not
safe to resolve by URL order.  The next all-lane resume must exercise the
typed `ch_resulting_version_closure_reopened` path for genuinely unresolved
URIs while preserving already-owned `ch_version_binding_ambiguous` rows
without re-querying them forever.

The fresh manifest ledger contains 13,608 XML artifact witnesses and 377
official rendered witnesses.  A bounded isolated assembly found 80 incomplete
transition subjects whose DE/FR/IT XML evidence is now present; they remain
non-source-complete because the required official rendered co-witnesses and/or
exact version bindings are absent.  No replay operation was inferred from
that partial evidence.  The pinned source-complete fixture remains the largest
verified replay cohort at 20/20 exact with zero errors.

The acquisition runner now batches append-only checkpoint set updates during
manifest hydration (preserving the same canonical sorted receipt) and marks
stale incomplete transition receipts dirty when later persisted typed XML
evidence closes their language triplets.  This prevents a resumable stop between
artifact hydration and bundle assembly from hiding newly complete source
evidence.  The focused Swiss acquisition/replay suite passes after the change;
the live worker was not interrupted.
