> **Status (2026-08-12):** Current. Descriptive UK work/evidence ledger. This is
> not an authority grant, a corpus-completeness certificate, or a claim that UK
> consolidated law is mechanically reproduced in full.

# UK totality review and roadmap ledger

## 1. Purpose and claim boundary

This ledger is the durable account for the UK frontend's totality program. It
records review conclusions, bounded evidence, cohesive implementation
checkpoints, and remaining frontiers without turning a replay/oracle score into
a correctness claim.

Here **totality** means total accounting in the sense of `AGENTS.md`: every
source unit, candidate, operation, temporal claim, mutation, comparison row,
and residual is owned. It does not mean that every clause is guessed into an
operation, that the official consolidation is infallible, or that a high text
similarity score authorizes replay. The desired terminal product is
source-faithful point-in-time text plus an auditable account of all evidence,
repairs, residuals, and disagreement.

The current public maturity account remains controlling: the UK frontend has
typed source/syntax surfaces and bounded candidate/dry-run lanes, but makes no
general consolidated-replay claim. Effect-family canonical-operation closure,
extent, commencement, source anchors, and conserved rejection remain the next
waist (`FRONTEND_MATURITY_BY_WAIST.md`).

## 2. Review checkpoint and operating constraints

- Review base: active `lawvm.uk` checkpoint `036ff0979` (the recovered
  `live/57e` snapshot work, warm-index closure, invariant-root guard,
  insertion-anchor root closure, bounded cross-heading lowering wave,
  definition-child overlap, mixed heading/body insertion, schedule-item
  omission, body-table ownership, structured definition-tail, schedule
  paragraph-item tail, and explicit table-target carrier waves are committed;
  this ledger records the remaining residual frontier).
- Parallel review began: 2026-08-05; the final seam review ran against the
  current filesystem state on 2026-08-08.
- Review lanes: frontend/lowering coverage; replay/invariants; temporal/corpus/e2e.
- Review agents are read-only. Root owns synthesis and all repository changes.
- No UK archive refresh or acquisition is run during this review. The command
  can take hours, and current useful work does not depend on polling it.
- Existing archive data may be used only as a bounded, read-only evidence
  surface. Its presence is not evidence that acquisition was complete.

The most recent operator-provided acquisition witness enumerated `ukpga=17,560`,
`asp=402`, `asc=34`, and `nia=236`, then failed on `eur` page 5 after 2,000 rows
with `page_payload_unavailable`. This is evidence that the current enumerator
fails closed on that run, not evidence that the archive or the upstream
population is complete or incomplete. The fetch failure and archive provenance
must be adjudicated separately.

## 3. Promotion chain used by this ledger

Every proposed change is classified by the strongest link it actually closes:

```text
source witness
→ candidate claim
→ execution-authorization status
→ dry-run/replay proof
→ agreement or adjudication row
```

An observation, test, benchmark delta, or official-consolidation match does not
skip a link. Replay-authorizing changes require a named rule, typed receipt,
strict-mode behavior, production-path witness, negative test, and a real-corpus
witness when the source corpus motivated the rule. Oracle-only disagreements
are classified; they do not rewrite replay.

## 4. Parallel review register

| Lane | Scope | Status | Durable conclusion |
|---|---|---|---|
| L1 frontend/lowering | acquire through lower; source-span accounting, parser families, typed residue, lane conservation, payload/target/action carriers | in progress | Pending ranked review synthesis. |
| L2 replay/invariants | prepare/apply, target resolution, mutation boundary, schedules/tables, address-bearing carriers, lineage/timeline | checkpointed | Full-statute apply/receipt seam, rooted target lookup/events, no-op rollback, typed recovery ownership, and the primary manual-claim carrier inventory are implemented and focused-tested; generic manual/source frontiers remain conserved. |
| L3 temporal/corpus/e2e | archive provenance, enumeration/accounting, commencement/PIT, oracle adjudication, denominators, diagnostics | in progress | Pending ranked review synthesis. |

## 5. Initial work queue

The entries in this section are **audit questions**, not established defects.
They are ordered to find high-severity deterministic gaps before score work.

1. Inventory every `LegalAddress`-bearing field beyond `LegalOperation.target`
   (anchor, destination/move destination, target-version dependency, and
   migration/lineage carriers). Prove each is validated before hashing,
   canonicalization, ordering, lookup, or diagnostic projection.
2. Trace each UK filter and downgrade through accepted and rejected receipts;
   find any unsupported lane that disappears from the conserved account.
3. Audit canonicalization and compatibility adapters for boolean, numeric,
   list, mapping, enum, and object coercions that can reroute action, target,
   payload, extent, or temporal meaning.
4. Identify raw-text or regex checks after a typed parser owns the same
   construction; distinguish lawful witness use from representation reach-back.
5. Map the largest typed residual families to the exact parser/elaboration
   phase and construction family. Prefer reusable family closure over corpus
   one-offs.
6. Verify same-effective-date and same-target conflicts cannot be resolved by
   incidental list/dict/parser order.
7. Audit mutation-boundary receipts for target, declared migration, recovery,
   and editorial-projection paths across every schedule/table/text action.
8. Audit duplicate labels, moves, renumbers, repeal/reinsert, and native versus
   migrated collisions for intrinsic identity and PIT continuity.
9. Establish an honest corpus population denominator: enumeration identity,
   archive generation/provenance, fetched lanes, missing/invalid artifacts,
   effects-page completeness, and source-unit ownership.
10. Separate deterministic temporal gaps from contingent/manual compilation
    frontiers: commencement, extent, savings/exceptions, and cross-act effects.
11. Verify benchmark and oracle projections preserve excluded, unscored,
    noncommensurable, and oracle-suspect rows and never optimize replay toward
    an editorial surface.
12. Exercise the per-statute evidence path from source locator and clause to
    payload, normalization, target candidates, op, mutation, timeline, oracle,
    and adjudication without requiring a rerun of extraction.
13. Profile only after a bounded slow witness exists; retain diagnostics and
    source-root cache eviction while removing algorithmic hot paths.
14. Qualify one narrow, source-complete family vertically before widening any
    frontend maturity claim.

## 6. Ranked findings

No multi-agent review conclusion is promoted merely by being reported. Root
reproduction assigns one of these states:

- `proven_defect`: bounded witness reproduces an invariant violation;
- `confirmed_gap`: missing coverage/accounting is directly established but no
  unsafe mutation is demonstrated;
- `audit_hypothesis`: code shape merits a discriminating test;
- `manual_frontier`: source does not deterministically authorize one result;
- `oracle_suspect`: replay is source-defensible and the comparison surface is
  stale, editorial, or wrong;
- `closed`: implemented, tested, documented, committed, and merged.

| ID | Priority | State | Plane/phase | Finding and evidence | Smallest next checkpoint |
|---|---:|---|---|---|---|
| UK-TOT-001 | — | closed | legal-state / replay | The complete UK address-bearing inventory is now classified before use: typed constructors, replacement seams, identity-token projections, intentionally path-only display wrappers, source witnesses, and primary parse constructors are all accounted for. The catalog has zero forbidden or unclassified sites. | Keep the inventory check in the CI ratchet; reopen only when a new address-bearing site is added without a classification and witness. |
| UK-TOT-002 | high | closed | legal-state / apply seam | The UK seam previously measured only the body, so schedule-only writes, whole-act roots, and equal-label body/supplement paths could be misreported or lose receipt coverage. A typed `IRStatute` metric now observes rooted body/supplement paths and emits concrete whole-act receipt roots. | Closed by focused metric/receipt/whole-act tests; retain the rooted coordinate contract. |
| UK-TOT-003 | high | closed | legal-state / replay | Materializer booleans and equal copy-on-write rebuilds could disagree with landed state, leaking fresh no-op identities, mutation events, or receipts. The seam derives `applied` from the typed diff and UK rolls back all per-op side channels on an empty diff. | Closed by false-applied, identical REPLACE, empty whole-act, and no-op-followed-by-real-op production-path tests. |
| UK-TOT-004 | high | closed | legal-state / target resolution | Explicit UK roots could be overridden by schedule path sniffing or global EID lookup, allowing a duplicate body/supplement target to mutate the wrong compartment. Explicit roots are validated, direct helpers are guarded, and EID candidates are root-scoped. | Closed by duplicate-root replay tests, including unknown-root rejection; continue auditing non-UK address carriers. |
| UK-TOT-005 | high | closed | evidence → legal-state / mutation boundary | Path-only recovery declarations let a caller self-authorize arbitrary widening. Full-statute replay now carries paired path/rule allowances and validates rule IDs against the UK catalog; malformed/unregistered declarations remain findings and do not widen the boundary. | Closed by paired-allowance, unregistered-rule, and legacy-unpaired production-path tests. |
| UK-TOT-006 | medium | closed | evidence / mutation events | UK mutation-event paths were relative and collided across body/supplements; duplicate schedule fallback also emitted a success receipt after an occupied insert was rejected. Events now carry rooted coordinates (forest for whole-act), and rejected duplicate fallback stays conserved. | Closed by the 391-test UK adjudication shard and rooted event/migration regressions. |
| UK-TOT-007 | high | closed | source → legal-state / table lowering | A real Finance Act first/second-column insertion selected a substantive `P1`/`InlineAmendment` source lane while the lowerer passed only the provision to the row-payload selector; the typed selector therefore withheld a source-proven row and replay lost both destination-column inserts. The lowering seam now admits exactly one nested amendment payload, and the table payload owner admits only the selected-column `InlineAmendment` text shape under the existing parent selector and unique live anchors. | Closed by the synthetic InlineAmendment production-path witness, anchor-mismatch negative, real `hist-1990-29-sch5-15-tma98-table` lowering/replay witness, typed rule-catalog entry, and commit `c84882c22`. |
| UK-TOT-008 | high | closed | source → legal-state / savings qualification | Source-owned savings admission previously treated a whole schedule structural repeal from the UK repeal table as a bounded repeal merely because the source row and source witness matched. The savings reference may preserve the schedule or part of it, so this path now remains conservatively withheld while exact body-provision/text-delete admissions remain available. | Closed by the synthetic schedule-root admission negative, real 2012 Medicines Regulations Sch. 1A/Sch. 2 production-path witness, the `ukpga/1968/67` miss regression, focused savings/replay suites (825 passed), and commit `58999d319`. |
| UK-TOT-009 | high | closed | evidence → claim promotion | A persisted manual claim whose effect id had drifted out of the refreshed feed validated in the schema-only mode and entered a claim index that could never emit a finding. Production promotion now requires an exact loaded effect subject; missing ids produce a cataloged blocking residual and cannot emit a finding. | Closed by the real `ao-2018-12-act-excl` production-path residual witness, bound/unbound authored-claim tests, full UK shard (`5411 passed, 14 skipped`), and commit `28cc806cb`. |
| UK-TOT-010 | high | closed | source → evidence / effect acquisition | Archive-backed effect loading previously parsed every indexed page after filtering only stale pages, so a page-one `totalPages` declaration could yield a plausible but incomplete effect prefix. A typed generation certificate now requires one valid page-one witness, every declared page, unique locators, payload presence/feed roots, and consistent page-count evidence before any effect row crosses into parsing/replay. | Closed by missing-page, duplicate-page-one, absent-count, malformed-generation negatives; the real `ukpga/1961/33` page-33 gap and `asp/2010/3` pages 4–7; an archive-wide read-only audit (14,435 complete, 19 incomplete, 26 ambiguous histories); and commit `ef4b952e2`. |
| UK-TOT-011 | high | closed | source → evidence / effect normalization | Archived feeds reused non-empty EffectId values for both semantically identical rows and competing variants, with no receipt or precedence boundary. The parser now retains one deterministic row for identical duplicates and withholds only conflicting identities while preserving unrelated rows. | Closed by synthetic identical/conflicting identity witnesses, the real `asp/2002/13` duplicate variants, and an archive-wide read-only census (1,616 identical duplicate groups/rows withheld; 579 conflicting groups across 44 statutes); commit `53e073461`. |
| UK-TOT-012 | high | closed | source → legal-state / action-family lowering | Letter-suffix structural payloads were blanket-promoted from REPLACE to INSERT, so a literal `For … substitute—` could be replayed as an invented sibling insertion. Lowering now requires the typed scoped `after … insert` source production and an anchor matching the target's numeric stem; substitution rows remain REPLACE and any absent-target recovery stays typed and strict-visible. | Closed by synthetic explicit-insert, mismatched-anchor, and `For … substitute—` negatives; the real-shaped `ukpga/2006/52 s.132(1A)` production compiler witness; the focused lowering/replay/schedule set (1,508 passed); and the cohesive action-family checkpoint recorded in §7. |
| UK-TOT-013 | high | closed | source / acquisition frontier | The acquisition classifier promoted any non-empty cached page over missing, malformed, or HTTP-error siblings, so a partially covered page set was reported as `feed_present_nonempty` and not as a frontier. A typed `feed_partial` state now preserves the successful page and every hard page defect while retaining the existing empty-terminal-page contract. | Closed by missing-payload and parse-error production-path tests, order-independent reason/diagnostic assertions, and total enum reachability; the current archive census found no mixed page set, so this is a latent false-green closure without a real-corpus witness. |
| UK-TOT-014 | high | closed | source → legal-state / action inference | Missing-action lowering previously let raw `repeal`/`replace`/`insert` mentions or unrelated `from … to` ranges choose a replay family. A bounded typed source-action recognizer now admits only complete amendment productions; unresolved surface mentions remain blocking residuals, and repeal-table recovery additionally requires an extracted table witness. | Closed by contextual/negated/range negatives, explicit imperative/passive and plural/omitting forms, production compiler guard-liveness, compound text-patch target bridging, and repeal-table schedule regressions (1,447 passed); cataloged residual `uk_effect_source_action_inference_unresolved_rejected`; commit `87793d5af`. |
| UK-TOT-015 | high | closed | legal-state / target-root authority | UK address canonicalization erased explicit `body` or unknown roots on schedule-shaped paths, allowing a path-kind fallback to silently reroute an address into the supplements compartment. Canonicalization now stamps only rootless legacy schedules and preserves explicit roots for the replay root firewall to reject. | Closed by the production canonicalize → replay path: explicit body/schedule mismatch leaves the statute unchanged and emits `root_path_mismatch_body_schedule`; unknown roots remain preserved for the existing `root_unknown_for_uk_statute` guard; 14 write-receipt/root tests passed; commit `5bd724767`. |
| UK-TOT-016 | high | closed | legal-state / target refinement | UK heading, carried-child, and numbered-entry refinements rebuilt `LegalAddress` from only path/special fields, silently dropping compartment roots and duplicate-label ordinal witnesses. Typed replacement now preserves unchanged address metadata; leaf-changing payload selectors retain ancestor ordinals but do not transfer a leaf ordinal to a different kind/label. | Closed by rooted/ordinal heading-facet production and direct refinement witnesses, source-carried child-text and numbered schedule-entry regressions (35 focused tests), targeted ruff/ty, and commit `1cb667bac`. |
| UK-TOT-017 | high | closed | surface → legal-state / target-root authority | Direct UK replay accepted a rootless schedule path by repeatedly inferring the supplements compartment from its first path kind. A typed replay-waist normalization now stamps the supplements root before validation, lookup, mutation, receipt, and event emission; rootless input remains only a source witness. | Closed by rooted rootless-schedule production replay, recovery diagnostics, 401 replay/write-receipt/apply tests, targeted ruff/ty, and commit `0f6e540a2`. |
| UK-TOT-018 | high | closed | evidence → legal-state / mutation boundary | UK recovery allowance admission previously checked only that a rule id was registered, so a valid rule string could be paired with an unrelated compartment path. The validator now requires rooted allowance paths to share the operation's target compartment (or the explicit whole-act body/supplements union). | Closed by the full apply-seam wrong-root guard-liveness witness and 415 replay/apply/write-receipt tests; targeted ruff/ty; commit `3861cbc5d`. |
| UK-TOT-019 | high | closed | legal-state / address carriers | Secondary UK target refiners were rebuilding `LegalAddress` from path-only fields, dropping explicit compartments and duplicate-label ordinal witnesses during child/parent/table/schedule derivation. The audited family now uses typed replacement with coordinate-frame filtering, and every remaining address-bearing constructor/projection is classified by the W0B inventory. | Closed by the accumulated rooted/ordinal production witnesses and the zero-forbidden/unclassified 588-site catalog ratchet; reopen only for a new unclassified carrier. |
| UK-TOT-020 | high | closed | legal-state / replay recovery | UK replay diagnostics once rebuilt recovery parent/host/child addresses without carrying the primary target's compartment root or ordinal frame. All derived addresses now use typed rooted/ordinal carriers or are explicitly classified as non-authoritative display/source witnesses. | Closed by the rooted/ordinal diagnostic-prefix production witness, replay/write-receipt regressions, and the complete inventory ratchet; no recovery projection remains unclassified. |
| UK-TOT-021 | high | closed | legal-state / replay and lowering carriers | Invariant-scope lookup, replace/renumber recovery, source-text rebound, insertion anchors, metadata correction, enacted schedule-row refinement, and whole-Act snapshots now preserve rooted/ordinal metadata through typed replacement or explicit forest roots. The complete constructor/projection inventory is classified. | Closed by the accumulated replay/schedule production witnesses and the zero-forbidden/unclassified inventory check. |
| UK-TOT-022 | high | closed | evidence / lowered-witness persistence | JSON-safe UK lowered-witness sidecars previously serialized only path and facet, so rooted or duplicate-label targets lost their compartment and ordinal identity during rehydration. The codec now persists/restores `root` and `ordinals`, rejects malformed present shapes, and keeps omitted legacy fields compatible. | Closed by rooted/ordinal sidecar round-trip and strict malformed-carrier witnesses plus the full replay/write-receipt shard (406 passed); targeted ruff/ty; commit `3fe5a903a`. |
| UK-TOT-023 | high | closed | projection / replay snapshots | UK physical/top-level replay snapshots rebuilt `LegalAddress` from path only, so a schedule snapshot could be projected as a body target when labels overlapped. Snapshot emission now carries the operation root and stamps schedule-shaped physical paths as supplements in the legacy rootless case. | Closed by the rooted production snapshot witness plus 17 replay/root/whole-act regressions; targeted ruff/ty; commit `135f03cf8`. |
| UK-TOT-024 | high | closed | legal-state / source and table target carriers | Letter-suffix anchors, pseudo-definition parents/children, mixed repeal-table parents/children, and fee-table refinements now preserve compartment roots and surviving duplicate-label ordinal witnesses through typed replacement, prefix filtering, and extension inheritance. Remaining source/table projections are explicitly classified. | Closed by the rooted/ordinal source/table witnesses, focused schedule/replay suites, and the complete inventory ratchet. |
| UK-TOT-025 | high | closed | legal-state / replay and lowering target reductions | Schedule-parent retargets, schedule-part payload normalization, table-marker parent reductions, mixed repeal-table splits, table-cell text context, and source-carried sibling extensions now preserve the complete root/ordinal frame through typed replacement. The remaining path-derived displays are explicitly non-authoritative wrappers. | Closed by the rooted/ordinal source-sibling witness, schedule/replay suites, and the complete inventory ratchet. |
| UK-TOT-026 | high | closed | evidence / replay recovery projections | Recursive descent, source-parent schedule-item recovery, table ancestor-candidate diagnostics, and nested-renumber child derivation now carry the selected target root and ordinal frame. All remaining diagnostic/display projections are classified as typed identity tokens or intentional path-only output. | Closed by the target-resolution and replay suites plus the zero-forbidden/unclassified inventory ratchet. |
| UK-TOT-027 | medium | closed | evidence → legal-state / manual claim lowering | A validated appropriate-place table-row claim could name a `schedule-*` container but still emitted a rootless target, deferring the compartment proof to replay's legacy stamp. The claim gate now emits an explicit supplements root for schedule containers while preserving body-section behavior. A separate deterministic subfamily is now admitted: canonical definition-entry parsing accepts the corpus form `at the appropriate place, insert—`, lowers a typed alphabetical-list marker, and replay inserts only into a source-marked structured Definition list after proving one unique live boundary; generic/list claims and ambiguous or unmarked targets remain on the manual frontier. | Closed for the named carrier-accounting question by the 15-carrier AST inventory/catalog ratchet: every primary UK claim dataclass and every manual-store claim kind has reviewed authority and target-boundary metadata; field, kind, authority, boundary, and target-field drift fail CI. Generic/list claims and ambiguous placement remain conserved manual frontiers, not replay authority. |
| UK-TOT-028 | medium | closed | source → evidence / schedule-note target carrier | The explicit UK `Schedule + Group + Note` parser now stamps `root="supplements"` directly while preserving the non-executable `subparagraph` carrier; ordinary schedule canonicalization remains unchanged. Its rejection and diagnostic projections are included in the complete identity inventory. | Closed by direct helper, `affected_provisions` production path, child-item, and multi-child negative witnesses; full schedule compiler and the inventory ratchet. |
| UK-TOT-029 | medium | closed | legal-state / replay preparation address carriers | UK point-alias preparation now normalizes operation targets, anchors, destinations, and the neutral `move_destination` rider through one typed alias carrier, preserving roots and ordinal frames. The no-current-producer rider remains explicitly covered rather than silently dropped. | Closed by the production prepare-path rooted/ordinal move-destination witness, replay/adjudication regressions, and the complete inventory ratchet. |
| UK-TOT-030 | high | closed | legal-state / replay target resolution | UK target lookup cached only the path and resolver flags, then used an EID or first candidate even when a typed `LegalAddress.ordinals` frame selected a duplicate sibling. Lookup now bypasses EID for ordinal-bearing targets, selects ordinal schedule roots and child/recovery candidates, and keys the cache by root plus ordinals; out-of-range ordinals remain unresolved. | Closed by production-path duplicate body-section REPLACE, duplicate schedule-root rooted/rootless lookup, cache-separation assertions, full replay/adjudication and schedule suites, and the complete address-carrier inventory. |
| UK-TOT-031 | high | closed | evidence → legal-state / conserved replay accounting | UK conserved replay attributed landed writes by `op_id` counts, so a prepare-filtered leg and a landed leg sharing an id could swap accepted/rejected ownership. Preparation now carries original input positions through normalization and ordering, the replay seam emits one landed boolean per preparation-accepted position, and the conserved filter joins those positions directly. Duplicate ids remain legal descriptive labels, never partition identity. | Closed by the production same-id malformed-then-landed witness, UK replay/adjudication/apply/receipt/guard set (422 passed), full schedule compiler (1,437 passed), targeted ruff/ty, and commit `535f2f0d2`. |
| UK-TOT-032 | high | closed | source → evidence → legal-state / typed replay waist | Structured-tail child replacement replay re-derived the parent trim selector from raw amendment text after the typed source-family lowerer had already owned the construction. That late parser could authorize a parent mutation for a raw-only operation. Lowering now validates and carries a typed selector/anchor/range witness in the lowered sidecar; replay requires the registered rule plus that carrier and otherwise leaves the parent untouched by this recovery. | Closed by source-shaped lowering sidecar assertions, typed replay recovery for `following`/`from … to the end` selectors, raw-only no-trim production-path negative, malformed-selector residual, UK replay/adjudication/source/write-receipt set (788 passed), full schedule compiler (1,437 passed), targeted ruff/ty, and commit `44c42b1e3`. Other replay recovery families remain subject to the same §1.12 audit. |
| UK-TOT-033 | high | closed | legal-state / replay lineage and target resolution | UK RENUMBER special-shape helpers compared source and destination paths without comparing their compartment roots. A body source could therefore be relabeled using a supplements-root destination carrier that was never a valid relocation authority. Replay now canonicalizes both addresses and rejects cross-compartment destinations before every RENUMBER shape; a typed MOVE/migration lane remains the required future owner for actual relocation. | Closed by the production cross-root relabel reproduction, catalogued `uk_replay_renumber_root_mismatch` source-shape residual, replay ownership/catalog checks, full replay shard (398 passed), schedule compiler (1,438 passed), write-receipt/apply/guard set (26 passed), targeted ruff/ty, and commit `ca6a98adb`. |
| UK-TOT-034 | high | closed | legal-state / replay conservation | The neutral `MOVE` action reached UK replay dispatch even though no UK relocation/migration lowerer exists, raising an unowned `ValueError` and losing the rejected lane. Dispatch now emits the existing strict-blocking unsupported-action finding with reason `uk_move_relocation_unlowered`, preserves the destination witness, and leaves the statute unchanged; conserved replay reports the op as rejected. | Closed by the production unsupported-MOVE witness, full replay shard (399 passed), schedule compiler (1,438 passed), replay-conservation/guard/write-receipt set (35 passed, one expected skip), targeted ruff/ty, and commit `b570e09b1`. |
| UK-TOT-035 | high | closed | legal-state → evidence / lineage projection | UK migration-event projection treated rooted mutation paths as literal `LegalAddress.path`, dropping the body/supplements compartment and making lineage events ambiguous. The emitter now decodes the `lawvm_root` evidence prefix into `LegalAddress.root` and compares root plus parent path when classifying renumber versus move; `MutationEvent` still carries no ordinal witness. | Closed by synthetic rooted-path and production body-RENUMBER regressions, replay/migration/lineage set (422 passed), schedule compiler (1,438 passed), replay-conservation/write-receipt set (34 passed, one expected skip), targeted ruff/ty, and commit `ae2d9e9fb`. Ordinal carrier preservation remains open. |
| UK-TOT-036 | high | closed | legal-state → evidence / lineage timing | UK migration projection emitted an empty effective date because `MutationEvent` had no source-time carrier; lineage ordering therefore could not be derived from the replay witness without a semantic reach-back. The shared event now carries `source_effective`, UK replay stamps it at the root-projection seam, and the emitter forwards it to `MigrationEvent.effective`; synthetic events without a date remain explicit legacy residuals. | Closed by effective-date synthetic and production replay/wiring regressions, replay/adjudication set (427 passed), schedule compiler (1,438 passed), conservation/write-receipt set (34 passed, one expected skip), targeted ruff/ty, and commit `f2addc0c0`. Ordinal coordinates remain an open carrier limitation. |
| UK-TOT-037 | high | closed | legal-state → evidence / lineage identity | UK migration events projected label-only mutation paths, so a duplicate-labelled source/destination pair lost the typed ordinal frame even when replay had selected the second occurrence correctly. The shared `MutationEvent` now carries source target and destination ordinal witnesses; UK stamps them from typed operation addresses at the rooted projection seam, and the emitter filters them against each event path before constructing lineage addresses. Legacy events without ordinal metadata remain valid and no raw-tree reach-back is introduced. | Closed by the production duplicate-section RENUMBER witness, replay/migration/lineage set, replay/adjudication/apply set, core mutation-event set, targeted ruff/ty, and the complete identity inventory. |
| UK-TOT-038 | high | closed | source → legal-state / cross-heading target resolution | Standalone UK `Pblock` cross-heading payloads lowered to an empty `crossheading:` target that replay correctly blocked, while combined section lists could lose the heading payload. Lowering now binds the payload to a named section/article anchor, preserves the explicit body/supplements root, and carries the typed placement/identity witness. Multi-target Pblocks select only a uniquely matching first numbered child; unmatched or non-section/article shapes remain residuals. | Closed by body/schedule duplicate-label replay, combined-list and unmatched-witness negatives; heading-facet set (19 passed), focused schedule heading/cross-heading set (80 passed), full schedule compiler (1,438 passed), targeted ruff/ty, and commit `6c30b81c0`. |
| UK-TOT-039 | high | closed | legal-state / replay no-op accounting | An already-empty whole-act repeal rebuilt an equal `IRStatute` and emitted `whole_act_repealed` when callers invoked `UKReplayExecutor.apply_op` directly; only the higher apply seam retracted that fabricated side channel. The executor now guards the empty forest before copy-on-write, preserving exact identity and zero events/receipts for both direct and seam lanes. | Closed by the direct executor witness, conserved empty-whole-act/no-op tests, whole-act receipt tests (21 focused passed), targeted ruff/ty, and commit `597d5fda5`. |
| UK-TOT-040 | high | closed | legal-state / replay no-op accounting | Direct UK replay could still rebuild equal states for byte-identical section REPLACE and other no-write helpers, leaving `MutationEvent`, snapshot, recovery, serial, or lookup-cache residue even though the apply seam later reported `applied=False`. The executor now reconciles every direct transition against the full-statute diff and restores exact pre-op identity and per-op side channels on an empty diff. | Closed by direct identical-REPLACE and whole-act witnesses, no-op/root/receipt set (38 passed), replay/migration/lineage set (428 passed), targeted ruff/ty, and commit `7366eca63`. |
| UK-TOT-041 | high | closed | legal-state → evidence / direct replay side channel | The supported direct `UKReplayExecutor.apply_op` lane emitted relative mutation paths while seam-routed replay projected the same writes into the collision-free body/supplements forest frame. A direct caller could therefore lose compartment identity for equal labels, and rootless schedule operations could expose a different event coordinate than their receipts. Direct dispatch now projects newly emitted events with the stamped typed operation before no-op reconciliation; seam projection remains idempotent. | Closed by direct body and rootless-schedule mutation-event witnesses, replay/adjudication/receipt/migration set (449 passed), full schedule compiler (1,438 passed), targeted ruff/ty, and commit `83c863710`. |
| UK-TOT-042 | high | closed | source → legal-state / typed fragment waist | UK fragment deduplication keyed only the serialized selector, replacement, and start occurrence. Distinct range suffixes, child scopes, end occurrences, or connector tails could therefore collapse into one candidate before lowering, silently dropping executable scope. Deduplication now keeps provenance out of identity but includes every semantic optional field carried by `UKTextRewriteFragment`; exact semantic duplicates still coalesce. | Closed by the production dedup helper witness preserving paragraph/subsection suffixes while removing an exact duplicate; parser/selector suite (356 passed), downstream effect-tooling (264), replay/adjudication (399), schedule compiler (1,438), targeted ruff/ty, and commit `f1e7aa704`. |
| UK-TOT-043 | high | source → legal-state / typed fragment scope | UK's generic `omit paragraph` recognizer was suppressed whenever any definition-child omission used the same label, so a separately scoped paragraph omission could vanish before lowering. Suppression now uses source-span overlap with the typed definition-child production; only the overlapping duplicate is removed, while an independent same-label clause remains a conserved fragment. | Closed by production parsing of scoped and independent `paragraph (d)` omissions, parser/selector suite (357 passed), effect-tooling/replay suite (663), schedule compiler (1,436 passed; two archive-only farchive schema failures), targeted ruff/ty, and commit `f3a2c9e72`. |
| UK-TOT-044 | medium | source → evidence / typed fragment provenance | The reversed-order `substitute X for Y` fallback emitted an executable fragment without a stable rule id, leaving its parser production uncatalogued and weakening the evidence path for the resulting rewrite. The fallback now carries a named module-level rule id, the UK spec ledger describes it, and legacy selector serialization remains unchanged. | Closed by the production reversed-order parser witness, parser/selector suite (358 passed), effect-tooling/replay suite (663), catalog/meta checks (20 passed), targeted ruff/ty, and commit `74223c20b`. |

| UK-TOT-045 | medium | source → evidence / typed fragment provenance | The generic `the words X is replaced with Y` production emitted an executable fragment without a stable rule id, leaving a common passive rewrite family outside the provenance ledger. The parser now carries a named module-level rule id and catalog entry while preserving the same literal selector and replacement. | Closed by the production `Alpha`→`Beta` parser witness, parser/selector/catalog set (363 passed), effect-tooling/replay set (663 passed), targeted ruff/ty, and commit `2cc5300e9`. |

| UK-TOT-046 | high | closed | source → projection / transition-graph timing | The UK transition-graph adapter derived an enacted date from the statute-id year when XML metadata lacked a date, turning a publication identifier into a false commencement witness. It also filtered undated operations out of every materialization without a residual. The adapter now accepts only one valid XML `ukm:EnactmentDate`, records a typed unavailable-date pathology when absent/ambiguous, and conserves every undated op in the bundle with a typed withheld-operation pathology while keeping it out of date-specific replay. | Closed by the production bundle-runner fakes covering valid, missing, and conflicting date metadata plus dated/undated operations; transition-graph/catalog/tooling set (9 passed), targeted ruff/ty, and commit `17604b0d0`. |
| UK-TOT-047 | high | closed | evidence / strict replay admission | The conserved UK fold captured its strict-dossier adjudication slice only after the per-op loop, so seam-drained mutation-boundary observations could be present in the ledger yet excluded from strict trigger evaluation. The fold now records its start index before preparation/replay and passes that typed boundary to the fold-exit gate. | Closed by a production-lane sibling-escape materializer through `replay_uk_ops`: the seam emits `uk_replay_mutation_boundary_per_op_violation_observed` and strict admission raises `UKStrictDossierRejected`; all 7 strict-fold tests, targeted ruff/ty, and commit `10b8e746b` passed. |
| UK-TOT-048 | high | closed | evidence / strict replay admission | The bare UK replay lane allocated its strict adjudication ledger only inside the fold-exit helper. When strict callers omitted the public `adjudications_out` sink, per-op seam observations were drained before that allocation and could not reach strict admission. Strict replay now allocates the internal ledger before preparation and the seam loop, preserving the public-sink-free path while retaining the complete evidence account. | Closed by a production-path sibling-escape materializer with no adjudication sink: strict replay raises `UKStrictDossierRejected`; all 8 strict-fold tests, 420 focused replay/adjudication tests, targeted ruff/ty and ty, and commit `8f88a39c7` passed. |
| UK-TOT-049 | high | closed | legal-state → evidence / mutation-boundary receipts | A typed table-row INSERT copy-on-writes its containing table, but the UK receipt previously described the containing section/subsection as a created path. The independent observed-write audit therefore reported an unexplained violation even though the mutation event exposed the physical table path. Receipt emission now records the landed table diff in `replaced_paths` and carries the registered `uk_effect_table_entry_row_insert` recovery rule for the provision → table placement. Ordinary structural INSERT receipts remain unchanged. | Closed by the production `replay_uk_ops(..., write_receipts_out=...)` table-row witness, exact landed/hash assertions, independent observed-write audit, and the existing mutation-event family; focused receipt/replay set: 418 passed; full UK shard: 5,470 passed, 16 skipped; targeted ruff/ty and diff checks clean; commit `a54193b6d`. |
| UK-TOT-050 | medium | closed | evidence / rooted coordinate namespace | The synthetic whole-statute receipt subject used the same `lawvm_root:forest` coordinate that an explicit compartment root named `forest` would project to, making the rooted evidence frame non-injective and allowing a malformed address to masquerade as a whole-statute subject. The core projection waist now reserves that label and fails loudly before receipt/boundary projection; ordinary frontend-local roots remain unchanged. | Closed by the production apply-seam guard-liveness regression (`apply_op` rejects the reserved explicit root before boundary projection), the 430-test seam/replay/receipt set, changed-module Ty/Ruff checks, and commits `d06fe34a6` + `98e161a19`. |
| UK-TOT-051 | medium | closed | evidence → legal-state / manual claim lowering | A validated generic appropriate-place claim emitted a `list/<eid>/entry/<label>` address with an `ITEM` payload, but the UK IR/replay waist has no `list`/`entry` carrier or selector. The production compile → replay path therefore produced `uk_replay_missing_root_parent_shape_gap` instead of a materialized claim. The gate now admits only the typed table-row container; generic placement claims remain visible evidence with a named withheld residual and no replay op. | Closed by the production generic-claim guard-liveness witness, table-row positive control, 47-test claim/realization/replay-gate set, catalog/meta ratchets, targeted Ruff/Ty, and commit `46caceee0`. |
| UK-TOT-052 | high | closed | source → evidence / effect acquisition | Archive-backed effect-generation failures were emitted only when callers supplied the dedicated feed-parse sink. The ordinary `compile_ops_for_statute(..., effect_diagnostics_out=...)` path could therefore return zero operations with no acquisition residual, making an incomplete feed look like a clean no-op. The pipeline now bridges feed-generation diagnostics to the general evidence sink when the dedicated sink is omitted, while preserving the explicit-sink split and lightweight loader compatibility. | Closed by the incomplete three-page production-path witness (`ops=[]` plus blocking `uk_effect_feed_generation_incomplete_rejected` with `missing_pages=(3,)`), full schedule compiler (1,439 passed), evidence/tooling/acquisition sets (18 + 264 + 94 + 29 passed with only existing skips), targeted Ruff/Ty, and commit `fcf86d7cc`. |
| UK-TOT-053 | high | closed | source → legal-state / schedule payload normalization | A whole-schedule affecting-act payload can encode substantive direct `<P>` prose as `schedule_entry` because the shared schedule parser also serves list-entry source shapes. Replaying that payload under a schedule root violated the canonical nesting invariant and left a replay-bug adjudication. Lowering now promotes only entries carrying the exact source witness `source_tag=P` plus `source_context=schedule_body` to unlabelled paragraphs, preserves the original rule/source attributes, and leaves list-item entries untouched. | Closed by synthetic positive/negative normalizer witnesses, the real `ukpga/2018/12` → DUAA 2025 Schedule A1 compile → replay path (no `uk_replay_tree_invariant_violation`), schedule payload shape suite (12 passed), schedule compiler (1,439 passed), replay adjudications (399 passed), full UK shard (5,475 passed, 16 skipped), catalog/Ruff/Ty gates, and commit `2e6d29dab`. |
| UK-TOT-054 | high | closed | evidence → projection / proposed-law branch address identity | Structured proposed-law import accepted only `target_path`, so explicit compartment roots and duplicate-label ordinal selectors were dropped before branch-edge and impact projection. Even direct typed specs lost ordinal identity when `LegalAddress.__str__` was used as the branch target/text-map key, causing duplicate targets to share one projected text. The importer now validates and carries `target_root`/`target_ordinals`, and branch projections use the existing ordinal-aware identity token. | Closed by structured-root/ordinal import and malformed-carrier negatives, a duplicate-target two-row production projection witness, branch authority/projection tests (49 passed), the serial full UK shard (5,481 passed, 16 skipped), targeted Ruff/Ty, and commit `97cf09d97`. |
| UK-TOT-055 | high | closed | legal-state → projection / effect graph wire | The shared `legal_address_wire` projection emitted path and root but omitted sparse duplicate-label ordinals, so an effect/lifecycle graph could no longer distinguish a selected second schedule/section occurrence from the first. The loss was reproduced directly and through `effect_graph_wire`; ordinal-bearing addresses now add the typed ordinal frame while ordinary body/rootless wire shapes remain byte-compatible. | Closed by direct legal-address wire and public `effect_graph_wire` witnesses, core effect/compile suite (102 passed), targeted Ruff/Ty, and commit `137f3fbbd`. |
| UK-TOT-056 | high | closed | legal-state → evidence / replay target recovery identity | UK replay recovery adjudications rendered a physically resolved target with `str(LegalAddress)`, dropping sparse duplicate-label ordinals even when the typed resolver selected the requested occurrence below a transparent Part wrapper. The recovery address helper now carries only proven prefix/suffix ordinal coordinates and renders the stable identity token for recursive and physical-bound evidence; no replay scope is widened. | Closed by the production duplicate-section ordinal replay witness, replay-adjudication module (400 passed), full UK shard (5,482 passed, 16 skipped), targeted Ruff/Ty, and commit `9ad692355`. |
| UK-TOT-057 | high | closed | legal-state → evidence / replay adjudication identity | Shared UK replay detail builders and source-backed recovery diagnostics rendered valid `LegalAddress` carriers with the display form, so sparse duplicate-label ordinal selectors disappeared from `target`, `source_target`, and recovered parent/host fields even when replay selected the correct occurrence. The evidence waist now uses the stable identity token for valid addresses while preserving bounded malformed-carrier witnesses; target-resolution lookup and recovery paths carry the same token. | Closed by duplicate-section and duplicate-schedule production recovery witnesses, malformed-target conservation, replay-adjudication module (401 passed), full UK shard (5,483 passed, 16 skipped), targeted Ruff/Ty, and commit `945c41704`. |
| UK-TOT-058 | high | closed | legal-state → evidence / timeline projection identity | The production `replay_uk_ops` seam still took the EID fast path for an ordinal-bearing target, so duplicate enacted labels could mutate the first match even though direct target resolution honored the typed occurrence selector. Physical snapshot binding then had only label/kind paths and either selected the first duplicate or widened to a top-container snapshot, losing the selected node's identity. The seam now bypasses EID shortcuts when `LegalAddress.ordinals` is present; physical and top-level snapshots shift selectors through proven wrapper prefixes and canonical projection paths, and resolve duplicate roots/siblings by occurrence without iteration-order fallback. | Closed by wrapped and unwrapped duplicate-section production replay/snapshot witnesses, snapshot/replay-adjudication set (410 passed), receipt/migration/timeline set (69 passed), serial full UK shard (5,485 passed, 16 skipped), targeted Ruff/Ty, and commit `620808ef9`. |
| UK-TOT-059 | medium | closed | legal-state → replay index lifecycle/performance | Warm UK EID and tree-path indexes were discarded after a value-equal CoW attempt or a path-walk removal, forcing a full-tree rebuild on the next lookup; ordinary ancestor rekeys also allocated snapshots of every index entry even though they only replaced existing keys. The replay seam now restores the exact pre-op index state on no-op rollback, rekeys path-walk removals through the bounded CoW chain, and updates live index views without whole-dictionary snapshots. | Closed by value-equal rollback and path-walk warm-index witnesses, UK replay/receipt/CoW set (51 passed), replay-adjudication + schedule compiler set (1,838 passed, 2 skipped), targeted Ruff/Ty, and commit `76a2dc43a`. |
| UK-TOT-060 | high | closed | legal-state → projection / rooted PIT materialization | Source-owned whole-Act all-occurrences text patches updated every matching node in memory, but their timeline snapshots collapsed duplicate top-level labels to the first body/schedule occurrence and dropped the compartment root; rooted schedule snapshots were then overlaid through a rootless supplement parent and could disappear from PIT output. The snapshot carrier now retains the proven supplement/body root and top-level ordinal, emits one snapshot per changed occurrence, and the supplement materializer promotes legacy rootless schedule keys only within the proven supplement lane. | Closed by the duplicate body/schedule whole-Act replay → snapshot → compile-timeline → PIT witness (state, exact two snapshot targets, and materialized text), the existing schedule-root/ordinal timeline set, UK physical snapshot set (10 passed), replay/adjudication + schedule compiler set (1,838 passed, 2 skipped), the archive-backed full UK shard (5,488 passed, 16 skipped), core apply-seam rooted-metric/boundary set (23 passed), and targeted Ruff/Ty. |
| UK-TOT-061 | high | closed | legal-state → evidence / mutation-event identity | Whole-Act fan-out mutation events projected changed paths from a coarse forest diff, so a schedule replacement could be labeled under the body root and duplicate body/schedule occurrences had no event-level ordinal witness. The typed `MutationEventCoordinate` carrier now preserves each replaced path's compartment root and all proven sparse ordinal ancestors; rooted event paths use those coordinates instead of guessing from the diff or rendered labels. | Closed by duplicate body/schedule and nested duplicate production-event witnesses (11 physical-snapshot tests), malformed-coordinate validation (18 mutation-event tests), replay/adjudication + schedule compiler set (1,840 passed), targeted Ruff/Ty, and commit `40bf48653`. |
| UK-TOT-062 | high | closed | source → legal-state / cross-heading insert lowering | Four source-owned `ukpga/2020/17` inserts used the existing-heading wording `in the italic heading before ...`, and one used `before section ..., insert as an italic heading, ...`; the recognizers previously left these typed cross-heading candidates as blocking residuals. The bounded inline context and structural insert productions now admit only those explicit heading carriers, while body-target mismatches and unquoted heading nouns remain rejected. | Closed by synthetic positive/negative fragment and replay witnesses, four real `ukpga/2020/17` production rows, the focused heading-facet set (20 passed), full UK shard (5,493 passed, 16 skipped), source-first replay bench (`ops=700`, `blocking_lowering=12`, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `8268245dd`. |
| UK-TOT-063 | high | closed | source → legal-state / definition-child overlap lowering | A real `ukpga/2020/17` definition-child omission said to omit paragraph (c) “and the ‘or’ before it”. The generic omission fragment carried no owner for that connector, leaving the source-owned overlap residual and risking deletion of the wrong child's punctuation. The typed source-definition elaborator now emits a bounded preceding-child connector selector; replay admits only a unique metadata-owned sibling with the same definition term, records the named recovery observation, and then applies the child repeal. | Closed by the compact parser witness, source-context compiler witness, wrong-term negative, enacted `ukpga/2020/17` compile → replay witness (two typed text patches, child c removed, child b connector conserved), focused overlap set (12 passed), full UK shard (5,498 passed, 16 skipped), source-first bench (`ops=702`, `blocking_lowering=11`, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `4dd4db4ac`. |
| UK-TOT-064 | high | closed | source → legal-state / mixed heading-body insertion lowering | Three real `ukpga/2020/17` rows named a heading phrase inside the target provision, including two schedule subparagraph inserts and one `in the heading and in subsection (1)` insert. The cross-heading prefilter previously promoted these target-local quoted anchors to a heading facet or rejected the body-target mismatch. The bounded parser production now carries one typed insertion fragment; lowering emits the body patch and, for the mixed section row, a parent heading-facet patch with the compartment/ordinal-preserving address prefix. | Closed by parser, synthetic compile, real schedule compile/replay, and target-local negative witnesses; focused parser/catalog/schedule gates (287 + 5 + 1,445 passed), full UK shard (5,503 passed, 16 skipped), source-first bench (`ops=706`, `effect_rows=2,718`, `blocking_lowering=8`, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `8dcaf2e48`. |
| UK-TOT-065 | high | closed | source → legal-state / schedule-item omission target alias | Three real `ukpga/2020/17` word-omission rows say “at the end of paragraph (a/b)” while the exact enacted targets are lettered `item` nodes under numbered subparagraphs. The final-word recognizer previously treated the drafting-kind spelling as a target mismatch and withheld all three operations. It now admits only the source-witnessed paragraph→item alias when the explicit subparagraph parent and child label agree; wrong-item labels remain blocking. | Closed by the synthetic alias/negative compile witness, three archived compile→replay witnesses (the final “and” removed from the exact item while commas remain), full schedule + real omission set (1,448 passed), full UK shard (5,505 passed, 16 skipped), source-first bench (`ops=709`, `effect_rows=2,718`, `blocking_lowering=5`, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `2ee4e7394`. |

| UK-TOT-066 | high | closed | source → legal-state / bounded savings-qualified schedule repeal | The savings-repeal admission guard classified every schedule-descended `REPEAL` as a whole-schedule mutation, so four `ukpga/2020/17` source rows that explicitly omit nested paragraphs remained blocked despite carrying exact leaf boundaries. The guard now withholds only a whole `schedule` target; named nested paragraph/child repeals remain source-owned typed operations, while the whole-schedule negative and real saved-schedule regressions stay blocked. | Closed by the synthetic nested-paragraph admission plus whole-schedule negative, four archive-backed `ukpga/2020/17` compile→replay witnesses (Schedules 14, 15, and 22), focused savings set (29 passed, 3 skipped), full UK shard (5,507 passed, 16 skipped), source-first replay bench (`ops=718`, `effect_rows=2,718`, `blocking_lowering=1`, `replay_adjudications=3,240`, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `a239250f6`. |
| UK-TOT-067 | high | closed | source → legal-state / structured definition-tail replay | Four real `ukpga/2020/17` definition-child rows target text after a nested `OrderedList` (`words following paragraph ...`), but the CLML parser previously retained only the definition intro and children, silently dropping the source-owned tail and leaving synthetic selector gaps. The parser now carries `uk_post_child_text_tail` on the definition parent; replay requires one metadata-owned final child and rewrites only the marked tail, preserving child structure and terminal punctuation. An unmarked legacy flat-tail path remains explicit and strict-blocked. | Closed by the synthetic parser/replay positive and unmarked fallback control, four archive-backed `ukpga/2020/17` compile→replay witnesses, definition-related focused set (94 passed), full UK shard (5,511 passed, 16 skipped), source-first replay bench (`ops=718`, `effect_rows=2,718`, `blocking_lowering=1`, `replay_adjudications=3,246`, peak RSS 599 MB, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commits `1b97943ff` and `5f2359e09`. |
| UK-TOT-068 | high | closed | source → legal-state / body-table row insertion ownership | Three real `ukpga/2020/17` rows used the local-list `after the entry for … insert` recognizer even when their target metadata named only subsection `(1)`; with a direct tabular payload, replay then routed to a schedule carrier and withheld explicit predecessor inserts. Lowering now defers only non-schedule selectors carrying an owned table payload to the canonical table-row lane, stamps the direct payload as the table-carrier witness before source-parent binding, and preserves the exact entry-group anchor plus unique subsection-one table recovery. The dependent 2025 row remains default-blocked without its predecessor claim; the authored NI claim now supplies an opt-in source-bound closure. | Closed by the synthetic table-group positive, ordinary non-table local-list negative, archive-backed `ukpga/2020/17` compile→replay witnesses for `ukpga/2022/37` and `ukpga/2023/15`, full schedule compiler (1,450 passed), source-first bench (`ops=718`, `effect_rows=2,718`, `blocking_lowering=1`, `replay_adjudications=3,246`, peak RSS 607 MB, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and this checkpoint commit. |
| UK-TOT-069 | high | closed | source → legal-state / schedule paragraph-item tail substitution | The enacted Schedule 20 amendment says `in paragraph 5, for the words following “where” substitute — a … b …`, while the affected target names the range `Sch. 20 para. 5(a)(b)`. The generic anchor-to-end text lane previously emitted two text patches against absent item descendants, leaving the parent/child shape unresolved. A bounded sibling production now requires the source row, schedule paragraph, exact two item labels, and payload label sequence to agree, then lowers the existing typed structured-tail witness with `TEXT_AFTER_<anchor>_TO_END`; replay trims the parent once and materializes the two owned items. | Closed by the synthetic positive and source/target mismatch negative, the archive-backed `key-ed6559e7fdcb95223cbfcc45dd74e153` compile→replay witness, full schedule compiler (1,454 passed), full UK shard (5,516 passed, 16 skipped), source-first bench (`ops=718`, `effect_rows=2,718`, `blocking_lowering=1`, `replay_adjudications=3,249`, peak RSS 607 MB, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `558e446e5`. |
| UK-TOT-070 | high | closed | source → legal-state / explicit table-target carrier precedence | Direct tabular payloads were marked `source_names_table=True` unconditionally, so an explicit affected target such as `s. 98 Table` could be reclassified as source-named table evidence and lose the typed-target carrier lane. The direct-payload observation now applies only when no explicit `Table` marker owns the carrier; marker targets retain `source_names_table=False` and the unique-descendant typed-target recovery. | Closed by the synthetic direct-payload/explicit-target regression, the real Finance Act 2014 table-entry witness, body-table positives/negatives, full UK shard (5,516 passed, 16 skipped), targeted Ruff/Ty, and commit `558e446e5`. |
| UK-TOT-071 | high | closed | source → legal-state / definition-child at-end insertion | The real Sentencing Act 2026 row `at the end of paragraph (a), insert “or”` is extracted beneath a parent naming the definition of “relevant failure”, so the parent context omits the child label. Generic `TEXT_FROM__TO_END` lowering therefore reached replay with two descendant paragraph-`a` candidates and produced ambiguous/not-found residuals. A bounded source-context rule now binds the explicit child label only when the typed terminal target is the same paragraph, emits a typed definition-child selector, and refines replay to the containing section; unnamed-definition and non-paragraph shapes remain withheld. | Closed by synthetic named-definition positive/unnamed-definition negative, archive-backed `key-c63f65eb68978f42ae6c5918bf07dfce` compile → replay witness (child `a` changes, child `b` remains unchanged), focused catalog/replay set (67 passed), full UK shard (5,519 passed, 16 skipped), source-first `ukpga/2020/17` bench (718 ops, 3,055 lowering observations, one existing table appropriate-place blocker, 3,251 adjudications, 98.4% replay EID, effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `027b2b88c`. |
| UK-TOT-072 | high | closed | source → legal-state / schedule paragraph carrier | The real Police, Crime, Sentencing and Courts Act 2022 row `after paragraph (b) insert ..., and c ...` is extracted with affected metadata naming the new child `Sch. 16 para. 14(2)(c) and word`. The prior sibling connector lowerer treated that metadata as the containing parent and appended another `item:c`, so the anchor and insertion targeted absent descendants and replay emitted `uk_replay_schedule_paragraph_carrier_gap`. A typed `inserted_child` mode now admits the metadata terminal child only when its label and kind agree with the source-owned sibling; it derives the anchor from the containing parent, keeps the payload target at the named child, and retains ordinary containing-parent rows as `target_mode=parent`. | Closed by the synthetic inserted-child positive and ordinary-parent mode guard, archive-backed `key-5ead9a32dee7089766be650c59edd7df` compile → replay witness (items `b` and `c` land under Schedule 16 paragraph 14(2)), full schedule compiler (1,459 passed), replay-adjudications shard (403 passed), serial full UK shard (5,521 passed, 16 skipped), source-first `ukpga/2020/17` bench (722 ops, 2,718 effect rows, 3,055 lowering observations, 3,256 adjudications, no schedule-carrier/target-ambiguous/target-not-found rows; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `220980c91`. The separate `uk_empty_schedule_shape_gap` residual remains classified as a source-shape frontier. |
| UK-TOT-073 | high | closed | source → legal-state / each-provision parent text insertion | Two real Schedule 22(83) child rows (`s. 234(2)(b)` and `s. 399(c)(v)`) carried only their target citations, while a broad ancestor carried an unrelated substitution. The lowerer now admits the nearest source parent only when it explicitly says `In each of the following provisions, after “X” insert “Y”`, combines that typed quoted-anchor fragment with the child target, and blocks broader ancestor recovery when a nearer amendment instruction is present. | Closed by the synthetic parent positive and nearest-instruction guard, archive-backed `key-32268d60248dcf3a7bb1842ae7819032` / `key-5e3bc0c05b44b39ef4a56dbe0fe30211` compile → replay witnesses, UK catalog gate, full schedule compiler (1,463 passed), replay-adjudications shard (403 passed), serial full UK shard (5,525 passed, 16 skipped), source-first `ukpga/2020/17` bench (722 ops, 2,718 effect rows, 3,055 lowering observations, 3,254 adjudications, 98.4% replay EID, no text-match-missing rows for the two effects; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `443ce2109`. The separate `uk_empty_schedule_shape_gap` appropriate-place table residual remains a source-shape frontier. |
| UK-TOT-075 | medium | closed | evidence / replay target diagnostics | The direct `_target_resolution_address_for_node` diagnostic helper walked supplement roots with `root_selector=None` and therefore rendered a selected schedule as a rootless body address when a legacy caller omitted the optional selector. The typed walk now carries the selected forest root (`supplements`) as evidence while preserving explicit caller roots; no replay target or mutation authority is inferred from the display fallback. | Closed by the direct legacy-call witness (13 address-metadata tests), rooted replay/write-receipt/root-scope regressions (34 passed), the post-commit full UK shard (5,535 passed, 16 skipped, 4 expected xpasses), the post-master source-first canary (`723` ops, `2,718` effect rows, zero blocking lowering/authority rejections, effect-accounting PASS, guard-liveness PASS), targeted Ruff/Ty, and commit `68d07dbff`. |
| UK-TOT-076 | high | closed | legal-state → evidence / mutation boundary | Exact schedule targets resolved beneath transparent `schedule/part` wrappers were still reported as per-op boundary escapes because the UK physical-path allowance recognized only body `part` wrappers. The existing named physical-target rule now admits the rooted `schedule/part` prefix for replace and insert/recovery writes after exact target resolution; unlabeled `p1group` and other facet carriers remain on their dedicated conservative lanes. | Closed by rooted schedule replace/insert production witnesses, the existing unlabeled-schedule-wrapper negative contract, focused physical-boundary/replay/receipt set (429 passed), full UK shard (5,537 passed, 16 skipped, 4 expected xpasses), source-first canary (`723` ops, 2,718 effect rows, 143 boundary observations vs 327 before, replay-bug adjudications 376 vs 560; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `b260d10f1`. |
| UK-TOT-077 | high | closed | legal-state → evidence / mutation boundary | A typed table-entry row INSERT copy-on-writes its containing physical table below transparent body wrappers, but the boundary lane previously carried only the logical section/subsection target. The replay helper now captures the exact indexed table path before the CoW write and declares the existing `uk_effect_table_entry_row_insert` recovery allowance only after the write lands; an absent path earns no allowance. Target resolution and selector ownership remain unchanged. | Closed by the production wrapped table-row replay witness (exact two-row result and no boundary finding), focused physical-boundary/replay/receipt set (430 passed), full UK shard (5,538 passed, 16 skipped, 4 expected xpasses), targeted Ruff/Ty, and commit `4aab56638`. |
| UK-TOT-078 | high | closed | legal-state → evidence / mutation boundary | Explicit heading facets can resolve to a logical section while the enacted heading text is owned by a transparent body `part`/`p1group` carrier or a rooted schedule `part` wrapper. The generic target declaration therefore skipped heading facets; after a successful text write, the replay helper now declares the exact indexed physical carrier path only for the source-owned body-part and schedule-part shapes, using the existing named physical-target rule. Other heading carriers remain conservative and visible. | Closed by body and rooted-schedule heading-facet production witnesses (exact carrier paths and no boundary finding), focused physical-boundary/replay/receipt set (432 passed), full UK shard (5,540 passed, 16 skipped, 4 expected xpasses), source-first canary (`723` ops, `2,718` effect rows, 131 boundary observations, 364 replay-bug adjudications, 98.4% score; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `bec70f13d`. |
| UK-TOT-079 | high | closed | legal-state → evidence / mutation boundary | Schedule-root child INSERTs copy-on-write their exact schedule parent, while the enacted label may be `SCHEDULE 10` and the typed target carries `10`. The insert-boundary helper now admits this lane only when the selected parent is a single physical schedule node and the existing root-scoped kind/label matcher proves the target's schedule segment; other schedule wrappers and mismatches remain conservative. | Closed by the direct schedule-root insert production witness (payload lands under `SCHEDULE 1` with no boundary finding), focused physical-boundary/replay/receipt set (433 passed), full UK shard (5,541 passed, 16 skipped, 4 expected xpasses), source-first canary (`723` ops, `2,718` effect rows, 98 boundary observations, 331 replay-bug adjudications, 98.4% score; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `c85c211f2`. |
| UK-TOT-080 | high | closed | legal-state → evidence / mutation boundary | Schedule-root heading facets target a logical `schedule:1/heading` while the enacted heading text is stored on the exact schedule node. The heading carrier lane now admits this shape only when the physical path is a single schedule node and the existing kind/label matcher proves the target schedule; nested schedule wrappers remain on their dedicated conservative lanes. | Closed by the schedule-root heading-facet production witness (heading text lands on `SCHEDULE 1` with no boundary finding), focused physical-boundary/replay/receipt set (434 passed), full UK shard (5,542 passed, 16 skipped, 4 expected xpasses), source-first canary (`723` ops, `2,718` effect rows, 96 boundary observations, 329 replay-bug adjudications, 98.4% score; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `4196913f0`. |
| UK-TOT-081 | high | closed | legal-state → evidence / mutation boundary | Source-named schedule paragraphs can be stored below one direct unlabeled `p1group` wrapper. The typed target resolver already selects the exact paragraph/descendant; the boundary lane now admits only that wrapper-stripped path prefix for ordinary target writes and insert parents, while nested/ambiguous wrappers remain conservative. | Closed by direct schedule/p1group text-target and insert-parent production witnesses, the existing ambiguous-wrapper negative, focused replay/action set (1,898 passed), full UK shard (5,615 passed, 3 skipped, 4 expected xpasses), source-first canary (`722` ops, `2,718` effect rows, 84 boundary observations, 317 replay-bug adjudications, 98.4% score; effect-accounting and guard-liveness PASS), targeted Ruff/Ty, and commit `73ce696e6`. The stricter source-closure gate remains correctly blocked for this archive row by its stale stored oracle hash (`oracle_source_hash_mismatch`). |
| UK-TOT-082 | high | closed | legal-state → evidence / mutation boundary | Source-named schedule paragraphs can also sit below a transparent `schedule → part →` anonymous `p1group`; CoW storage then reports the enacted `part` node rather than the logical paragraph or its immediate carrier. A typed `uk_schedule_part_p1group_wrapper_path_matches_target` proof now admits only the exact wrapper-stripped target/anchor shape and declares the rooted schedule/part storage parent for target writes and insert parents. Other schedule wrappers, labels, roots, and mismatched suffixes remain conservative. | Closed by production-path repeal and anchored-paragraph-insert witnesses plus wrong-wrapper/suffix negatives, focused replay/action set (1,901 passed), full UK shard (5,618 passed, 3 skipped, 4 expected xpasses), and the single-statute source-first `ukpga/2020/17` canary (`722` ops, `2,718` effect rows, 48 boundary observations, 281 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS). Targeted Ruff/Ty pass; committed as `b77e799fc`. |

| UK-TOT-083 | high | closed | legal-state → evidence / mutation boundary | Body provisions can be stored below `part/chapter/(crossheading)/p1group/section` carriers, with two distinct CoW owners: an anonymous nested `pgroup` belongs to the selected section, while the no-`pgroup` shape reports the transparent chapter. The typed physical-path proofs strip only the witnessed wrappers, require the exact source target or insert-parent suffix, and reject named roots/wrappers and nested `pgroup` paths; the executor declares the corresponding section or part/chapter prefix under the existing physical-target recovery rule. | Closed by body `pgroup` and no-`pgroup` chapter repeal/anchored-insert production witnesses plus helper-shape negatives, `tests/test_uk_replay_adjudications.py` (414 passed), full UK shard (5,624 passed, 3 skipped, 4 expected xpasses), and source-first `ukpga/2020/17` canary (722 ops, 2,718 effect rows, 31 boundary observations, 264 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS). Targeted Ruff/Ty pass; affected CI reaches global Ty but reports only 24 pre-existing optional PIL/pypdfium2 import diagnostics outside the changed modules/tests. Committed as `3d32e08f0`. |

| UK-TOT-084 | high | closed | legal-state → evidence / mutation boundary | Some schedule heading facets are owned by an anonymous `schedule → part → p1group` whose sole structural child is the source-named paragraph; CoW therefore reports the enclosing `part`, not the p1group carrier. A typed heading-carrier proof now admits only the rooted schedule/part/p1group shape after the resolver has proved the unique paragraph/heading relation, and declares the exact schedule/part storage parent. Named wrappers, wrong roots, and non-heading targets remain conservative. | Closed by the production-shaped Schedule 6 heading rewrite and helper negatives, focused physical-boundary set (16 passed), full UK shard (5,626 passed, 3 skipped, 4 expected xpasses), and source-first `ukpga/2020/17` canary (722 ops, 2,718 effect rows, 27 boundary observations, 260 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS). Targeted Ruff/Ty pass; committed as `5e8a531d1`. |
| UK-TOT-085 | high | closed | legal-state → evidence / mutation boundary | Source-carried structured-tail substitutions and empty-descendant text recoveries can target a missing schedule child while the enacted paragraph is stored below one transparent `schedule → part` wrapper. The typed recovery resolver already selects the exact parent; the new path proof admits only `schedule/part/<logical-parent>` in the supplements root and declares that physical storage parent for both CoW child insertion and parent-text replacement. Wrong parent labels, non-Part wrappers, and other roots remain conservative. | Closed by synthetic production-path replacement and empty-descendant text witnesses plus helper negatives, the real Sentencing Act 2020 Schedule 20 structured-tail replay witness, focused physical-boundary set (18 passed), targeted Ruff/Ty, and source-first `ukpga/2020/17` canaries: 27→19 boundary observations and 260→252 replay-bug adjudications at unchanged 98.4% replay, with effect-accounting and guard-liveness PASS. Committed as `2b723c69b`. |
| UK-TOT-086 | high | closed | legal-state → evidence / mutation boundary | Enacted schedules may render a direct root as `SCHEDULE 26` while lowered targets carry `schedule:26`; direct paragraph/subparagraph/item insert parents and renumber targets therefore differ only by presentation labels. The typed path proof normalizes the selected schedule-path labels with `_clean_num`, requires the supplements root and exact suffix, and never searches or widens descendants. Insert-parent bindings cover direct child writes; target-side bindings are limited to the renumber lane so existing repeal receipt/adjudication cardinality remains unchanged. | Closed by the synthetic direct-child insert and helper shape negatives, the corrected schedule-list repeal regression, full UK shard (5,631 passed, 3 skipped, 4 expected xpasses), source-first `ukpga/2020/17` canary (11 boundary observations, 244 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS), and targeted Ruff/Ty. Committed as `01b4d6113`. |

| UK-TOT-087 | high | closed | legal-state → evidence / mutation boundary | Body subsection-heading facets can be carried by an anonymous `pgroup` below `part/chapter/(crossheading)/p1group/section`; the heading resolver selects that exact carrier, while copy-on-write reports the enclosing section. The typed `uk_body_pgroup_heading_path_matches_target` proof admits only the body wrapper shape and matching selected section label, retains the full carrier path as evidence, and declares the section storage parent. Named carriers, wrong roots/labels, and unrelated shapes remain conservative. | Closed by the production-shaped subsection-heading replay witness and helper negatives, focused physical-boundary set (21 passed), full UK shard (5,633 passed, 3 skipped, 4 expected xpasses), and source-first `ukpga/2020/17` canary (10 boundary observations, 243 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS). Targeted Ruff/Ty pass; committed as `0745b8e56`. |
| UK-TOT-088 | high | closed | legal-state → evidence / mutation boundary | Schedule partition carriers can own logical paragraph headings and implicit first-subparagraph parent text while copy-on-write reports different physical owners: a `schedule/[part|crossheading]` heading carrier belongs to the selected schedule, while a `schedule/[part|crossheading]/paragraph` parent-text recovery belongs to the exact paragraph. Typed shape proofs admit only the already-selected supplements-root path, normalize schedule/paragraph labels, retain the physical path, and declare the proven storage prefix; they never search or widen a sibling. Explicit body/supplement roots are regression-tested with duplicate EIDs. | Closed by the production-shaped schedule-partition heading and implicit-parent recovery witnesses, helper negatives, duplicate-root replay regression, focused physical-boundary/root-scope set (27 passed), full UK shard (5,637 passed, 3 skipped, 4 expected xpasses), and source-first `ukpga/2020/17` canary (8 boundary observations, 241 replay-bug adjudications, 98.4% replay; effect-accounting and guard-liveness PASS). Targeted Ruff/Ty pass; committed as `670e704e1`. |

| UK-TOT-089 | high | closed | legal-state → evidence / mutation boundary | Source-carried structured-tail substitutions can also materialize a missing body child below the enacted `part/chapter/p1group/section/subsection` carrier. The typed resolver already selects the exact subsection parent, but copy-on-write reports the transparent `part/chapter` prefix. The new body-specific path proof admits only an anonymous `p1group`, an exact section/subsection suffix, and the body root; it declares only that proven part/chapter prefix and records the full physical path. Named carriers, wrong labels, nested `pgroup` shapes, and other roots remain conservative. | Synthetic production and helper-negative witnesses pass (31 tests in the focused physical-boundary module); the source-first `ukpga/2020/17` canary remains 98.4% replay with 722 operations, 2,718 effect rows, and 701 typed physical bindings, with one known body-wrapper boundary residual; effect-accounting and guard-liveness pass. The focused strict-fold/materialization-probe set passes (15), replay/adjudication/schedule/write-receipt coverage passes (1,897), and the conflict-free merged `master` snapshot recorded in the session handoff passes the full UK shard (5,646 passed, 3 skipped, 21 deselected, 4 xpassed), Ruff, and full `ty` with PDF extras. A cohesive body commit and two-parent merge object are prepared against the frozen integration tip; the hashes are recorded in the session handoff. The FI multiplicity integration witness passes (1 passed). Updating the worktree branch ref remains blocked by the recovered read-only Git administrative mount. |

| UK-TOT-090 | high | closed | legal-state → evidence / mutation boundary | Several anonymous body `pgroup` carriers can share one selected section. A typed subsection INSERT resolves the exact carrier by its existing anchor, but identity-pruned copy-on-write can report only the transparent `part/chapter` owner when those sibling carriers collide. The new `uk_body_chapter_p1group_pgroup_path_matches_target` proof admits only the already-selected body path and exact target suffix; a second typed check proves the selected parent is an actual child of the selected section and requires more than one anonymous pgroup before widening the declared boundary to `part/chapter`. A unique pgroup retains the section boundary; named carriers, wrong roots/labels, and unselected siblings remain conservative, with the full physical path retained as evidence. | Closed by the production-shaped duplicate-carrier INSERT witness and helper negatives, the focused physical/replay/materialization/schedule/write-receipt set (1,937 passed), the complete 210-file UK shard (258.2s, pass), and the source-first `ukpga/2020/17` canary (722 ops, 2,718 effect rows, 701 typed physical bindings, zero per-op mutation-boundary residuals, unchanged 98.4% replay). Effect-accounting, guard-liveness, targeted Ruff, and targeted Ty pass. The typed placement-lineage observations remain intentionally visible. A temporary cohesive commit and merge object are recorded in the session handoff; the recovered Git administrative mount still prevents updating the branch ref. |
| UK-TOT-091 | high | closed | legal-state → evidence / timeline projection | Sequential physical snapshots emitted by one UK source effect were being projected as competing permanent versions, while repeated labelled descendants carried by transparent payload wrappers could collapse into one unqualified timeline key. Projection now composes only exact same-effect snapshot fragments behind a typed `UKTimelineSnapshotComposition` observation, and core timeline traversal/parent seeding assigns sparse ordinals to every flattened duplicate (including nested duplicate parent/child families). The source operation stream and replay authority are unchanged; the remaining same-effective cross-source overlap stays a blocking invariant finding. | Closed by the synthetic same-effect composition/negative witnesses, nested duplicate ordinal timeline tests, 334 core timeline/selection regressions plus 26 physical/probe tests, the complete UK shard (5,578 passed, 16 skipped, 4 expected xpasses), and the source-first `ukpga/2020/17` canary (721 projected snapshots, one composition observation, one cross-source overlap, 255 total typed violations with the newly visible IR-without-timeline rows preserved). Targeted Ruff/Ty and FI dossier/materialization tests pass; cohesive source/test commit object `a167b1e6c` is recorded in the handoff while the Git admin mount remains read-only. |
| UK-TOT-092 | high | closed | legal-state → evidence / timeline projection | UK copy-on-write parent snapshots can be broader than a source INSERT/REPLACE leaf. Timeline projection now admits one parent snapshot only with a unique source payload leaf and a unique replay-owned matching leaf (stable `eId` or structural IR equality), retaining the physical leaf target and emitting `uk_replay_timeline_parent_snapshot_leaf_bound`; wrapper roots and ambiguous/missing witnesses remain unresolved. The invariant collector also carries the supplements forest root, consumes top-level schedules before walking children through anonymous carriers, and preserves the typed `22`/`SCHEDULE 22` legacy label alias without crossing distinct roots. | Closed by the production probe/physical-binding witnesses, rooted-schedule transparent-carrier regression, focused projection/root/timeline set (35 passed), and source-first `ukpga/2020/17` canary (720 projected snapshots, one same-effect composition, zero overlapping-permanent findings, 195 typed residual rows retained). Targeted Ruff/Ty and `git diff --check` pass; the cohesive checkpoint object is recorded in the session handoff while the Git admin mount remains read-only. |
| UK-TOT-093 | high | closed | legal-state → evidence / timeline projection | Source-facing numeric schedule labels can differ from replay-owned enacted `SCHEDULE N` labels even when the selected supplements root and leaf are exact. Timeline projection now admits only this typed top-level schedule-root presentation alias, emits `uk_replay_timeline_schedule_root_label_alias`, and leaves different schedules, non-schedule labels, and other roots unresolved. Replay state and target lookup are unchanged. | Closed by exact-leaf positive and different-schedule negative production-lane witnesses, the probe observation/guard-liveness test, source-shape catalog registration, focused UK projection tests, the source-first canary, and targeted Ruff/Ty/diff checks. |
| UK-TOT-094 | high | closed | source → legal-state / schedule-list entry replacement | The affecting source for `uksi/2013/602` explicitly says `for the entry that begins “Police area” substitute— …`, but the typed schedule-list replacement selector did not own that grammar form and left the operation as `uk_effect_overlap_substitution_unlowered`. A narrow quoted `entry that begins` production now records its source-anchor form and reuses the existing unique direct-entry replacement lane; an ambiguous prefix remains a blocking replay finding. | Closed by the synthetic compile/observation witness, ambiguous-prefix negative, archive-backed `ukpga/1978/30` effect `key-cc1865c36ce8243de301c79a33418976` compile → replay witness, `tests/test_uk_schedule_compile.py` (1,470 passed), UK effect/miss/source-adjudication set (644 passed, 3 skipped), targeted Ruff/Ty, and checkpoint v295. |
| UK-TOT-095 | high | closed | source → legal-state / schedule-list entry nested target resolution | Enacted UK schedules commonly store definition entries below transparent `crossheading`/`p1group`/`pblock` wrappers, while source effects address the schedule list by an entry phrase. Replay previously searched only direct schedule children (and one legacy direct `p1group` shape), so unique source-owned anchors such as `Secretary of State`, `Local land charges register`, and `Person` were blocked even though their physical parent was present. A bounded nested-carrier resolver now traverses only the typed transparent-wrapper family, carries the nearest crossheading as evidence for a qualified source anchor, mutates the matched physical parent by copy-on-write, and rejects ambiguous or cross-wrapper replacement spans. Repeal/replace rows use the same physical-parent carrier; no broad descendant search or oracle fallback is introduced. | Closed by synthetic nested insert/repeal/replace positives, ambiguous nested-anchor negative, heading-qualified selector positive and ordinary-anchor negative, archive-backed `ukpga/1978/30` effect `key-7bb1ab797efc4c472ebf7489e0abf5d7` compile → replay witness, full schedule compiler (1,507 passed), UK source-adjudication ownership suite (366 passed), targeted Ruff/Ty, and the source-first real replay witness (`ops=112`, nested anchors resolved=3). Flat definition-list payloads and absent/ambiguous anchors remain explicit blocking residuals. |
| UK-TOT-096 | medium | closed | evidence → manual frontier / source-action classification | The typed source-action recognizer correctly rejected contextual action words without a complete amendment production, but the manual-frontier classifier fell through to `uk_manual_frontier_unclassified`. A precedence-safe classifier branch now names those rows as the existing parser/extraction candidate family only after more specific source/pathology families have had priority; no candidate becomes replay authority. | Closed by the synthetic unresolved-source-action classifier/negative controls, the full UK source-adjudication suite (367 passed), frontier/effect-tooling suite (285 passed), targeted Ruff/Ty, and the source-first `ukpga/1978/30` witness: four `uk_manual_frontier_unclassified` rows became four named parser candidates, while the four appropriate-place rows and all five blocking lowering families remained separately classified/conserved. |

| UK-TOT-097 | high | closed | evidence / adjudication finding identity | Shared adjudication projection used only `op_id` as the finding suffix, so one operation emitting multiple semantically distinct recovery observations collided and crashed the production UK report. Finding identity now combines the stable operation subject with a deterministic digest of kind/message/source/phase/enforcement/detail; byte-identical duplicate records still collide and fail loudly rather than being ordinalized or dropped. | Closed by same-operation distinct/duplicate synthetic witnesses, the full UK replay-adjudication suite (421 passed), targeted Ruff/Ty, and source-first `ukpga/2020/17` production replay: 722 operations, 814 adjudications, report emitted successfully with 812 accepted-non-executable frontier rows and no finding-id crash. |
| UK-TOT-098 | high | closed | source → legal-state / named definition-list insertion | A complete UK production formula of the form “at the appropriate place in Schedule 1 (list of definitions) insert— …” was previously left as an unresolved source-action residual, and the enacted schedule stored its definition entries below a `Definitions` crossheading rather than as direct schedule children. The bounded source recognizer now admits only the complete insertion production; the definition parser owns the quoted term/body; the grafter emits a typed `Definition` list marker while preserving split continuation children; replay requires exactly one marked descendant and proves the local alphabetical boundary before copy-on-write insertion. No raw-text fallback, broad descendant search, oracle alignment, or manual claim is used. | Closed by synthetic positive/negative source-action and definition-parser witnesses, the archive-backed `ukpga/2002/8` effect `key-eefc71bf3a67fb0fed23972b1fd6b1f4` against enacted `ukpga/1978/30`, full `tests/test_uk_schedule_compile.py` (1,508 passed), source-action/definition/grafter/replay focused suites (61 passed), and source-first production replay: 113 operations (112 before), 94 adjudications, compile blocking residuals 17→16, unresolved source-action residuals 5→4, and the named insertion resolved without preimage drift. Three other appropriate-place rows remain conserved manual/source-insufficient frontiers. |
| UK-TOT-099 | high | closed | source → legal-state / carried definition action | Two real UK effects carried only a definition-entry payload in `BlockAmendment`; their empty effect types therefore fell through as unsupported actions even though the nearest source parent supplied a complete `insert at the appropriate place` or `for the definition … there shall be substituted` formula. The source-action waist now proves that narrowly definition-scoped parent witness, and the lowering waist emits a rooted typed definition-entry text patch before the broad schedule-payload gate. The bounded term parser prevents malformed quotes from consuming the replacement or a sibling clause; independent semicolon-separated definition rows remain blocking, while true quoted aliases remain one entry. | Closed by production-path compiler tests for parent-supplied insert and bounded substitution inference, multi-entry sibling negative, alias positive, and the source-action catalog gate; full `tests/test_uk_schedule_compile.py` (1,508 passed), source-action module (11 passed), focused definition/appropriate-place set (26 passed), targeted Ruff/Ty; archive-backed `ukpga/1978/30` source-first compile now emits rooted `TEXT_APPROPRIATE_DEFINITION_ENTRY_Police Service of Northern Ireland` and `TEXT_DEFINITION_ENTRY_Registered in relation to nurses, midwives and health visitors` operations for effect ids `key-28b3bd6235e6d7f38f718fbb837bce81` and `key-241796a3657c3e0cff9d674a0a38fa66`, with only non-blocking source/extent observations. Committed as `c90c3659d`. |

## 7. Completed cohesive checkpoints

| Commit | Closure | Evidence |
|---|---|---|
| `b218405a9` | Namespaced the ordered-list metadata result field so a bare semantic `status` does not cross the UK table replay helper boundary. | Targeted ruff/ty and 102 module-role, shard, naming, and UK rule-catalog ratchets passed. |
| `06c59be89` | Rejects malformed primary replay target carriers before alias canonicalization, overlap hashing, selector parsing, target lookup, or direct execution; rejection is conserved and strict-blocking. | 11 focused production/direct-path tests; 389 replay-adjudication tests; 1,425 schedule-compile tests; 51 replay seam/recursive/state/action tests; targeted ruff/ty; 102 whole-graph ratchets. |
| `d13781fd6` | Threads full `IRStatute` through the UK apply seam; derives landed truth from the rooted diff; restores exact no-op identity and side-channel conservation; emits rooted receipts/events; validates explicit roots and paired recovery allowances; registers new UK recovery observations. | Focused seam/receipt set: 32 passed; recovery/physical-boundary set: 41 passed; core apply-boundary set: 61 passed; UK adjudications: 391 passed; rooted migration/proof/source-adjudication regressions: 388 passed; targeted ruff and ty: clean. |
| `c84882c22` | Closes the selected-column table source-lane seam for current UK `InlineAmendment` payloads without widening target scope; records the payload-shape rule in the UK spec catalog and repins real-archive test claims only in the test lane so production hash validation remains strict. | Historical-table claim/replay module: 40 passed; UK replay/adjudication/source-adjudication shard: 809 passed; selected static rule-catalog checks: 2 passed; targeted ruff and ty: clean. |
| `58999d319` | Withholds source-owned structural repeals of schedule-root targets when an explicit savings schedule qualifies the effect; preserves body-level source-owned admissions and emits the existing strict-block/quirks-skip savings receipt with the typed admission reason. | `test_uk_misses_ukpga_1968_67_savings_qualified_schedules_preserved` and `tests/test_uk_savings_repeal_lowering.py`: 7 passed; focused UK savings/replay/adjudication set: 825 passed; targeted ruff and ty: clean. |
| `28cc806cb` | Requires all production manual-claim promotion lanes to bind an exact effect row before indexing a claim; missing effect ids remain visible as `uk_manual_claim_bound_effect_missing_rejected` residuals. | Authored claim/residual tests: 4 passed; claim/catalog set: 155 passed; full UK shard: 5411 passed, 14 skipped; targeted ruff and ty: clean. |
| `ef4b952e2` | Certifies archive-backed effect-feed generations before parsing and withholds incomplete, ambiguous, or uncertified page sets as blocking source-pathology residuals. | Archive-generation production tests: 9 passed; real missing-page witnesses for `ukpga/1961/33` and `asp/2010/3`; archive-wide certificate audit: 14,435 complete, 19 incomplete, 26 ambiguous/duplicate histories; targeted ruff and ty: clean. |
| `53e073461` | Adjudicates duplicate EffectId identities before lowering: identical rows dedup with a receipt, conflicting variants are withheld, and unrelated rows remain usable. | Duplicate-effect and schedule suite: 413 passed; real `asp/2002/13` production witness; archive census: 1,616 dedup groups and 579 conflict groups across 44 statutes; targeted ruff and ty: clean. |
| `f06b394ce` | Promotes three emitted UK replay rule ids to module-level constants so the spec-ledger discovery gate cannot mistake live findings for dead catalog entries. | UK catalog gate: 5 passed; focused replay/source-adjudication rules: 17 passed; targeted ruff and ty: clean. |
| `9b4c26577` | Restricts letter-suffix REPLACE→INSERT promotion to an explicit, target-consistent `after … insert` source witness; preserves literal `For … substitute—` action families. | `tests/test_uk_schedule_compile.py` (1,435 passed) plus action-family/lowering regressions (1,508 combined passed); targeted ruff and ty: clean. |
| `bb6177f4b` | Classifies a cached effect-feed set with successful and defective pages as `feed_partial`, preserving all coverage defects in typed reasons instead of reporting a false-green non-empty feed. | Acquisition frontier tests: 25 passed; effects/acquisition integration tests: 88 passed; archive census: 0 mixed page sets in the current cache; targeted ruff and ty: clean. |
| `87793d5af` | Replaces raw missing-action substring inference with one bounded typed UK source-action recognizer; contextual/negated/range mentions are blocking residuals, while explicit amendment formulas, scoped repeal tables, and compound lettered text patches retain source-owned lowering. | Source-action/catalog/schedule gate: 1,447 passed; full UK shard: 5,422 passed, 14 skipped, with the two known `ukpga/1961/33` page-33 feed-generation miss tests failing against the earlier certificate frontier; targeted ruff and ty: clean. |
| `5bd724767` | Preserves explicit UK address roots through canonicalization so inconsistent or unknown compartments reach the typed replay root firewall rather than being silently path-rerouted. | `tests/test_uk_write_receipts.py`: 14 passed; explicit body/schedule mismatch is unchanged and adjudicated; targeted ruff and ty: clean. |
| `1cb667bac` | Preserves compartment roots and duplicate-label ordinal witnesses through UK heading-facet, carried-child, and numbered schedule-entry target refinements; a leaf-kind-changing payload selector keeps only valid ancestor ordinals. | Heading-facet/root and direct ordinal witnesses, source-carried child-text and schedule-entry regressions: 35 focused tests; targeted ruff and ty: clean. |
| `0f6e540a2` | Stamps rootless schedule targets into typed supplements-root operations before UK replay and preserves the root through recovery details, receipts, and mutation events. | Rooted rootless-schedule production replay plus replay-adjudication/apply/write-receipt suites: 401 passed; targeted ruff and ty: clean. |
| `3861cbc5d` | Binds UK recovery allowances to the operation's target compartment in addition to the registered rule catalog; wrong-root declarations remain rejected and boundary-visible. | Apply-seam wrong-root guard-liveness plus replay/adjudication/write-receipt tests: 415 passed; targeted ruff and ty: clean. |
| `90e25beb1` | Preserves the supplements root and shifts duplicate-label ordinal coordinates when the non-addressable schedule-Part context is removed from a paragraph target. | Direct rooted/ordinal witness plus existing flat schedule-insert production cases: 3 passed; targeted ruff and ty. |
| `b5aeb37ef` | Preserves complete `LegalAddress` metadata across audited UK derived-target helpers: child and pseudo-parent refinements, table-marker parents, structural siblings, schedule-table sibling targets, and flat payload carriers. Prefix truncation drops only removed ordinal coordinates; extensions retain ancestor witnesses and roots. | New rooted/ordinal helper suite: 5 passed; schedule/table/definition production regressions: 11 passed; targeted ruff/ty and bytecode checks clean. Full secondary-carrier inventory remains an open follow-up under UK-TOT-019. |
| `22bdc2e80` | Routes all UK replay malformed-target and source-carried recovery lookups through a rooted, ordinal-aware prefix carrier; parent/host/wrapper/grandparent and synthesized child addresses no longer fall back to rootless reconstruction. | Rooted/ordinal helper suite: 6 passed; targeted replay/write-receipt recovery set: 81 passed; targeted ruff/ty clean. Remaining constructor inventory stays open under UK-TOT-020. |
| `6632d2db5` | Preserves address roots and ordinal witnesses through UK invariant-scope targets, replace/renumber recovery, source-text target rebound, insertion anchors, metadata destination correction, enacted schedule-row refinement, and whole-Act snapshot targets. | UK replay/adjudication/write-receipt shard: 405 passed; schedule/lowering regressions: 57 passed; targeted ruff/ty clean. Remaining constructor inventory stays open under UK-TOT-021. |
| `3fe5a903a` | Persists and restores UK lowered-witness `LegalAddress.root` and sparse `ordinals` in JSON sidecars, with strict typed-shape rejection for malformed present carriers and legacy omission compatibility. | Rooted/ordinal round-trip plus malformed-root/ordinal production witnesses; full UK replay/write-receipt shard: 406 passed; targeted ruff/ty clean. |
| `135f03cf8` | Roots UK physical leaf and top-level replay snapshot projections in the operation's compartment, stamping schedule-shaped legacy paths as supplements. | Production rooted snapshot witness plus replay/root/whole-act regression set: 17 passed; targeted ruff/ty clean. |
| `6b89ab860` | Preserves complete `LegalAddress` metadata through source-definition, substitution-anchor, mixed repeal-table, and fee-table target refinements; derived roots and surviving ordinal witnesses remain attached across prefix truncation and path extension. | Rooted/ordinal source/table witnesses; focused schedule/replay family: 606 passed; metadata/replay-receipt family: 450 passed; targeted ruff/ty and diff checks clean. Remaining secondary constructor inventory stays open under UK-TOT-024. |
| `c8ad44b8f` | Preserves roots and surviving ordinal witnesses through UK schedule-parent retargets, schedule-part payload normalization, table marker/row/cell parent reductions, mixed repeal-table splits, and source-carried structural sibling extensions. | Full schedule compiler: 1,436 passed; replay/adjudication/write-receipt shard: 407 passed; rooted/ordinal metadata suite: 10 passed; targeted ruff/ty and diff checks clean. Remaining secondary constructor inventory stays open under UK-TOT-025. |
| `8241e4fb3` | Roots UK recursive/source-parent recovery diagnostics and table ancestor candidates in the selected compartment, while nested-renumber child EID derivation retains destination ordinals. | Target-resolution subset: 270 passed; replay/adjudication/write-receipt shard: 407 passed; rooted/ordinal metadata suite: 12 passed; targeted ruff/ty and diff checks clean. Remaining secondary constructor inventory stays open under UK-TOT-026. |
| `dc3e84c1c` | Emits an explicit supplements-root target for validated appropriate-place table-row claims whose owned container is `schedule-*`; body-section claims and unvalidated/manual-frontier behavior remain unchanged. | Appropriate-place claim/realization and source-adjudication tests: 58 passed; targeted ruff/ty and diff checks clean. Authored claim-carrier inventory remains open under UK-TOT-027. |
| `0c816e5a2` | Roots explicit UK schedule Group-note residual targets in the supplements compartment without canonicalizing away their modeled `subparagraph` note carrier; the production `affected_provisions` parser path and child/multi-child guards remain conserved. | Full `tests/test_uk_schedule_compile.py`: 1,437 passed; direct Group-note production tests: 8 passed; targeted ruff/ty and diff checks clean. Secondary source-target carrier inventory remains open under UK-TOT-028 / UK-TOT-001. |
| `9c959043c` | Extends UK replay-preparation `point→item` alias normalization to the neutral `move_destination` address rider, preserving compartment roots and duplicate-label ordinals while leaving source producers unchanged. | Full `tests/test_uk_replay_adjudications.py`: 393 passed; targeted move-destination production test: 1 passed; targeted ruff/ty and diff checks clean. Secondary address-carrier inventory remains open under UK-TOT-029 / UK-TOT-001. |
| `f9d4e2007` | Makes UK replay target lookup honor rooted sparse ordinal coordinates: bypasses EID shortcuts for ordinal-bearing targets, selects duplicate schedule roots and sibling/recovery candidates by occurrence, and includes root/ordinals in the lookup cache key. | Production duplicate-body REPLACE and duplicate-schedule rooted/rootless lookup witnesses; full replay/adjudication shard: 395 passed; full schedule compiler: 1,437 passed; targeted ruff/ty and diff checks clean. The broader secondary address-carrier inventory remains open under UK-TOT-001. |
| `535f2f0d2` | Replaces UK conserved replay's duplicate-unsafe `op_id` landed-write budget with preparation input positions plus per-prepared-op seam outcomes, preserving the exact accepted/rejected leg and typed prepare witness. | Production same-id malformed-then-landed conservation witness; UK replay/adjudication/apply/receipt/guard set: 422 passed; full schedule compiler: 1,437 passed; targeted ruff/ty and diff checks clean. |
| `44c42b1e3` | Moves UK structured-tail parent trimming behind a validated source-owned typed witness (`trim_selector`, quoted anchor, and range mode); replay refuses raw `OperationSource`/extraction-text reach-back and malformed carriers stay blocking lowering residuals. | Source-shaped sidecar projection; typed `following` and `from … to the end` replay; raw-only no-trim negative; malformed-selector residual; UK replay/adjudication/source/write-receipt set: 788 passed; full schedule compiler: 1,437 passed; targeted ruff/ty and diff checks clean. Other replay recovery families remain under the §1.12 audit. |
| `ca6a98adb` | Rejects UK RENUMBER operations whose canonical source and destination addresses belong to different compartments before any special renumber shape can relabel the source; cross-compartment identity changes remain a future typed MOVE/migration lane. | Production cross-root relabel negative; catalogued source-shape residual and ownership checks; full replay shard: 398 passed; schedule compiler: 1,438 passed; write-receipt/apply/guard set: 26 passed; targeted ruff/ty and diff checks clean. |
| `b570e09b1` | Conserves the neutral UK `MOVE` action as a typed unsupported operation when no relocation/migration lowerer exists; no raw enum exception, silent drop, or state mutation remains. | Production unsupported-MOVE replay; full replay shard: 399 passed; schedule compiler: 1,438 passed; replay-conservation/guard/write-receipt set: 35 passed, one expected skip; targeted ruff/ty and diff checks clean. |
| `ae2d9e9fb` | Decodes rooted UK mutation-event evidence paths into compartment-aware migration addresses and includes the root in move-versus-renumber classification, without inventing missing ordinal metadata. | Synthetic rooted path and production body-RENUMBER migration witnesses; replay/migration/lineage set: 422 passed; schedule compiler: 1,438 passed; replay-conservation/write-receipt set: 34 passed, one expected skip; targeted ruff/ty and diff checks clean. |
| `f2addc0c0` | Carries the source operation's effective date through the typed UK `MutationEvent` projection and forwards it to `MigrationEvent.effective`, keeping lineage timing auditable without operation/raw-text reach-back. | Synthetic effective-date projection and production replay/wiring witnesses; replay/adjudication set: 427 passed; schedule compiler: 1,438 passed; replay-conservation/write-receipt set: 34 passed, one expected skip; targeted ruff/ty and diff checks clean. |
| `1e2e257bf` | Carries typed source/destination ordinal frames through UK `MutationEvent` projection so duplicate-labelled RENUMBER lineage addresses retain the selected occurrence instead of collapsing to a label-only path. | Production duplicate-section RENUMBER witness; replay/migration/lineage set: 428 passed; replay/adjudication/apply set: 409 passed; core mutation-event set: 24 passed; targeted ruff/ty and diff checks clean. |
| `8bf3b354b` | Keeps the two archive-backed `uk-misses` coverage assertions on the source-pathology frontier when the typed incomplete effect-feed generation residual is present; complete generations still exercise their replay-vs-oracle witnesses. | `tests/test_uk*.py`: 5,454 passed, 16 skipped, no failures; the generation-certificate missing-page witness remains asserted; targeted ruff/ty and diff checks clean. |
| `6c30b81c0` | Requires standalone UK `Pblock` cross-heading payloads to carry a source-named section/article anchor, with a typed root/placement/identity wrapper; multi-target payloads remain unresolved unless the first numbered child uniquely proves the anchor. | Body/schedule duplicate-label replay, combined-list and unmatched-witness regressions; heading-facet set: 19 passed; focused schedule heading/cross-heading set: 80 passed; full schedule compiler: 1,438 passed; targeted ruff/ty and diff checks clean. |
| `597d5fda5` | Guards the direct UK executor's whole-act repeal branch against an already-empty forest, so no-op identity and zero mutation-event/receipt side channels hold even without the higher apply seam. | Direct executor plus conserved whole-act/no-op and receipt tests: 21 passed; targeted ruff/ty and diff checks clean. |
| `7366eca63` | Reconciles every direct UK executor transition against the full-statute diff, retracting fresh equal-state identities and all per-op event/receipt/snapshot/recovery/index residue on empty diffs while preserving landed writes. | Direct no-op/root/receipt set: 38 passed; replay/migration/lineage set: 428 passed; targeted ruff/ty and diff checks clean. |
| `83c863710` | Projects direct UK executor mutation events through the same rooted statute-forest frame as seam-routed replay, using the typed rootless-schedule normalization before side-channel emission. | Direct rooted body/schedule witnesses; replay/adjudication/receipt/migration set: 449 passed; full schedule compiler: 1,438 passed; targeted ruff/ty and diff checks clean. |
| `f1e7aa704` | Preserves all typed UK fragment scope fields during deduplication, so semantically distinct rewrite candidates cannot be collapsed by their legacy selector serialization while exact duplicates remain coalesced. | Scope-preservation witness; parser/selector set: 356 passed; effect tooling: 264; replay/adjudication: 399; schedule compiler: 1,438; targeted ruff/ty and diff checks clean. |
| `f3a2c9e72` | Restricts definition-child omission suppression to overlapping source spans, conserving independently scoped same-label paragraph omissions through the typed fragment waist. | Scoped/independent omission production witness; parser/selector set: 357 passed; effect tooling/replay: 663; schedule compiler: 1,436 passed plus two known archive-only farchive schema failures; targeted ruff/ty clean. |
| `74223c20b` | Gives the reversed-order substitution fallback a stable, catalogued rule id so executable fragments retain a provenance witness without changing selector semantics. | Production `substitute "Alpha" for "Beta"` witness; parser/selector set: 358 passed; effect-tooling/replay: 663 passed; catalog/meta: 20 passed; targeted ruff/ty clean. |
| `2cc5300e9` | Gives the generic `is replaced with` substitution production a stable, catalogued rule id while preserving its selector and replacement semantics. | Production `Alpha`→`Beta` witness; parser/selector/catalog set: 363 passed; effect-tooling/replay: 663 passed; targeted ruff/ty clean. |
| `17604b0d0` | Removes the UK transition-graph adapter's guessed statute-id enactment date, emits typed residuals for unavailable enactment dates and undated operations, and keeps those operations conserved but out of date-specific materialization. | Transition-graph runner/catalog/tooling set: 9 passed; exporter/substrate integration batch: 166 passed, 1 skipped; full UK unit shard: 5,467 passed, 16 skipped; targeted ruff/ty clean. |
| `10b8e746b` | Captures the conserved UK fold's strict-dossier start index before per-op replay, so seam-drained mutation-boundary observations remain inside strict admission rather than being silently excluded by a late slice boundary. | `tests/test_uk_strict_fold_exit_gate.py`: 7 passed; targeted Ruff and Ty clean; production-path sibling-escape witness emits the boundary observation and strict dossier rejection. |
| `8f88a39c7` | Allocates the strict UK fold ledger before preparation and per-op replay when callers omit `adjudications_out`, so seam observations remain reachable by strict admission on the public-sink-free lane. | `tests/test_uk_strict_fold_exit_gate.py`: 8 passed; focused strict/mutation-boundary/target-physical/replay-adjudication set: 420 passed; targeted Ruff and Ty clean. |
| `a54193b6d` | Makes UK table-row INSERT receipts describe the physical table copy-on-write and names the source-owned row-insert recovery that explains the logical provision → table landing. | Production replay receipt plus independent observed-write audit regression; focused receipt/replay set: 418 passed; full UK shard: 5,470 passed, 16 skipped; targeted Ruff, Ty, and diff checks clean. |
| `d06fe34a6` | Reserves the synthetic whole-statute `forest` evidence label so an explicit compartment root cannot collide with the receipt/boundary forest subject. | The direct projection regression rejects the colliding explicit root; the follow-up guard-liveness test drives that rejection through `apply_op`; the capped seam/replay/receipt set passes 430 tests; changed core module Ty and Ruff are clean. The affected gate reaches Ruff, while its Ty stage remains blocked by the documented environment/pre-existing optional dependency and test typing diagnostics. |
| `98e161a19` | Drives the reserved forest-root guard through the landed `apply_op` full-statute path, so the projection failure cannot be certified only by a direct helper test. | The production guard-liveness regression and capped seam/replay/receipt set pass (430 tests); changed core module Ty and Ruff remain clean. |
| `46caceee0` | Keeps validated generic appropriate-place claims on the evidence/manual frontier until a typed UK local-list replay carrier exists; only the proven table-row claim shape emits an operation. | Production compile → replay guard-liveness witness, table-row positive control, claim/realization/replay-gate set (47 passed), catalog/meta ratchets (67 combined passed), targeted Ruff/Ty clean. |
| `50b47be9b` | Updates the manual-claim-store production regression to conserve a loaded, validated generic list/entry claim as evidence-only under the new carrier gate, rather than asserting a phantom replay insert. | Full `tests/test_uk_*.py`: 5,471 passed, 16 skipped; focused claim/store/replay-gate set: 79 passed; targeted Ruff/Ty clean. |
| `fcf86d7cc` | Bridges archive effect-feed acquisition residuals into the ordinary UK compile evidence sink when no dedicated parse-rejection sink is supplied; explicit parse sinks and two-argument loader adapters retain their prior behavior. | Incomplete-generation production-path witness plus 3 pipeline compatibility tests; full schedule compiler: 1,439 passed; evidence bundle: 18; effect tooling: 264; oracle/tooling: 94 passed, 2 skipped; miss/evidence: 29 passed, 3 skipped; targeted Ruff/Ty clean. |
| `2e6d29dab` | Normalizes source-owned direct prose entries in whole-schedule payloads from the parser's list-entry carrier to canonical unlabelled paragraphs, with no broad list-entry coercion. | Synthetic shape positive/negative tests; real `ukpga/2018/12` Schedule A1 compile → replay witness with zero `uk_replay_tree_invariant_violation`; schedule payload suite: 12 passed; schedule compiler: 1,439; replay adjudications: 399; full UK shard: 5,475 passed, 16 skipped; catalog, Ruff, and Ty clean. |
| `ac48d795f` | Keeps repeated non-candidate source-anchor bodies in the UK anchor deduplication set, avoiding repeated long-clause-haystack checks without changing the typed candidate set or replay authority. | Source-anchor and warm-replay-state regression set: 28 passed; targeted Ruff and Ty clean. |
| `09eb5b8f2` | Bounds UK suffix-EID index rekeying after a CoW ancestor chain to aliases derived from touched nodes, while retaining duplicate-EID ambiguity semantics and warm suffix lookups. | Warm suffix lookup regression plus schedule/replay adjudication set: 1,838 passed; full UK shard: 5,476 passed, 16 skipped; targeted Ruff and Ty clean. |
| `97cf09d97` | Preserves proposed-law branch target compartments and sparse duplicate-label ordinals through structured import and branch graph/impact projection; ordinal-aware identity tokens prevent duplicate targets from sharing one text-map key. | Rooted/ordinal import, malformed-carrier, and duplicate-target projection regressions; branch authority/projection/UK proposed-law set: 49 passed; targeted Ruff and Ty clean. |
| `137f3fbbd` | Preserves sparse duplicate-label ordinals in the shared effect-graph legal-address wire while retaining byte-compatible ordinary body/rootless projections. | Direct legal-address wire and public `effect_graph_wire` witnesses; core effect/compile suite: 102 passed; targeted Ruff/Ty clean. |
| `9ad692355` | Carries sparse duplicate-label ordinals into UK replay recursive/physical recovery adjudications when an explicit source target resolves below a transparent Part wrapper. | Production duplicate-section ordinal replay witness; replay-adjudication module: 400 passed; full UK shard: 5,482 passed, 16 skipped; targeted Ruff/Ty clean. |
| `945c41704` | Carries sparse duplicate-label ordinals through shared UK replay detail builders and source-backed recovery diagnostics, including malformed-target conservation. | Duplicate-section and duplicate-schedule production recovery witnesses; replay-adjudication module: 401 passed; full UK shard: 5,483 passed, 16 skipped; targeted Ruff/Ty clean. |
| `620808ef9` | Preserves typed duplicate-label ordinal selectors through the production UK replay seam and physical timeline snapshots: ordinal-bearing targets bypass EID first-match lookup, wrapped physical paths shift selectors into the canonical address frame, and top-level duplicate snapshots select the requested occurrence. | Wrapped and unwrapped duplicate-section production replay/snapshot witnesses; snapshot/replay-adjudication set: 410 passed; receipt/migration/timeline set: 69 passed; serial full UK shard: 5,485 passed, 16 skipped; targeted Ruff/Ty clean. |
| `76a2dc43a` | Preserves warm UK replay indexes across value-equal CoW rollback and path-walk removal, and avoids allocating full EID-index snapshots during bounded rekeys. | Warm-index rollback/removal witnesses plus replay/receipt/CoW set: 51 passed; replay-adjudication + schedule compiler: 1,838 passed, 2 skipped; targeted Ruff/Ty clean. |
| `f91e6bc4b` | Preserves rooted and sparse-ordinal identity for whole-Act fan-out snapshots and roots the supplement materialization overlay, so duplicate body/schedule occurrences survive replay → timelines → PIT. | Duplicate body/schedule whole-Act production witness plus 10 physical-snapshot tests; schedule-root/ordinal timeline subset: 5 passed; replay-adjudication + schedule compiler: 1,838 passed, 2 skipped; archive-backed full UK shard: 5,488 passed, 16 skipped; core apply-seam rooted-metric/boundary set: 23 passed; targeted Ruff/Ty clean. |

| `40bf48653` | Retains exact rooted and sparse-ordinal coordinates for whole-Act MutationEvent fan-out, fixing coarse forest-diff fallback that mislabeled schedule paths as body paths. | Duplicate body/schedule and nested duplicate event witnesses; mutation-event validation: 18 passed; physical snapshot set: 11 passed; replay/adjudication + schedule compiler: 1,840 passed; targeted Ruff/Ty clean. |

| `966ef0f31` | Keeps UK replay invariant-diagnostics EID fast paths inside the operation's typed forest root. A body node with the same EID/kind/label as a rooted schedule parent can no longer steal the schedule invariant scope; the typed path resolver remains the fallback. | Production duplicate-EID schedule REPLACE witness emits the schedule duplicate invariant, and a body top-scope insertion witness scans the body rather than a colliding supplement. Targeted invariant/replay gate: 11 passed before recovery merge; root-scope regression: 2 passed; targeted Ruff clean. |
| `7c7f8e799` | Scopes UK insertion-anchor EID recovery to the operation's typed body/supplements root; an out-of-root preceding/following anchor is ignored, recorded, and cannot reroute an explicit schedule insertion. | Production seam witness for a body-only anchor and supplements-root target; fixed anchor-root regression plus catalog/write-receipt/insertion gate. |
| `8fe129cfe` | Registers the insertion-anchor root-mismatch residual in UK source-adjudication ownership so the recorded finding remains classified rather than falling into an unknown bucket. | Source-adjudication ownership and anchor-root tests pass; the full archive gate is pending after this active-branch recovery merge. |
| `369c39d97` | Completes the recovered insertion-anchor root wave's runtime import closure for the canonical rooted target identity helper; no semantic fallback or raw display rendering is introduced. | Anchor-root production regression passes after the import fix; targeted Ruff clean. |
| `8268245dd` | Lowers the bounded UK cross-heading insert variants used by `ukpga/2020/17`: existing-heading text patches with an italic-heading context and new headings inserted before a named section with an explicit italic-heading or source-dash production. | Synthetic and four real source-row witnesses; heading-facet set: 20 passed; full UK shard: 5,493 passed, 16 skipped; source-first bench: 700 ops, 12 blocking lowering residuals with effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `4dd4db4ac` | Lowers the source-owned definition-child overlap form `omit paragraph (c) (and the “or” before it)` into two typed text patches: a preceding-child connector rewrite and the scoped child repeal. Replay validates the shared definition term/adjacency before mutating and records the recovery observation. | Compact parser/context and wrong-term negative witnesses; enacted `ukpga/2020/17` compile → replay witness; focused overlap set: 12 passed; full UK shard: 5,498 passed, 16 skipped; source-first bench: 702 ops, 11 blocking lowering residuals with effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `8dcaf2e48` | Lowers target-local mixed heading/body insertion forms without cross-heading hijacking: one typed insertion fragment drives the addressed body, and an explicit mixed section row gets a parent heading-facet patch with root/ordinal preservation. | Parser/catalog/schedule gates: 287 + 5 + 1,445 passed; full UK shard: 5,503 passed, 16 skipped; source-first bench: 706 ops, 8 blocking lowering residuals, 2,718 effect rows, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `2ee4e7394` | Binds UK schedule word omissions that call a lettered `item` a `paragraph` in the amendment prose, but only under an exact numbered-subparagraph parent and matching label; the final-occurrence text patch remains on the existing item target. | Synthetic alias and wrong-item negative, three real `ukpga/2020/17` compile→replay witnesses, schedule + real omission set: 1,448 passed; full UK shard: 5,505 passed, 16 skipped; source-first bench: 709 ops, 5 blocking lowering residuals, 2,718 effect rows, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |

| `a239250f6` | Narrows the UK savings-qualified repeal frontier to whole-schedule targets: explicitly named nested schedule paragraphs now admit only their typed leaf `REPEAL` operations, while whole-schedule saved rows remain withheld. | Synthetic nested/whole-schedule boundary witnesses; four archive-backed `ukpga/2020/17` nested omissions replayed; focused savings set: 29 passed, 3 skipped; full UK shard: 5,507 passed, 16 skipped; source-first bench: 718 ops, one blocking lowering row, 2,718 effect rows, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `558e446e5` | Closes two source-carrier replay gaps: schedule paragraph `following … substitute` rows lower to typed item replacements with parent-tail recovery, and direct table payloads no longer override an explicit `Table` target's typed carrier. | Synthetic positive/negative and archive-backed Schedule 20 plus Finance table witnesses; schedule compiler 1,454 passed; replay-adjudications 403 passed; UK catalog 9 passed; full UK shard 5,516 passed, 16 skipped; source-first bench 718 ops, 2,718 effect rows, 3,053 lowering observations with one existing appropriate-place blocker, 3,249 adjudications, 98.4% replay EID, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `027b2b88c` | Scopes a source-parent definition-child at-end insertion to the named definition term and explicit child label, replacing the ambiguous generic end-of-text selector with a typed definition-child selector and a section-level replay carrier. | Synthetic named-definition positive/unnamed-definition negative, archive-backed Sentencing Act 2026 `key-c63f65eb68978f42ae6c5918bf07dfce` compile → replay witness, focused catalog/replay set: 67 passed; full UK shard: 5,519 passed, 16 skipped; source-first `ukpga/2020/17` bench: 718 ops, 3,055 lowering observations, one existing appropriate-place table blocker, 3,251 adjudications, 98.4% replay EID, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `220980c91` | Honors schedule connector rows whose affected metadata names the inserted child: a typed `inserted_child` carrier derives the preceding anchor from the containing parent while retaining the named child payload target; ordinary parent rows remain explicitly `target_mode=parent`. | Synthetic inserted-child and ordinary-parent mode witnesses; archive-backed `ukpga/2020/17` `key-5ead9a32dee7089766be650c59edd7df` compile → replay; full schedule compiler: 1,459 passed; replay-adjudications: 403 passed; serial full UK shard: 5,521 passed, 16 skipped; source-first bench: 722 ops, 2,718 effect rows, 3,055 lowering observations, 3,256 adjudications, no schedule-carrier/ambiguous/not-found target rows, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `443ce2109` | Inherits the exact quoted anchor/replacement from the nearest `In each of the following provisions, after X insert Y` parent for target-only Schedule 22 child rows, while refusing an unrelated broader ancestor and retaining the source-parent witness. | Synthetic parent positive and nearest-instruction guard; archive-backed `ukpga/2020/17` `key-32268d60248dcf3a7bb1842ae7819032` and `key-5e3bc0c05b44b39ef4a56dbe0fe30211` compile → replay; full schedule compiler: 1,463 passed; replay-adjudications: 403 passed; serial full UK shard: 5,525 passed, 16 skipped; source-first bench: 722 ops, 2,718 effect rows, 3,055 lowering observations, 3,254 adjudications, 98.4% replay EID, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `9fd27a9a0` | Extends the owned appropriate-place table-row claim carrier to exact source-authored multi-row payloads, binds the persisted NI 2023 claim to its real effect/source extraction, attaches a typed lowered-operation witness for source-first authority, and downgrades only the consumed conservative lowering residual with a named reclassification. | Focused claim/archive/replay set: 100 passed; archive-backed production compile → authority → replay witness preserves both NI rows and lets the dependent Employment Rights row anchor; source-first canary: 723 ops, 2,718 effects, 3,055 lowering observations, zero blocking lowering/authority rejections, 98.4% commenced replay EID, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `68d07dbff` | Carries the selected UK forest root into direct target-resolution diagnostic walks when a legacy caller omits `root_selector`, preventing schedule evidence from rendering as a body address. | Direct address-metadata set: 13 passed; rooted replay/write-receipt/root-scope set: 34 passed; post-commit full UK shard: 5,535 passed, 16 skipped, 4 expected xpasses; post-master source-first canary: 723 ops, 2,718 effect rows, zero blocking lowering/authority rejections, effect-accounting PASS, guard-liveness PASS; targeted Ruff/Ty clean. |
| `b260d10f1` | Extends UK physical target-boundary accounting from body `part` wrappers to exact rooted `schedule/part` wrappers for replace and insert/recovery writes, while leaving unlabeled schedule `p1group` and other facet carriers conservative. | Rooted schedule replace/insert production witnesses plus the unlabeled-schedule negative contract; focused physical-boundary/replay/receipt set: 429 passed; full UK shard: 5,537 passed, 16 skipped, 4 expected xpasses; source-first `ukpga/2020/17` canary: 723 ops, 2,718 effect rows, 143 boundary observations (from 327), replay-bug adjudications 376 (from 560), effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `4aab56638` | Carries the typed table-entry row INSERT's exact physical table path into mutation-boundary evidence after the CoW write, using the registered row-insert rule and preserving conservative behavior when the path index cannot prove the table. | Wrapped body table-row production witness; focused physical-boundary/replay/receipt set: 430 passed; full UK shard: 5,538 passed, 16 skipped, 4 expected xpasses; targeted Ruff/Ty clean. |
| `bec70f13d` | Accounts explicit heading-facet text writes at their exact source-owned physical body `part`/`p1group` or rooted schedule `part` carrier, while leaving other heading wrappers conservative and suppressing the generic logical-node declaration for heading facets. | Body and rooted-schedule production witnesses; focused physical-boundary/replay/receipt set: 432 passed; full UK shard: 5,540 passed, 16 skipped, 4 expected xpasses; source-first canary: 723 ops, 2,718 effect rows, 131 boundary observations, 364 replay-bug adjudications, 98.4% score, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `c85c211f2` | Accounts a schedule-root child INSERT at its exact selected physical schedule parent when enacted and typed schedule labels differ only by the existing UK kind/label alias; no generic schedule wrapper or cross-root fallback is admitted. | Direct schedule-root production witness; focused physical-boundary/replay/receipt set: 433 passed; full UK shard: 5,541 passed, 16 skipped, 4 expected xpasses; source-first canary: 723 ops, 2,718 effect rows, 98 boundary observations, 331 replay-bug adjudications, 98.4% score, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `4196913f0` | Accounts an explicit schedule-root heading facet at its exact schedule carrier only after the existing root-scoped kind/label matcher proves the carrier; nested wrappers and mismatched roots remain conservative. | Direct schedule-root heading witness; focused physical-boundary/replay/receipt set: 434 passed; full UK shard: 5,542 passed, 16 skipped, 4 expected xpasses; source-first canary: 723 ops, 2,718 effect rows, 96 boundary observations, 329 replay-bug adjudications, 98.4% score, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `73ce696e6` | Binds ordinary schedule targets and insert parents beneath one direct unlabeled `p1group` only when the wrapper-stripped physical path is the exact typed target prefix; ambiguous and nested wrapper shapes remain unowned. | Direct text-target and insert-parent witnesses plus the existing ambiguous-wrapper negative; focused replay/action set: 1,898 passed; full UK shard: 5,615 passed, 3 skipped, 4 expected xpasses; source-first canary: 722 ops, 2,718 effect rows, 84 boundary observations, 317 replay-bug adjudications, 98.4% score, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |

| `3d32e08f0` | Binds body `part/chapter/(crossheading)/p1group/section` carriers to their proven CoW storage owner: the section for the anonymous nested `pgroup` shape and the part/chapter prefix when source-named descendants sit directly under the section. The helper rejects named/wrong-root/nested carrier shapes and never searches for a target. | Body repeal and anchored-insert production witnesses plus helper negatives; `tests/test_uk_replay_adjudications.py`: 414 passed; full UK shard: 5,624 passed, 3 skipped, 4 expected xpasses; source-first `ukpga/2020/17` canary: 722 ops, 2,718 effect rows, 31 boundary observations, 264 replay-bug adjudications, 98.4% replay, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |

| `5e8a531d1` | Binds heading facets carried by an anonymous `schedule/part/p1group` to the proven schedule/part CoW storage parent, while retaining the full physical carrier path as evidence. The typed proof requires a supplements-root schedule target with `FacetKind.HEADING`, rejects named p1groups/wrong roots/non-heading targets, and relies on prior unique-child resolution rather than searching. | Production-shaped Schedule 6 heading rewrite plus helper negatives; focused physical-boundary set: 16 passed; full UK shard: 5,626 passed, 3 skipped, 4 expected xpasses; source-first `ukpga/2020/17` canary: 722 ops, 2,718 effect rows, 27 boundary observations, 260 replay-bug adjudications, 98.4% replay, effect-accounting and guard-liveness PASS; targeted Ruff/Ty clean. |
| `a167b1e6c` | Composes exact same-effect UK physical snapshot fragments as one timeline projection and preserves flattened duplicate payload descendants with typed sparse ordinal coordinates, including nested duplicate parent/child families. | Source/test commit object: focused composition/ordinal and UK replay suites green; 334 timeline/selection regressions plus 26 physical/probe tests, full UK shard 5,578 passed, 16 skipped, 4 expected xpasses; source-first `ukpga/2020/17` canary: 721 projected snapshots, one typed composition observation, one remaining cross-source overlap, and 255 typed invariant rows with IR-without-timeline residuals conserved. Targeted Ruff/Ty and FI dossier/materialization tests pass. |
| `1f89dd3a8` | Assigns the new duplicate-payload ordinal regression to the shared core replay/timeline shard and narrows its test carriers so the affected gate reaches Ty without an unowned test. | Shard ownership now counts 24 core replay/timeline tests; the only remaining ownership failures are the repository's four pre-existing unassigned tests plus the empty `finland_replay_rules` pattern. Ruff and Ty pass. |
| `d7351cb36` | Narrows sparse ordinal allocation to flattened collisions that actually traverse an anonymous carrier, preserving the legacy unqualified duplicate-part residual for direct labelled siblings while retaining nested transparent-carrier identity. | Core replay/timeline shard: 272 passed, 2 warnings; full UK shard after refinement: 5,578 passed, 16 skipped, 4 expected xpasses; source-first canary remains 721 projected snapshots, one composition observation, and one cross-source overlap. |
| `pending-v267` | Composes one exact same-effective cross-source UK timeline succession when a later typed `TEXT_PATCH`/`REPLACE` selector is present in the immediately preceding replay-owned physical snapshot, with matching logical/physical target, source effective date, and increasing sequence. Full replacements, missing preimages, unresolved bindings, and unrelated roots remain visible. | Synthetic positive plus full-replacement and missing-preimage negatives: 27 focused tests; source-first `ukpga/2020/17` canary: 720 projected snapshots, one same-effect composition, the section 315(1A) cross-source overlap composed, zero overlapping-permanent findings, 254 typed invariant rows; targeted Ruff/Ty clean. |
| `e7494b961` | Composes one exact same-effective cross-source UK timeline succession when a later typed `TEXT_PATCH`/`REPLACE` selector is present in the immediately preceding replay-owned physical snapshot, with matching logical/physical target, source effective date, and increasing sequence; full replacements, missing preimages, unresolved bindings, and unrelated roots remain visible. | Synthetic positive plus full-replacement and missing-preimage negatives: 27 focused tests; source-first `ukpga/2020/17` canary: 720 projected snapshots, one same-effect composition, zero overlapping-permanent findings, 254 typed invariant rows; targeted Ruff/Ty and `git diff --check` clean. |
| `pending-v268` | Projects exact source leaves from broad UK parent snapshots and makes timeline-invariant presence checks forest-root aware for rooted schedules and transparent carriers; no replay operation or authority lane is widened. | Focused projection/root/timeline set: 35 passed; source-first canary: 720 projected snapshots, one same-effect composition, zero overlaps, 195 typed residual rows; targeted Ruff/Ty and diff checks pass. Temporary commit/tree and object archive are recorded in the 2026-08-10 handoff. |
| `v269-final` | Admits the exact supplements-root presentation alias from a source-facing numeric schedule label (for example `22`) to a replay-owned `SCHEDULE 22` snapshot when all non-root path components match; emits `uk_replay_timeline_schedule_root_label_alias` and leaves sibling schedules, other roots, and non-root mismatches unresolved. | Synthetic exact-leaf positive/different-schedule negative, production probe observation, source-shape catalog registration, targeted Ruff/Ty, complete 210-file UK shard, shared 24-file core replay/timeline shard, and source-first canary: 719 projected snapshots, 21 alias observations, 183 typed residuals, zero overlap findings. Final commit/tree/object archive are recorded in the session handoff. |
| `v270-final` | Preserves `INSERT` on the replay-owned top-level physical snapshot fallback. A new supplements/body root must enter `compile_timelines` as an insert; relabelling it as `REPLACE` made the exact landed `SCHEDULE A1`/`SCHEDULE 17A` roots look like missing replace targets. No target lookup or replay authority is widened. | Synthetic top-level schedule insert → timeline/PIT witness plus archive-backed `ukpga/2020/17` A1/17A rows; focused physical/timeline/root set passes; source-first canary: 719 projected snapshots, zero overlap findings, 181 typed residuals (`ir_without_timeline` 10; two Schedule 17A descendants remain explicitly ancestor-owned). Targeted Ruff/Ty pass. Broad UK reruns were killed by environment memory pressure before a shard result. Final temporary commit/tree and object archive are recorded in the session handoff. |
| `v271-final` | Aligns the existing ancestor-owned INSERT descendant witness with transparent-carrier traversal. An exact child below an anonymous `p1group`/`crossheading` remains evidence-owned by its inserted parent; duplicate carriers and stale structural content remain unresolved. No timeline row or replay authority is minted. | Synthetic transparent-carrier positive, duplicate-carrier negative, and stale-content negative production-path tests; source-first canary: 719 projected snapshots, zero overlap findings, 181 typed rows with six A1 descendants reclassified as `ancestor_owned_insert_descendant` and four `ir_without_timeline`; focused/core/Ruff/Ty/diff gates pass. Full UK shard not rerun after v270 environment terminations; prior v269 broad shard remains the last complete gate. Final temporary commit/tree/object archive are recorded in the session handoff. |
| `v272-final` | Preserves the prior `INSERT` action family when an exact same-effective cross-source text-patch composition collapses a replay-owned INSERT snapshot into a later REPLACE payload. The typed composition witness records the retained action and `uk_replay_timeline_cross_source_insert_action_family_preserved`; no source op or replay authority changes. | Synthetic composition asserts final payload/target/action/rule; archive-backed `ukpga/2020/17` Schedule 20 paragraph 1A receives its 2022-04-06 timeline row; source-first canary: 719 projected snapshots, one composition, zero overlap findings, 180 typed rows (`ir_without_timeline` 3). Focused physical/probe, Ruff/Ty/diff gates pass; v269 remains last complete broad UK shard. Final temporary commit/tree/object archive are recorded in the session handoff. |
| `v273-final` | Timeline compilation binds an explicit supplements-root schedule target to one unique legacy rootless enacted supplement when the full suffix, ordinals, and numeric/`SCHEDULE N` root presentation alias agree. The named `uk_replay_timeline_schedule_root_legacy_target_bound` issue preserves the compatibility seam; different schedules, body roots, duplicate enacted schedules, and non-schedule paths remain missing-target residuals. | Synthetic exact binding plus different-schedule, body-root, and duplicate-schedule negatives; archive-backed `ukpga/2020/17` Schedule 13 Parts 1/2 retain source-owned timeline rows and the Schedule 13 `ir_without_timeline` residuals disappear. Focused schedule-alias/physical/probe/invariant tests (39 passed), targeted Ruff/Ty and diff checks pass; v269 remains last complete broad UK shard. Final temporary commit/tree/object archive are recorded in the session handoff. |
| `v274-final` | Resolves an absent child target from the nearest active parent snapshot through anonymous presentation carriers only when the labelled path is unique; carries a typed transparent-carrier witness and leaves duplicate/wrong-kind matches unresolved. Emits non-blocking `timeline.target_bound_from_active_ancestor` / `TIME.TARGET_BOUND_FROM_ACTIVE_ANCESTOR`; does not seed INSERT descendants or widen replay authority. | Synthetic unique Schedule A1 paragraph and duplicate-carrier negative; archive-backed `ukpga/2020/17` A1 paragraph 4 timeline row with no missing-target residual; source-first canary: 719 projected snapshots, zero overlaps, 259 adjudications, 194 typed invariant rows. Core replay/timeline 25-file shard, UK physical 23-test set, registry 84-test checks, Ruff/Ty and diff checks pass. Temporary commit/tree/object archive are recorded in the session handoff. |
| `v275-final` | The UK timeline projection now admits the existing typed leaf-binding witness for an exact replay leaf below a named carrier, but only when the source payload/eId is unique, the selected root is preserved, and the source path is an anchored typed subsequence. A different schedule, sibling leaf, ambiguous interior carrier, or wrong root remains unresolved. The shared supplements-root alias also reconciles numeric `part:1` with enacted `PART 1` only after the schedule root is uniquely proven; no replay target lookup or mutation authority changes. | Synthetic named-carrier leaf positive and sibling negative, numeric schedule-part alias positive and absent-sibling negative; archive-backed `ukpga/2020/17` canary: 720 replay snapshots, 719 projected timeline operations, zero overlap findings, 311 adjudications, and 153 typed invariant rows (58 active-descendant, 56 same-source-shadow, 18 timeline-without-IR, 11 ancestor-owned INSERT descendants, 10 content-mismatch). Remaining Schedule 13 rootless child rows and body materialization variants stay typed residuals without a complete-parent witness. Focused UK/probe/schedule set 86 passed; timeline/property set 329 passed, 1 skipped; 25-file core replay/timeline shard 290 passed; targeted Ruff/Ty and diff checks pass. Cohesive temporary commit/tree/object checkpoint is recorded in the session handoff. |
| `v276-final` | The UK timeline projection admits one source-witnessed complete-parent marker for an exact supplements-root `REPLACE` of a top-level schedule: source/replay payloads must be equal, source/group/effective identity must match, and only the numeric/`SCHEDULE N` root presentation alias may differ. The observation-only `uk_replay_timeline_complete_parent_snapshot_bound` carrier stamps the projection copy with the existing completeness markers; core's narrow negative-space checker now includes `schedule` parents. Body/rootless/child replacements and mismatched payloads remain unmarked. | Synthetic exact positive and mismatched-payload negative; archive-backed `ukpga/2020/17` binds the real Schedule 13 replacement and verifies the marker; source-first canary: 143 typed invariant rows (58 active-descendant, 56 same-source-shadow, 8 timeline-without-IR, 11 ancestor-owned INSERT descendants, 10 content-mismatch), removing the ten legacy direct Schedule 13 child rows. UK physical set 27 passed; targeted Ruff/Ty and diff checks pass. Remaining body and other structural residuals stay explicit. Cohesive temporary commit/tree/object checkpoint is recorded in the session handoff. |
| `v278-final` | The UK timeline projection admits an observation-only `uk_replay_timeline_anonymous_container_snapshot_bound` witness for an exact anonymous payload (or a table's uniquely matching direct rows) inside one named replay snapshot container. Source/statute/effective/group/root identity, a unique physical target on the same container chain, and structural IR equality are required; duplicate payloads, changed columns, absent snapshots, and unrelated containers remain unresolved. Replay state, source operations, and action-family intent are untouched. | Synthetic row/table positives plus duplicate/wrong-target negatives; archive-backed `ukpga/2020/17`: 12 bindings, 722 source ops, 720 snapshots, 719 projected operations, and 136 typed invariant rows (58 same-source-shadow, 57 active-descendant, 11 ancestor-owned INSERT descendants, 7 content-mismatch, 3 timeline-without-IR). UK physical/probe set: 30 passed; bounded UK shard: 5,682 passed, 3 skipped, 4 expected passes; targeted Ruff/Ty, release hygiene, and diff checks pass. Temporary checkpoint commit/tree/object archive is recorded in the session handoff. |
| `dc4a91e49` (v279) | Narrows anonymous rebuilt-table projection to one exact contiguous direct-row sequence in one replay-owned table node. The complete ordered sequence, not global row text or list order, is the witness; duplicate/non-contiguous sequences and absent snapshots remain unresolved. | Synthetic contiguous table positive plus duplicate/wrong-target negatives; archive-backed `ukpga/2020/17` section 190(3) binding; source-first canary: 722 source ops, 720 snapshots, 719 projected operations, 133 typed invariant rows (58 same-source-shadow, 56 active-descendant, 11 ancestor-owned INSERT descendants, 6 content-mismatch, 2 timeline-without-IR). Targeted Ruff/Ty and focused physical/timeline/property tests pass. |
| `dc4a91e49` (v280) | Adds a separate observation-only `uk_replay_timeline_table_column_snapshot_bound` carrier for typed UK `between columns, insert` effects. Admission requires the source-owned single-column selector, unique physical target/table, adjacent column indices, exact post-replay inserted-cell alignment in planner order, and explicit span-row accounting; malformed/mismatched/ambiguous shapes remain residuals and no replay authority changes. | Synthetic geometry positive/mismatch witnesses; archive-backed `ukpga/2020/17` section 122 binding and probe adjudication; source-first canary: 132 typed invariant rows (58 same-source-shadow, 56 active-descendant, 11 ancestor-owned INSERT descendants, 6 content-mismatch, 1 timeline-without-IR). `tests/test_uk_physical_snapshot_binding.py`: 32 passed; timeline invariant/probe/property set: 342 passed, 1 skipped; bounded UK shard: 5,684 passed, 3 skipped, 4 expected passes; Ruff, Ty, release hygiene, and diff checks pass. Temporary checkpoint commit/tree/object archive is recorded in the session handoff. |
| `v281` | Aligns the core timeline-invariant checker with PIT subtree masking for a selected ancestor repeal. A historical child whose effective/enacted rank is at or before the selected ancestor tombstone is intentional negative space, not an active-descendant replay defect; a child effective after the repeal remains residual. The proof is address/timeline based and does not widen replay or infer text ownership. | Synthetic historical-child and post-repeal-child production-path witnesses; `tests/test_timeline_invariants.py`: 46 passed; source-first `ukpga/2020/17` canary: 86 typed rows (58 same-source-shadow, 10 active-descendant, 11 ancestor-owned INSERT descendants, 6 content-mismatch, 1 timeline-without-IR), with the 46 repeal-owned descendants removed and the remaining structural frontiers explicit. Targeted Ruff/Ty pass; bounded UK shard and final checkpoint are recorded in the handoff. |
| `v282` | Canonicalizes anonymous UK `pgroup` carriers at the replay-snapshot/timeline waist. Core address traversal already flattens an unlabeled `pgroup`, but UK physical snapshots retained it and created a rootless duplicate key, leaving the exact source repeal detached from its canonical `part/chapter/section/subsection` timeline row. The named-carrier negative remains preserved; this is path evidence only and grants no replay authority. | Synthetic anonymous-`pgroup` positive and labeled-wrapper negative; real source-first `ukpga/2020/17` sequence 2129 now projects to the canonical section 61(7) row, reducing typed rows 86 → 75 (active-descendant 10 → 4; same-source shadow 58 → 57; content mismatch 6 → 2). `tests/test_uk_physical_snapshot_binding.py`: 33 passed; `tests/test_timeline_invariants.py`: 46 passed; targeted Ruff green. Bounded UK shard and checkpoint are recorded in the handoff. |
| `v283` | Mirrors PIT materialization's lower-parent negative-space rule in the typed timeline invariant checker. A selected subsection/paragraph parent snapshot may own older descendants only when its typed date rank is strictly newer; structural-renumber snapshots remain excluded and equal-date precedence stays with the existing typed complete-parent/source rules. No source operation, projection authority, or replay mutation is changed. | Synthetic historical/post-parent-child production-path witnesses; source-first `ukpga/2020/17` canary: 722 operations, 720 replay snapshots, 719 projected operations, 69 typed rows (54 same-source shadow, 11 ancestor-owned insert descendants, 2 content mismatches, 1 timeline-without-IR, 1 remaining active-descendant row). Focused timeline tests: 48 passed; targeted Ruff/Ty green. The equal-date definition-child residual remains explicitly open pending a typed completeness witness. |
| `v284` | Adds a typed UK definition-parent snapshot witness for the equal-effective Sentencing Act definition-child repeal lane. Only a `TEXT_DEFINITION_CHILD_PARAGRAPH` delete carrying the existing `uk_effect_definition_child_repeal_text_patch` provenance, a rooted subsection suffix, and a marked Definition payload with the named child absent may stamp the projection complete. Core PIT/timeline selection then masks that same-source equal-date absent child only when the parent operation is ordered after it; other-source children and malformed/still-present payloads remain residuals. | Synthetic positive/negative projection and PIT/checker witnesses; archive-backed `ukpga/2020/17` sequence 2302 emits `uk_replay_timeline_definition_parent_snapshot_bound`, and the canary falls 69 → 67 typed rows (53 same-source shadow, 11 ancestor-owned insert descendants, 2 content mismatches, 1 timeline-without-IR). Focused physical/probe/timeline/catalog set: 103 passed; targeted Ruff/Ty green. |
| `v285` | Extends the same observation-only completeness witness to two already-typed UK Definition-list rewrite families: tail replacement after a named child anchor (`TEXT_IN_DEFINITION_CHILD_TAIL…AFTER…TO_END`) and insertion after a Definition anchor (`TEXT_AFTER_DEFINITION_…`). Admission remains exact-source/provenance scoped, requires the existing Definition marker plus typed child metadata, and preserves the delete lane's separate named-child-absence proof. The emitted adjudication now records `selector_family`; no source operation or replay authority changes. | Synthetic production-shaped tail/anchor positives plus the existing delete negative and probe emission witness; archive source-first run still reports 67 typed rows because the remaining same-source shadows are duplicate flattened child occurrences rather than negative-space omissions. Focused physical/probe set: 39 passed; targeted Ruff/Ty and the prior v284 corpus/UK gates remain the release gate. |
| `v286` | Aligns the core timeline-invariant materialized-node index with the ordinal-aware address traversal used by timeline compilation. Duplicate labels carried through transparent containers now retain sparse occurrence selectors in the checker, so each active child compares against its exact replay node instead of collapsing to a path-only sibling and emitting a false `same_source_descendant_shadow`. The legacy private helper signature remains compatible; no replay or projection authority changes. | Synthetic duplicate parent/child payload checker witness plus existing ordinal/root tests; archive source-first `ukpga/2020/17` canary falls 67 → 32 typed rows (53 → 18 same-source shadows; 11 ancestor-owned INSERT descendants, 2 content mismatches, 1 timeline-without-IR remain). Focused timeline/ordinal set: 56 passed; targeted Ruff/Ty green. |
| `v287` | Extends the timeline shadow check's existing typed newer-descendant overlay proof across the explicit/rootless schedule alias pair. A parent snapshot with a later active child version is now recognized as an expected materialization overlay even when the child timeline carries the supplements root and the parent uses the legacy rootless key; no raw text or path broadening is involved. Active-descendant/materialization residuals remain separate. | Synthetic rooted schedule parent/child overlay witness; archive source-first `ukpga/2020/17` canary falls 32 → 29 typed rows (18 → 15 same-source shadows; 11 ancestor-owned INSERT descendants, 2 content mismatches, 1 timeline-without-IR remain). Focused invariant/ordinal set: 57 passed; targeted Ruff/Ty green. |
| `v288` | Adds an observation-only `uk_replay_timeline_schedule_partition_text_patch_bound` projection for a supplements-root `TEXT_PATCH` whose replay-owned snapshot inserts exactly one named `part` carrier and preserves every remaining typed path component. The source action/selector remain intact while the replay payload is carried for core timeline materialization; arbitrary carriers and mismatched descendants remain unresolved. Core timeline resolution also binds an exact explicit-root target to a rootless timeline key seeded by a prior replacement, without live-tree search or cross-compartment fallback. | Synthetic positive/negative and probe-adjudication witnesses; archive source-first `ukpga/2020/17` canary falls 29 → 25 typed rows (15 → 11 same-source shadows; 11 ancestor-owned INSERT descendants, 2 content mismatches, 1 timeline-without-IR remain). Full physical-snapshot file: 40 passed; schedule-alias core tests and targeted Ruff/Ty green. |
| `v295` | Lowers the source-owned quoted `entry that begins` schedule-list replacement form through the existing typed `uk_effect_schedule_list_entry_replace` operation. The selector records `source_anchor_form=entry_that_begins`; replay replaces only the unique direct entry whose text begins with the source anchor and keeps ambiguous matches unresolved. | Synthetic compile/observation, unique-prefix production replay, and ambiguous-prefix negative witnesses; archive-backed `ukpga/1978/30` effect `key-cc1865c36ce8243de301c79a33418976`; schedule compiler 1,470 passed; effect/miss/source-adjudication set 644 passed, 3 skipped; targeted Ruff/Ty clean. |


Timeline projection checkpoint (`a167b1e6c`, shard follow-up `1f89dd3a8`, compatibility refinement `d7351cb36`): replay-owned physical snapshots
from one exact UK source effect are composed only after matching statute id,
group, effective date, sequence, and physical target; the retained final
snapshot and source/snapshot ids are emitted as the non-blocking
`uk_replay_timeline_same_effect_snapshot_composed` observation. Core timeline
address traversal and complete-parent payload seeding now assign sparse
ordinals to every duplicate exposed through transparent carriers, preserving
both parent and child occurrence frames. The source-first canary projects 721
rows with one composition witness and one genuine same-effective cross-source
overlap; ordinal-aware traversal intentionally exposes additional typed
`ir_without_timeline` residuals rather than dropping them. No replay operation
or authority lane is widened.

## 8. Verification and comparison register

Current checkpoint evidence (`68d07dbff`, after master merge `e56f0c0fe`): the focused Schedule 22 parent,
schedule connector, definition-child at-end, prior Schedule 20, and
explicit-table-carrier source-carrier tests, full schedule compiler,
replay-adjudication shard, and UK catalog gate are green (the full schedule
compiler is 1,463 passed; the replay-adjudication shard is 403 passed; the
serial full UK shard is 5,525 passed and 16 skipped). The source-first
`ukpga/2020/17` bench is status OK with 722 operations, 2,718 effect rows,
3,055 lowering observations/rejections, one existing blocking appropriate-place
table residual, 3,254 replay adjudications, 98.4% commenced replay EID, peak
RSS 607 MB, effect-accounting PASS, and guard-liveness PASS. The two Schedule
22(83) child effects now carry the named nearest-parent rule and replay their
`weapon` → `weapon or corrosive substance` patches without text-match-missing
rows; the distinct `uk_empty_schedule_shape_gap` source-shape residual remains
visible rather than being folded into this closure.

Latest boundary checkpoint (`b260d10f1`): exact schedule targets below a
transparent `schedule/part` wrapper now carry the existing named physical-path
recovery allowance into the core mutation-boundary audit. The source-first
`ukpga/2020/17` canary remains status OK (723 operations, 2,718 effect rows,
98.4% commenced replay EID, effect-accounting and guard-liveness PASS); the
per-op boundary observation count falls 327 → 143 and replay-bug adjudications
fall 560 → 376. The unlabeled schedule `p1group` wrapper production contract
still emits only its dedicated recovery observation, so the new allowance does
not widen that separate carrier family.

Table-row boundary checkpoint (`4aab56638`): source-owned table-entry row
inserts now capture the exact indexed physical table path before copy-on-write
and declare the existing row-insert recovery rule only after a successful
write. A wrapped body table-row production witness lands the inserted row with
no per-op boundary finding; absent path evidence remains conservative. The
focused physical-boundary/replay/receipt set is 430 passed and the serial full
UK shard is 5,538 passed, 16 skipped, and 4 expected xpasses. The broader
source-first canary was not rerun for this narrow table-helper seam.

Heading-facet boundary checkpoint (`bec70f13d`): explicit heading facets now
declare the exact indexed physical carrier path after a successful write when
the source-owned wrapper is a body `part`/`p1group` or rooted `schedule/part`.
The generic logical target declaration is skipped for heading facets, so the
boundary proof follows the enacted heading carrier rather than a section
address. Other heading carriers remain conservative. The focused
physical-boundary/replay/receipt set is 432 passed; the serial full UK shard is
5,540 passed, 16 skipped, and 4 expected xpasses; and the source-first canary
is status OK with 723 operations, 2,718 effect rows, 131 boundary
observations, 364 replay-bug adjudications, 98.4% score, effect-accounting
PASS, and guard-liveness PASS.

Schedule-root insert checkpoint (`c85c211f2`): a child INSERT whose exact
selected parent is the physical schedule node now carries that parent path into
the mutation-boundary proof when the existing UK kind/label matcher validates
the typed schedule segment (for example, target `schedule:10` against enacted
`SCHEDULE 10`). The lane does not admit nested wrappers or a mismatched root.
The focused physical-boundary/replay/receipt set is 433 passed; the serial full
UK shard is 5,541 passed, 16 skipped, and 4 expected xpasses; and the
source-first canary is status OK with 723 operations, 2,718 effect rows, 98
boundary observations, 331 replay-bug adjudications, 98.4% score,
effect-accounting PASS, and guard-liveness PASS.

Schedule-root heading checkpoint (`4196913f0`): an explicit heading facet
targeting `schedule:1/heading` now declares the exact physical schedule node
after a successful write when the existing root-scoped kind/label matcher
proves the enacted `SCHEDULE 1` carrier. This closes only the single-node root
shape; nested schedule wrappers remain conservative. The focused
physical-boundary/replay/receipt set is 434 passed; the serial full UK shard is
5,542 passed, 16 skipped, and 4 expected xpasses; and the source-first canary
is status OK with 723 operations, 2,718 effect rows, 96 boundary observations,
329 replay-bug adjudications, 98.4% score, effect-accounting PASS, and
guard-liveness PASS.

Schedule heading storage-parent checkpoint (`5e8a531d1`): a schedule heading
facet can be carried by an anonymous `schedule/part/p1group` whose sole
structural child is the source-named paragraph. The typed heading lane retains
the full p1group path as evidence but declares only the exact schedule/part
prefix that owns the CoW write; wrong roots, named wrappers, and non-heading
targets remain conservative. The focused physical-boundary set is 16 passed,
the full UK shard is 5,626 passed, 3 skipped, and 4 expected xpasses, and the
source-first `ukpga/2020/17` canary is status OK with 722 operations, 2,718
effect rows, 27 boundary observations, 260 replay-bug adjudications, and 98.4%
commenced replay EID. Effect-accounting and guard-liveness PASS; targeted
Ruff/Ty pass.

Body storage-parent checkpoint (`3d32e08f0`): the enacted body can carry a
source-named section below `part/chapter/(crossheading)/p1group`. When the
section owns an anonymous nested `pgroup`, the boundary lane declares the
section prefix; when source-named descendants sit directly under the section,
copy-on-write reports the transparent chapter and the lane declares the exact
part/chapter prefix. Both paths are admitted only after the typed helper proves
the already-selected target or insert-parent suffix; named wrappers, wrong
roots, and nested `pgroup` variants remain conservative. The focused replay
adjudication module is 414 passed, the full UK shard is 5,624 passed, 3
skipped, and 4 expected xpasses, and the source-first `ukpga/2020/17` canary
is status OK with 722 operations, 2,718 effect rows, 31 boundary observations,
264 replay-bug adjudications, and 98.4% commenced replay EID. Effect-accounting
and guard-liveness PASS; targeted Ruff/Ty pass. The affected CI wrapper reaches
global Ty but remains red on 24 unrelated optional `PIL`/`pypdfium2` imports.

The archive-backed production witness preserves the `Public Order
Act 2023` predecessor and lets the dependent Employment Rights row resolve;
without the claim, the default source-first path remains conservative. The
focused claim/archive/replay set is 100 passed. The opt-in canary is status OK
with 723 operations, 2,718 effects, 3,055 lowering observations, zero blocking
lowering or authority rejections, 98.4% commenced replay EID, effect-accounting
PASS, and guard-liveness PASS. The full UK shard was not rerun for this small
claim-carrier wave; the full schedule compiler is now 1,464 passed. The affected CI gate remains red only on the known optional
PDF/image dependency imports (24 unrelated Ty diagnostics).

Targeted Ruff/Ty are clean. The affected CI gate reaches the repository-wide
Ty step and remains red on the known 31 optional PDF/image dependency and
unrelated test/fake-archive diagnostics; no diagnostic names the changed UK
modules or tests. The regex gate also remains red only on its two unrelated
new-violation files (`src/lawvm/tools/bench.py` and
`src/lawvm/uk_legislation/source_action_inference.py`); the changed
`source_parent_payloads.py` file is already represented in the gate's
allowlisted inventory.

The review uses bounded commands and records failures rather than refreshing
baselines around them. Relevant passing evidence at the base checkpoint:

- `tests/test_uk_replay_adjudications.py`: 391 passed after the rooted event
  coordinate and duplicate-fallback fixes.
- Full-statute seam/receipt tests: 32 passed; recovery/physical-boundary and
  action-family set: 41 passed; core apply-boundary set: 61 passed.
- Rooted migration, descendant-renumber, proof-carrier, schedule-column, and
  source-adjudication regressions: 388 passed.
- `tests/test_uk_schedule_compile.py`: 1,435 passed after the substitution action-family checkpoint.
- Archive effect-generation and production acquisition tests: 9 passed; the
  real `ukpga/1961/33` missing-page witness now returns no effect rows and a
  blocking `uk_effect_feed_generation_incomplete_rejected` residual.
- Duplicate-effect identity suite: 413 passed; `asp/2002/13` competing
  variants are withheld while unrelated effects remain available; the
  archive-wide duplicate census found 1,616 identical groups and 579
  conflicting groups across 44 statutes.
- Explicit after-anchor insert versus substitution-family lowering and replay:
  1,508 combined tests passed, including the real-shaped
  `ukpga/2006/52 s.132(1A)` REPLACE witness and mismatched-anchor negative.
- Typed source-action inference, contextual/negated/range negatives, repeal-table
  XML-shape gating, and compound lettered text-patch production: 1,447 passed;
  the new guard emits `uk_effect_source_action_inference_unresolved_rejected`
  before replay for unresolved action-like prose.
- Full `tests/test_uk*.py`: 5,411 passed, 14 skipped after the savings and
  manual-claim binding checkpoints; the archive-drift claim is now an explicit
  typed residual rather than a failing or silently non-emitting claim.
- The current full UK run reaches 5,483 passed and 16 skipped, with no
  failures. The two `ukpga/1961/33` miss assertions are skipped only after the
  report exposes the blocking `uk_effect_feed_generation_incomplete_rejected`
  residual for the certified missing page 33; they are not treated as replay
  evidence until a complete source generation is available.
- The production UK table-row receipt lane now agrees with its physical
  copy-on-write mutation: the landed table path, pre/post hashes, named
  row-insert rule, and independent observed-write audit are all asserted. The
  focused receipt/replay set is 418 passed.
- The rooted evidence coordinate namespace now rejects an explicit
  `root="forest"` before projection, preserving the distinction between a
  frontend compartment and the synthetic whole-statute receipt subject. The
  focused seam/replay/receipt set is 430 passed; changed-module Ty/Ruff are
  clean, while the affected Ty gate remains red only on pre-existing optional
  dependency and test-typing diagnostics.
- The lineage carrier now preserves source/destination sparse ordinal frames
  for duplicate-labelled RENUMBER events; the production witness selects the
  second duplicate section and emits matching ordinal-bearing migration
  addresses. The focused replay/migration/lineage set is 428 passed.
- Standalone UK Pblock cross-heading payloads now retain a source-named,
  rooted section/article placement anchor; body/schedule duplicate-label,
  combined-list, and unmatched-witness regressions pass. The heading-facet set
  is 19 passed and the focused schedule heading/cross-heading set is 80 passed.
- The cross-heading checkpoint's serial full UK shard reaches 5,458 passed and
  16 skipped. A parallel xdist attempt hit archive/SQLite setup failures, so
  the serial result is the authoritative full-shard gate.
- The direct whole-act no-op checkpoint adds an executor-level guard beneath
  that seam; its focused replay/receipt/whole-act set is 21 passed, with exact
  state identity and zero mutation events/receipts on the empty forest.
- UK warm EID indexing now rekeys only suffix aliases owned by the rebuilt
  CoW chain, and source-anchor candidate deduplication records repeated
  non-candidates before the long-clause check. The focused warm/index,
  schedule, and replay set is 1,838 passed; the serial full UK shard is 5,482
  passed and 16 skipped.
- Recovery after the crash merged the rooted whole-Act snapshot/mutation
  coordinate wave and the warm-index CoW wave into `lawvm.uk`; their focused
  gates pass (299 snapshot/timeline/mutation tests and 23 CoW tests). The
  insertion-anchor root wave initially exposed a missing identity-helper import
  on the out-of-root branch; after `369c39d97`, the anchor and invariant-root
  production regressions pass (3 tests), with the insertion/source-adjudication
  gate at 394 passed. All commands ran under the 8 GB `systemd-run` cap.
- The bounded cross-heading recognizer now lowers the four previously residual
  `ukpga/2020/17` italic-heading text inserts plus its explicit structural
  heading insertion. The focused heading-facet set is 20 passed and the serial
  full UK shard is 5,493 passed and 16 skipped; the source-first bench records
  700 operations and 12 remaining blocking lowering rows, with effect-accounting
  and guard-liveness both PASS. All heavy commands ran under the 8 GB
  `systemd-run` cap; committed as `8268245dd`.
- The definition-child overlap recognizer now lowers the real
  `ukpga/2020/17` omission carrying “the ‘or’ before it” into a typed
  preceding-child connector rewrite plus the child repeal. The focused parser,
  replay, and compiler set is 12 passed; the serial full UK shard remains
  5,498 passed and 16 skipped, while the source-first bench reaches 702
  operations and 11 remaining blocking lowering rows. Effect accounting and
  guard-liveness both PASS, and the enacted replay witness confirms child c is
  removed while child b retains the source-owned comma. All heavy commands ran
  under the 8 GB `systemd-run` cap; committed as `4dd4db4ac`.
- The mixed heading/body insertion recognizer now keeps target-local quoted
  heading anchors out of the cross-heading facet lane and splits the real
  section-260 row into a subsection patch plus a parent heading patch. The
  focused parser/catalog/schedule gates are green (287 + 5 + 1,445), the
  serial full UK shard is 5,503 passed and 16 skipped, and the source-first
  bench records 706 operations with 8 blocking lowering rows. Effect
  accounting and guard-liveness both PASS; all heavy commands ran under the
  8 GB `systemd-run` cap; committed as `8dcaf2e48`.
- The schedule-item omission alias now admits the three real rows whose source
  says “paragraph (a/b)” but whose exact enacted nodes are `item:a/b` under
  numbered subparagraphs. The synthetic wrong-item guard and all three real
  compile→replay witnesses pass; the serial full UK shard is 5,505 passed and
  16 skipped, and the source-first bench records 709 operations with 5
  blocking lowering rows. Effect accounting and guard-liveness both PASS; all
  heavy commands ran under the 8 GB `systemd-run` cap; committed as
  `2ee4e7394`.
- The savings-qualified repeal frontier now distinguishes an explicitly named
  nested schedule paragraph from a whole-schedule mutation. Four real
  `ukpga/2020/17` omissions (Schedules 14, 15, and 22) compile to typed leaf
  repeals and replay away the enacted paragraph nodes; whole-schedule saved
  schedule rows remain withheld. The focused savings set is 29 passed and 3
  skipped, the serial full UK shard is 5,507 passed and 16 skipped, and the
  source-first bench records 718 operations with one blocking lowering row,
  2,718 effect rows, 3,240 replay adjudications, and effect-accounting plus
  guard-liveness PASS. All heavy commands ran under the 8 GB `systemd-run`
  cap; committed as `a239250f6`.
- Proposed-law branch import and graph/impact projection now preserve explicit
  compartment roots and duplicate-label ordinal selectors. The branch target
  uses the existing ordinal-aware identity token, so two typed duplicate
  targets retain distinct edge addresses and independently mapped current/
  proposed text; the focused branch set is 49 passed.
- The shared effect-graph address wire now preserves sparse duplicate-label
  ordinals, including through the public `effect_graph_wire` path, while
  ordinal-free shapes remain byte-compatible. The core effect/compile set is
  102 passed; committed as `137f3fbbd`.
- UK replay recovery adjudications now preserve ordinal-bearing identity tokens
  when an explicit duplicate-label target is resolved below a transparent Part
  wrapper; the production witness and focused gates are green; committed as
  `9ad692355`.
- Shared UK replay detail builders and source-backed recovery diagnostics now
  preserve ordinal-bearing identity tokens for valid targets while retaining
  malformed-carrier witnesses; duplicate-section and duplicate-schedule
  production witnesses are green; committed as `945c41704`.
- The production UK replay seam now preserves ordinal-bearing duplicate targets
  through EID lookup and physical/top-level timeline snapshots, including
  wrapper-prefix and canonical-path selector shifts; wrapped and unwrapped
  duplicate-section witnesses are green; the serial full UK shard reaches
  5,485 passed and 16 skipped; committed as `620808ef9`.
- UK CoW rollback/removal now preserves warm EID and tree-path indexes, and
  bounded rekeys no longer allocate full index snapshots; warm-index
  witnesses and the replay/compiler shard are green; committed as `76a2dc43a`.
  Whole-Act MutationEvent fan-out now carries exact rooted sparse-ordinal
  coordinates; duplicate body/schedule and nested duplicate witnesses are
  green, committed as `40bf48653`.
- Whole-Act text-patch snapshots now retain rooted sparse-ordinal duplicate
  identity, and supplement PIT overlays run in the explicit supplements root;
  the duplicate body/schedule replay → timeline → PIT witness and UK replay
  compiler shard are green.
- The follow-up equal-diff rollback applies the same conservation contract to
  byte-identical section REPLACE and other direct no-write helpers; 38 focused
  no-op/root/receipt tests and the 428-test replay/migration/lineage set pass.
- UK apply-seam, recursive-descent, replay-state, and action-family set: 51 passed.
- Module-role, shard, naming-hygiene, and UK rule-catalog ratchets: 102 passed;
  the standalone UK catalog gate is now also green after exposing the three
  previously dead emitted rule ids.
- Ruff and targeted `ty` pass for the changed UK replay files.

The affected gate reached global `ty` and reported 31 diagnostics in optional
image/PDF dependencies and unrelated test/fake-archive typing. No diagnostic
named the changed heading-facet production or test files. This is a scoped
result, not a green full-CI claim.

For future semantic or temporal changes, the target statute/node reproduction
runs first. Corpus-scale replay/lowering changes then require a saved relevant
bench comparison in which every regression above threshold is investigated.

## 9. Manual and external frontiers

The following categories are expected to survive deterministic compiler work
and must remain first-class rather than guessed away:

- contingent, conditional, appointed-day, or cross-act commencement;
- savings, transitional provisions, exceptions, and scope conditions whose
  application depends on facts outside the source text-state;
- span-versus-enumeration and cross-act placement ambiguity;
- source publication gaps, malformed upstream artifacts, and acquisition-lane
  disagreement;
- official-consolidation editorial choices, stale text, and genuine oracle
  error;
- human adjudication or external facts carried only as non-authoritative
  overlay until exact-subject validation admits them.

The frontend approaches totality by accounting for these categories, not by
forcing them into deterministic replay.

## 10. Update discipline

Each review wave updates §4 and §6. Each implementation wave records its rule,
witness, tests, commit, merge, and remaining limitation in §7–§8. A finding is
never marked closed merely because code was written or a local unit test passed.
The ledger remains monotone: superseded hypotheses keep a short disposition so
the same question is not rediscovered.

The prior broad UK shard was green for its then-current archive generation. The
current run records the page-certificate frontier for `ukpga/1961/33` (missing
page 33) as two explicit skips; the loader correctly emits the blocking
incomplete-generation residual rather than replaying a valid prefix. One persisted
overlay claim names an editorial `Commentary` id that is no longer an effect
feed row; it remains in the authored store as evidence, while production emits
the cataloged blocking binding residual and withholds promotion. `uv`/full CI
was not run because dependency resolution is network/DNS-blocked in this
environment; the local `.venv` ruff/ty and bounded pytest gates above are the
reproducible evidence for this checkpoint.

### v289 descendant structural effects before ancestor heading snapshots (2026-08-10)

The UK schedule-materialization scheduler now carries a typed dependency from a
same-source destructive descendant operation (repeal, replace, renumber, or
move) to an ancestor heading facet. This preserves the existing heading-before-
unrelated-sibling-insert rule while preventing an ancestor snapshot from being
captured before a legally earlier descendant removal. The dependency is rooted,
source/date scoped, and sequence-directed (only an earlier descendant can
precede the heading); unrelated or later targets retain their prior order.

The synthetic ordering witness and the archive-backed ``ukpga/2020/17`` witness
both prove that Schedule 10 paragraph 21 is absent from the post-heading
snapshot. The source-first timeline canary now reports zero typed invariant
violations. Focused schedule-order, physical-snapshot, timeline, and real-
archive tests pass; replay authority and source operation payloads are
unchanged.

### v290 recovery allowances require a same-operation replay witness (2026-08-10)

The UK apply seam no longer treats a structurally valid ``(path, rule_id)``
recovery allowance as replay authority by itself. The allowance validator now
requires an exact same-operation adjudication whose kind is the declared rule;
when it is absent, replay records the typed
``uk_replay_recovery_allowance_witness_missing`` finding and keeps the boundary
escape observable in the default (nonblocking) lane. The schedule-list entry
repeal branch is an explicit narrow alias: its generic physical-path allowance
is witnessed by the dedicated
``uk_replay_schedule_list_entry_repeal_resolved`` adjudication emitted by that
selector owner. No unrelated operation or adjudication can satisfy the check.

The forged full-seam materializer regression proves that path-only
self-declaration cannot widen the boundary, while the real missing-leaf
recovery and schedule-list repeal witnesses prove the owned positive lanes.
The source-first ``ukpga/2020/17`` canary remains at 722 operations, 720
snapshots, 718 projected rows, zero typed invariant violations, and zero
missing-witness findings. The affected canonical gate is green across Ruff,
Ty, shard ownership, 47 boundary tests, 5,697 UK tests, and release hygiene.

### v291 replay-evidence ownership and stale UK frontier ratchets (2026-08-10)

The recovery-witness finding introduced in v290 is now part of the UK source
adjudication vocabulary and believed-spec catalog:
``uk_replay_recovery_allowance_witness_missing`` is classified as replay debt,
not ``unknown`` evidence. This preserves the strict-block/observe-mode seam
semantics while making a missing same-operation proof visible to every ledger
consumer.

Four UK regressions that had remained marked ``xfail`` are now ordinary
source-backed tests: the emitted-adjudication ownership guard, the
``ukpga/1968/67`` savings-qualified schedule miss report, and both historical
table first/second-column lowering/replay witnesses. The promotion removes only
stale test debt; no oracle overlap or raw-text heuristic is promoted to replay
authority.

The shared catalog anti-drift ratchet also received the exact missing hypotheses
for the same-moment withholding findings in EE/NO/SE/NZ and the four FI
attribution/timeline rules now carrying explicit P roles and falsifiers. These
are metadata-only evidence-plane changes required for the affected tools shard
to account for every discovered rule literal.

Evidence and gates:

- source-first ``ukpga/2020/17`` canary (``/tmp/probe_uk_residuals_v291.out``):
  722 operations, 720 snapshots, 718 projected operations, zero typed
  invariant violations and zero adjudication residuals;
- EE/FI/NO/SE/UK/EU/NZ catalog and metadata set: 51 passed;
- affected canonical gate: Ruff, Ty, shard ownership, boundary (47 passed),
  tools shard (857 passed, 5 skipped, 2 xpassed), UK shard (5,701 passed,
  3 skipped), and release hygiene green (330.768s total).

### v296 UK checker-derived accepted status (2026-08-11)

The accepted-subset certificate surface now derives its public status from the
current certificate validity, accounting partition, blocking findings, and
write-audit qualification.  A stale or tampered stored ``exact`` claim is
serialized as ``blocked`` and cannot make ``accepted_proof_complete`` true;
empty universes remain ``unsupported`` and qualified landed audits remain
``qualified``.  The authored status remains inside the certificate payload so
the downgrade is itself detectable and reproducible.

Evidence and gates:

- tampered-root regression asserts checker-derived ``blocked`` in both the
  carrier and serialized projection;
- accepted-subset audit module: 11 passed;
- targeted Ruff and Ty checks clean.

### v295 UK accepted-evidence lane conservation (2026-08-11)

The accepted-subset checker now classifies every supplied evidence row against
the accepted operation lane.  Evidence keyed to a rejected operation (by
legacy id or explicit input position) emits the existing
``uk_accepted_subset_audit.evidence_key_invalid`` finding and blocks the
certificate; it remains present in the certificate root for audit rather than
being silently discarded.  This closes a proof-plane conservation hole without
changing replay or turning evidence into authority.

Evidence and gates:

- rejected-operation evidence negative witness plus the existing duplicate and
  positional accepted-subset tests;
- accepted-subset, structural review, divergence-account, and comparison set:
  54 passed, 4 skipped;
- targeted Ruff and Ty checks clean.

### v294 UK before-edge cycle refusal (2026-08-11)

The low-level UK before-edge topological helper no longer returns the original
input sequence when a dependency cycle or otherwise incomplete order survives.
It raises the typed ``UKBeforeEdgeOrderingError`` carrying deterministic cycle
members (or the unresolved operation ids), while the outer preparation path
continues to reject known cycle members with the existing conserved
``uk_replay_ordering_cycle_blocked`` adjudication.  This closes the remaining
input-order fallback at the ordering seam without changing valid renumber →
descendant-insert ordering.

Evidence and gates:

- direct cyclic helper witness asserts the typed cycle and serialized ids;
- existing renumber-before-insert ordering plus the full replay-adjudication
  module: 415 passed;
- targeted Ruff and Ty checks clean.

### v293 UK effect-coordinate dimension ownership (2026-08-11)

The effect-coordinate join no longer treats absent application, purpose, or
expiry evidence as ``not_applicable``.  Those dimensions now require an
explicit ``UKEffectDimensionEvidence`` owner row with source references;
without one the disposition emits ``SOURCE_MISSING`` plus the cataloged
``uk_state_coordinate.effect_dimension_source_missing`` finding and remains
non-terminal.  Feed-provided territorial application remains a typed source
witness, while conflicting owner evidence is retained as a blocking conflict.
Prospective dimensions also preserve missing/unparseable source dates rather
than collapsing them to ``not_applicable``.  Orphaned or duplicate owner rows
are rejected, and the disposition serializes the typed evidence and finding
ids so the residual cannot disappear at projection.

Evidence and gates:

- synthetic no-owner, explicit ``not_applicable`` owner, and duplicate-owner
  production-path witnesses in ``tests/test_uk_state_coordinate.py``;
- state-coordinate, temporal/extent, rooted-comparison, structural-review, and
  UK catalog set: 41 passed, 4 skipped;
- targeted Ruff and Ty checks clean.

This is an evidence/coordinate closure only.  It does not promote any source
dimension to replay authority or claim that the purpose/expiry owners are
implemented; unowned rows remain a blocking frontier.

### v292 UK CTSF oracle/editorial baseline ratchet (2026-08-10)

The real UK anchor scorer was rerun before promoting the remaining two CTSF
``xfail`` tests. The live result differs from the committed baseline only in
the typed ``oracle_editorial_pathology`` family: total residuals move from 215
to 298, with ``asp/2010/3`` 11→96, ``nia/2000/4`` 12→11, and ``ukpga/2012/14``
65→64. No ``replay_bug`` or ``unknown`` family appears, so this is a
non-billable evidence-plane move rather than a replay authorization change.

The frozen baseline and its source comments now carry those exact counts, and
``test_committed_uk_baseline_matches_real_corpus`` plus
``test_uk_real_corpus_gate_passes`` are ordinary corpus-backed regressions.
The predict-then-compare run was captured at ``/tmp/uk_ctsf_live_v292.json``;
the scorer is deterministic for the frozen archive and no source operation,
target resolver, or mutation seam was changed.

### v297 UK accepted write-side-channel conservation (2026-08-11)

The accepted-subset checker now closes the write-side proof join instead of
checking receipt, independent audit, and mutation event as unrelated rows.  An
accepted row must bind the audit's declared footprint exactly to the receipt's
declared footprint, carry a landed primary path covered by that footprint, and
show mutation-event touched paths covered by the same physical write.  Missing
or out-of-footprint paths emit the typed
``uk_accepted_subset_audit.side_channel_conservation`` finding and block the
checker-derived status.

The UK structural-review production lane also conserves orphan mutation-event
and independent-write-audit rows as the same typed finding rather than
dropping them after queue matching.  These findings remain inside the
certificate root and cannot grant replay authority.

Evidence and gates:

- receipt/audit footprint mismatch, mutation-event escape, and orphan finding
  witnesses in ``tests/test_uk_accepted_subset_audit.py``;
- accepted-subset audit plus structural review, rooted comparison, divergence
  account, and write-receipt tests: 78 passed, 4 skipped;
- targeted Ruff and Ty checks clean.

This closes a proof-plane accounting seam only.  It does not promote any
receipt, audit, or event into replay authority, and archive-backed structural
review remains skipped where the local farchive is unavailable.

### v298 UK LegalAddress inventory identity/ordinal ratchet (2026-08-11)

The W0B address inventory now treats sparse ordinals as part of a derived
address's identity.  A ``LegalAddress`` reconstructed from ``.path`` without
preserving ordinals is classified as a forbidden derived rebuild, while a
derived path carrying the existing root and ordinal frame is classified as a
typed coordinate replacement.  The inventory site key is now a unique,
deterministic per-file constructor ordinal rather than an AST-content digest;
identical constructors therefore cannot overwrite each other in the catalog.
The ratchet also reports reviewed sites that disappear from the current scan,
so deletion or relocation cannot silently shrink audit coverage.

Evidence and gates:

- synthetic missing-ordinal and removed-site ratchet witnesses plus a
  production inventory uniqueness assertion in
  ``tests/test_uk_address_inventory.py``;
- regenerated 51-site ``notes/UK_LEGAL_ADDRESS_INVENTORY.json`` catalog;
- inventory shard: 5 passed; targeted Ruff/Ty pending in the affected gate.

This is a static audit-plane improvement.  It does not make source-witness
addresses replay authority or alter legal-state lookup.

### v299 UK divergence dossier assumption-root binding (2026-08-11)

The typed UK divergence account now carries the deterministic root of the
declared UK assumption register.  Every account produced through the rooted
comparison builder records the same content-addressed boundary set in its
projection and account root; a caller may supply a separately witnessed root
for an explicitly pinned run by supplying its typed assumption set, but a
missing root is never represented as an empty or author-set clean claim.  The
root remains evidence-plane metadata and
does not enter replay state, node identity, or mutation authorization.

Evidence and gates:

- default and alternate-root production-builder witnesses in
  ``tests/test_uk_divergence_account.py``;
- targeted UK divergence-account and assumption-register tests;
- targeted Ruff and Ty checks.

This closes one W3 dossier-provenance seam only.  It does not make any declared
assumption false, remove a manual/source frontier, or authorize replay.

### v300 UK effect-coordinate residuals in the causal dossier (2026-08-11)

The divergence account now accepts the already-owned typed effect-coordinate
dispositions and conservatively classifies a rooted row only when its keyed
source effects have a non-terminal temporal or extent/application dimension.
The additive account surface is explicitly versioned as
``lawvm.uk_divergence_account.v2``.
The structural-review production path derives those dispositions from the
effect account and temporal/extent source owner, retaining missing application,
purpose, and expiry owners as evidence rather than treating them as
``not_applicable``.  Unkeyed rows are not smeared with another effect's
unknowns, and the dispositions remain projection metadata with no replay
authority.

Evidence and gates:

- keyed temporal residual and serialized-disposition witness in
  ``tests/test_uk_divergence_account.py``;
- structural-review integration uses the existing temporal/extent and state-
  coordinate owners without a second parser;
- targeted Ruff and Ty checks.

This is a W2 evidence/commensurability join.  It does not promote unknown
dimensions to legal-state values or claim that application, purpose, expiry,
savings, or territorial slicing are solved.

### v301 UK replay root-scoped EID parent resolution (2026-08-11)

UK replay target, insertion-anchor, invariant, and derived-parent EID lookup
now receives the typed body/supplements compartment before consulting the
forest-wide index.  Warm global hits remain only candidates: their physical
path must prove the requested root, and ambiguous or cross-root hits fall back
to a root-local walk.  An unscoped lookup is retained only as an observation
for the existing insertion-anchor mismatch finding; it can never supply a
replay parent.  This closes a production-path root-hijack where a missing
schedule parent could otherwise bind a colliding body EID.

Evidence and gates:

- production insertion regression with a missing schedule parent and colliding
  body EID in ``tests/test_uk_replay_anchor_root.py``;
- rooted anchor/invariant/write-receipt and replay-adjudication suite: 468
  passed;
- targeted Ruff and Ty checks clean.

This closes a W0B replay-lookup seam only.  It does not widen target recovery,
grant global EIDs legal identity, or resolve any source/temporal frontier.

### v302 UK unknown-root replay rejection (2026-08-11)

The UK EID lookup helper now fails closed for an explicit compartment outside
the typed ``body``/``supplements`` forest.  Unknown roots are no longer treated
as rootless body witnesses; the normal replay seam emits the existing typed
``uk_replay_malformed_target_address`` / ``root_unknown_for_uk_statute``
diagnostic before lookup, while direct resolver callers fail loudly rather
than receiving a cross-compartment candidate.

Evidence and gates:

- production ``LegalAddress(root="annex")`` replay witness proves the body
  remains byte-identical and the malformed-target finding is conserved;
- ``tests/test_uk_replay_anchor_root.py``: 3 passed;
- targeted Ruff and Ty checks clean.

This closes the unknown-root portion of W0B.  It does not add an annex forest,
reinterpret rootless source witnesses, or widen any recovery rule.

### v303 UK source manifestation assessment (2026-08-11)

The existing UK XML content classifier now exposes a typed
``UKSourceManifestationAssessment`` evidence carrier.  It records the work and
requested manifestation, source locator/time, body digest, parsed schema
identity, acquisition/content/legal-tree statuses, body/supplements/other root
counts, source-quality tier, and a conserved typed finding.  The assessment
derives replay-base admissibility only from ``parsed_nonempty``; metadata-only,
malformed, schema-unsupported, unavailable, and typed-empty manifestations
remain non-admissible without being collapsed to an ordinary empty statute.
The builder reuses the one parsed content observation and carries no operation
or execution authority.

Evidence and gates:

- metadata-only, malformed, typed-empty, and replay-base negative synthetic
  witnesses;
- archived production canaries for ``ukpga/1907/51``, ``ukpga/1972/70``, and
  ``ukpga/1984/27`` (enacted XML metadata/PDF frontiers), plus a structured
  ``ukpga/1985/66`` control;
- source-state, acquisition-frontier, PDF-gap, and source-adjudication set:
  421 passed;
- targeted Ruff and Ty checks clean.

This closes the W0C source-status carrier seam only.  It does not recover PDF
text, choose a manifestation, or grant metadata evidence replay authority.

### v304 UK structural review consumes source manifestation assessments (2026-08-11)

The UK structural-review production path now consumes the typed
``UKSourceManifestationAssessment`` for both the enacted replay base and the
selected oracle manifestation.  Admission/blocking comes from the assessment's
source-owned byte/content/legal-tree decision; the review no longer rebuilds a
second classifier decision from a lossy content state.  The dossier header
records each manifestation's quality tier, byte/content/legal-tree statuses,
schema identity, and body/supplements/other root counts.  The causal divergence
source witness projects the oracle assessment's manifestation id, quality tier,
schema, root counts, digest, and findings into the evidence account; these are
descriptive source facts and do not grant replay authority.

Evidence and gates:

- source-assessment block-reason unit witnesses for metadata-only XML;
- source-witness projection unit with a rooted parsed XML control;
- live ``ukpga/1978/30`` structural-review production path (basic dump and
  coordinate-blocked causal account) asserts the typed source header/witness;
- source-state, divergence-account, and non-slow structural-review set: 67
  passed;
- targeted Ruff and Ty checks clean.

This closes the W0C-to-measurement wiring seam only.  It does not make the
keeper authoritative, recover PDF text, or make a noncommensurate comparison
eligible for assurance.

### v305 UK address inventory covers dataclass reconstruction seams (2026-08-11)

The UK LegalAddress inventory ratchet now records direct constructors, every
UK/UK-tool ``dc_replace``/``replace`` call that rewrites a ``path``, and the
narrow path-to-string/JSON projection sinks.  Reconstruction sites are
classified separately from constructors and retain a typed replacement
classification when the dataclass operation preserves the source root and
sparse ordinals; an explicit ``root=None`` or ``ordinals=None`` would be a
forbidden derived rebuild.  Projection sites are explicitly non-authoritative,
with typed path/root/ordinal JSON projections distinguished from path-only
diagnostic strings.  Site ids remain static-audit discriminators only and are
not legal identities.

Evidence and gates:

- catalog expanded from 51 constructors to 106 sites (51 constructors, 45
  address replacements, 10 projections);
- negative replacement witness rejects explicit compartment-root clearing;
- production inventory asserts at least one replacement seam and zero
  forbidden derived rebuilds;
- inventory script ``--check`` and targeted Ruff/Ty clean.

This is partial closure of UK-TOT-001/019/021/024/025/026: path comparisons
and any carrier not represented by a direct constructor, dataclass path
replacement, or narrow projection sink remain subject to the next inventory
pass.

### v306 UK appropriate-place definition-entry grammar and structured carrier (2026-08-11)

The canonical UK appropriate-place definition parser now accepts the ordinary
formula punctuation variant ``at the appropriate place, insert—``.  The parser
still owns only the typed definition term/body marker; it does not infer a
position from source prose.  The existing replay carrier now has a structured
child-list lane: when the target carries the grafter's source-marked Definition
list, replay consumes only typed ``definition_term`` attributes, proves exactly
one local alphabetical boundary, and inserts one new definition paragraph with
owned carrier metadata.  Flat definition text remains supported by the prior
bounded helper.  Missing markers, duplicate terms, empty/ambiguous boundaries,
and generic appropriate-place/list shapes remain conserved residuals.

Evidence and gates:

- comma-formula parser and typed-marker lowering witness;
- structured child-list replay positive plus unmarked/ambiguous preservation
  coverage from the existing replay tests;
- archive-backed ``ukpga/2020/1`` effect
  ``key-18f0789c3464299109b8a58d01edacee`` (``uksi/2024/164`` reg. 2(4)(b))
  compile → replay witness: ``Windsor Framework`` lands between ``rights
  agreement`` and ``withdrawal agreement`` with the nonblocking
  ``uk_replay_appropriate_place_definition_entry_insert_resolved`` finding;
- ``tests/test_uk_schedule_compile.py``: 1,482 passed; focused appropriate-place
  claim/source-adjudication/effect-tooling set: 69 passed; real-corpus witness;
  targeted Ruff/Ty and diff checks clean.

This closes only the source-complete structured Definition-list subfamily of
UK-TOT-027.  It does not promote generic appropriate-place claims, infer
editorial ordering for unmarked/ambiguous lists, or remove the manual frontier.

### v307 UK duplicate-ordinal text-patch accounting (2026-08-11)

The UK replay text-action side channel previously keyed per-target patch
history and recovery evidence with ``str(LegalAddress)``.  That display form
retains a compartment root but omits sparse duplicate-occurrence ordinals, so
a patch against the first same-labelled section could be reported as a prior
preimage chain for the second occurrence.  The side channel now uses the core
``legal_address_identity_token`` carrier everywhere it records or reads target
history, and recovery evidence carries the same identity-bearing token.

Evidence and gates:

- production ``UKReplayExecutor`` duplicate body-section text witness proves
  occurrence 2 reports zero prior occurrence-1 patches and remains unchanged;
- existing same-target preimage-drift and numeric-list recovery witnesses
  retain their prior diagnostics;
- replay-adjudication module: 416 passed; duplicate physical snapshot controls:
  2 passed; targeted Ruff/Ty clean.

This closes one duplicate-ordinal text-accounting seam under UK-TOT-019/021/026.
The broader LegalAddress constructor/projection inventory and remaining
manual/source frontiers remain open.

### v308 UK duplicate-ordinal text-patch ordering (2026-08-11)

The UK same-target text-patch preimage-chain ordering helper still grouped
operations with ``str(LegalAddress)`` after the replay side-channel history
had been made ordinal-aware.  Two distinct duplicate-labelled targets could
therefore share one dependency graph: exact chains on both targets were
reported as ambiguous and left in source order.  Ordering now keys the graph
with the core ``legal_address_identity_token``, preserving sparse occurrence
ordinals while keeping ordinary display-compatible keys unchanged.

Evidence and gates:

- production ordering witness with two duplicate section/subsection targets,
  each carrying a unique exact chain; both chains order independently and no
  cross-target ambiguity finding is emitted;
- ``tests/test_uk_schedule_compile.py``: 1,483 passed;
  ``tests/test_uk_replay_adjudications.py``: 416 passed;
- targeted Ruff/Ty and diff checks clean.

This closes a second duplicate-ordinal text-accounting seam under
UK-TOT-019/021/026.  It does not change source precedence, grant replay
authority to a display/projection key, or resolve any manual/source frontier.

### v309 UK repealed-prefix occurrence and compartment identity (2026-08-11)

The replay skip guard for work beneath an already repealed target stored
prefixes as display strings.  Because the display form omits sparse duplicate
ordinals, a repeal of one same-labelled occurrence could suppress later work
for another occurrence; string prefixes also provided no typed compartment
check.  Replay now retains `LegalAddress` prefixes and uses the core
`has_prefix` relation, which compares the root, path, facet, and every ordinal
coordinate in the surviving prefix.  Failed/no-op repeals are still not
recorded by the existing landed-write gate.

Evidence and gates:

- production-path schedule repeal → later schedule-list insert regression
  remains conserved as `uk_replay_repealed_target_gap`;
- duplicate occurrence/compartment witness proves only the matching typed
  prefix is considered repealed;
- targeted Ruff/Ty clean; full replay-adjudication and schedule shards are
  the remaining post-commit gate.

This closes one legal-state/recovery identity seam under UK-TOT-019/020/021/
026.  It does not reinterpret source labels, widen repeal scope, or turn
display strings into legal identity.

### v310 UK replay-preparation dependency identity (2026-08-11)

Two replay-preparation dependency lanes still compared only path tuples:
renumber-before-insert edges could cross a body/supplements root or duplicate
occurrence, and same-source ordinal text-patch overlap analysis could borrow a
broader patch from a same-labelled sibling.  Both lanes now use the typed
`LegalAddress` prefix relation/root and sparse ordinal coordinates.  The
operation ordering graph therefore remains conservative when identity is not
proved and no longer invents cross-target dependencies.

Evidence and gates:

- production preparation witnesses for matching, other-ordinal, and
  other-root renumber/insert targets;
- duplicate-target same-source text overlap witness: only the correct
  occurrence is classified as overlapping;
- targeted replay-preparation tests: 3 passed; Ruff/Ty clean; full UK replay
  and schedule shards remain the post-commit gate.

This closes one source→legal-state ordering identity seam under
UK-TOT-019/021/026.  It does not alter source order, invent precedence, or
authorize any previously withheld operation.

### v311 UK target-recovery identity fallback (2026-08-11)

The recursive-descent and source-parent substitution recovery diagnostics had
an identity-losing last-resort fallback: when the indexed path renderer could
not produce a selected-node address, they used ``str(target)``.  That erased
sparse duplicate ordinals from the evidence even though the typed source
target carried them.  Both fallbacks now use the core identity token, keeping
root and ordinal witnesses visible without changing lookup or replay
authority.

Evidence and gates:

- production-shaped source-parent recovery with the indexed renderer forced
  unavailable retains ``@supplements …[ordinals:0=1]`` in the recovery row;
- existing unique source-parent recovery witness remains green;
- targeted Ruff/Ty clean; full replay-adjudication and schedule shards are
  the post-commit gate.

This closes one evidence-plane target-recovery projection seam under
UK-TOT-020/026.  It does not broaden recursive descent or make a diagnostic
fallback a resolver.

### v312 UK repeal-table broad-container identity carrier (2026-08-11)

The UK repeal-table broad-container lane previously reduced the source-matched
ancestor to ``str(LegalAddress)`` before deciding whether a feed target was an
authorized descendant.  That display form omits sparse duplicate-occurrence
ordinals, so a source row for one same-labelled occurrence could authorize a
structural repeal for another.  The source-table helper now carries the
matched ancestor as a typed ``LegalAddress`` (while retaining the rendered
string only as a diagnostic witness), and lowering admits the feed descendant
only through ``LegalAddress.has_prefix``.  Root, path, facet, and prefix
ordinal identity therefore remain part of the authority check; missing typed
carriers remain unresolved rather than falling back to the display string.

Evidence and gates:

- typed source-ancestor carrier regression preserves an explicit ``body`` root
  and sparse prefix ordinal;
- broad-container predicate regressions reject a different compartment and an
  unqualified container versus a duplicate occurrence;
- archive-shaped broad schedule repeal compile witness remains source-backed
  and keeps the legacy display diagnostic ``@supplements schedule:12``;
- focused table/address set: 26 passed; UK replay-adjudication shard: 420
  passed; UK schedule-compile shard: 1,483 passed; targeted Ruff/Ty clean.

This closes one source-elaboration → legal-state target-identity seam under
UK-TOT-019/021/026.  It does not broaden table matching, infer a container
from raw text after the typed source matcher, or make the diagnostic string an
authority carrier.

### v313 UK definition-child insertion target carrier (2026-08-11)

The definition-child structural-sibling lowerer previously rebuilt its parent,
anchor, connector, and inserted-item addresses from ``section``/
``subsection`` strings in a dynamic source carrier.  That path could discard an
explicit body/supplements coordinate or sparse duplicate-parent ordinals after
the canonical target parser had already produced a typed address.  The compiler
now pairs this family with the parsed ``LegalAddress`` before lowering; the
lowerer retains the root and all surviving parent ordinals on every emitted
target and records identity-token witnesses in its observation.  A missing or
scope-mismatched typed target is a blocking, conserved carrier residual rather
than a path-only fallback.

Evidence and gates:

- production-shaped duplicate/root carrier witness proves an inserted item
  retains ``root="body"`` and parent ordinals ``0=2,1=3``;
- wrong-section target witness proves the canonical lowerer emits
  ``typed_target_carrier_scope_mismatch`` and no operation;
- existing body/regulation/subsection definition-child compile → replay
  witnesses remain green; focused definition-child set: 18 passed; targeted
  Ruff/Ty clean.

This closes one source → legal-state target-carrier seam under
UK-TOT-019/024/025.  It does not infer definition ownership from raw text,
transfer a leaf ordinal to a new child, or promote the serialized source
carrier strings to authority.

### v314 UK after-paragraph sibling target carrier (2026-08-12)

The UK ``after paragraph … insert`` source-parent family had three lowerers
(single-label, connector-sibling, and labelled-series) that reconstructed
anchors, punctuation targets, and inserted children from path-only carrier
strings.  The compiler now pairs each family with the canonical affected
``LegalAddress`` before lowering.  Derived parent/anchor/payload addresses
inherit the selected root and surviving parent ordinals; a broad metadata
target may extend only along the source-proved parent prefix.  Serialized
carrier addresses remain validation/display witnesses, never authority.  A
missing, special/facet-mismatched, or scope-mismatched typed target is a
blocking conserved residual.

The body-root compatibility check accepts an omitted root only as the
rootless display form of the explicit body compartment; supplements and other
roots must match exactly.  Newly inserted children intentionally receive no
invented leaf ordinal while retaining all surviving ancestor coordinates.

Evidence and gates:

- production single-label duplicate/root witness retains ``root="body"`` and
  parent ordinals while deriving a new paragraph target;
- wrong-section target witness emits
  ``typed_target_carrier_scope_mismatch`` and no operation;
- existing body and schedule labelled-series, connector, full-stop, metadata
  child, and replay witnesses remain green;
- focused after-paragraph family: 24 passed; full schedule compiler: 1,487
  passed; replay/adjudication shard: 420 passed; targeted Ruff/Ty and diff
  checks clean.

This closes one source-parent → legal-state target-carrier seam under
UK-TOT-019/024/025.  It does not infer a target from raw prose, widen a
schedule/body compartment, or transfer a leaf ordinal to an inserted child.

### v315 UK definition-child structural substitution target carrier (2026-08-12)

The source-owned definition-child structural substitution lowerer previously
rebuilt the replaced child from ``section``/``subsection``/``child_label``
strings even after the compiler had a canonical affected target.  The lowerer
now receives that typed target, proves that the source parent is an exact
prefix or a source-proved extension of the target, and extends it with the
typed child label while retaining the selected root and surviving parent
ordinals.  A missing, special/facet-mismatched, or wrong-parent target emits a
blocking ``typed_target_carrier_*`` residual; no path-only child replacement
is admitted.

Evidence and gates:

- production-shaped structural substitution witness retains explicit body
  root and duplicate parent ordinals on the replacement target while leaving
  the new child without an invented leaf ordinal;
- wrong-section production-path witness emits
  ``typed_target_carrier_scope_mismatch`` and no replacement operation;
- existing structural substitution/replay and malformed-carrier witnesses
  remain conserved; combined definition/after-paragraph focused set: 32
  passed; targeted Ruff/Ty and diff checks clean.

This closes one definition-entry source → legal-state target reduction under
UK-TOT-019/024/025.  It does not infer definition ownership from raw text,
transfer a leaf ordinal, or widen a replacement to the containing subsection.

### v316 UK definition-child range substitution target carrier (2026-08-12)

The same-label definition-child range substitution lowerer previously reparsed
its carrier ``target_ref`` and used that rootless address for every bounded
text patch.  The compiler now pairs the range carrier with the canonical
affected ``LegalAddress``.  The serialized target reference remains a
consistency witness (body-root omission is accepted only as the display form
of an explicit body root); path or compartment disagreement, and missing
typed targets, are blocking conserved residuals.  All range patches therefore
retain the selected root and sparse parent ordinals without changing the
bounded-child selector semantics.

Evidence and gates:

- production-shaped three-child range witness preserves explicit body root and
  parent ordinals on every text-patch target;
- wrong-section target witness emits
  ``typed_target_carrier_scope_mismatch`` and no patch operations;
- existing range substitution, malformed-carrier, and structured replay
  witnesses remain green; focused range family: 9 passed; full schedule
  compiler: 1,491 passed; replay/adjudication shard: 420 passed; targeted
  Ruff/Ty and diff checks clean.

This closes one definition-entry range source → evidence/legal-state carrier
under UK-TOT-019/024/025.  It does not widen child selectors, infer a range
from raw prose, or let a display target authorize replay.

### v317 UK cross-heading structural target carrier (2026-08-12)

The cross-heading structural insert tail previously re-parsed the preprocessed
target reference while selecting the section/article anchor.  That late parse
could lose an explicit compartment or sparse duplicate-occurrence coordinate,
and a carrier loss could fall through to the ordinary insert lowerer and still
mutate a guessed target.  Target preprocessing now carries a complete typed
``LegalAddress`` tuple through the compiler.  The cross-heading tail consumes
that tuple; source target strings remain bounded display/evidence witnesses.
Fee-target refinement also consumes the same typed list rather than reparsing
the strings.  A missing or cardinality-mismatched carrier emits a blocking
``uk_effect_crossheading_typed_target_carrier_{missing|mismatch}`` residual and
the effect stops before generic per-target lowering can smuggle the payload
into replay.

Evidence and gates:

- production-shaped cross-heading witness retains ``root="supplements"`` and
  a sparse duplicate schedule ordinal on the emitted target;
- production-path carrier-loss witness emits a blocking carrier residual and
  zero operations (the previous generic fallback is unreachable);
- existing cross-heading compiler family: 25 passed; targeted Ruff/Ty clean.

This closes one target-prelude → cross-heading legal-state identity seam under
UK-TOT-019/024/025.  It does not infer a heading anchor from live tree order,
broaden a target list, or turn a serialized reference into replay authority.

### v318 UK appropriate-place table-row target carrier (2026-08-12)

The authored appropriate-place table-row claim previously rebuilt its replay
target from ``target_list_eid`` (a display/source witness).  That lost explicit
body/supplements selection, parent path context, and sparse duplicate-occurrence
ordinals before the claim crossed into legal state.  Claims now carry a
lossless typed ``target_address`` (path, root, ordinals); persisted rows decode
and round-trip it.  The validator proves the terminal typed coordinate matches
the legacy eid witness and rejects missing, special, wrong-scope, or
wrong-compartment carriers.  The gate independently withholds a bypassed or
stale claim, and table-row operations use the typed address verbatim.

The two checked-in table-row claims were upgraded with explicit body carriers;
old rows remain conserved as a named target-carrier residual rather than
silently widening to a rootless section.

Evidence and gates:

- realized s.276 production-shaped claim preserves explicit ``body`` root;
- schedule-root, parent-path, and duplicate-ordinal witnesses retain the full
  typed coordinate;
- missing-carrier and eid/scope-mismatch production gate witnesses block with
  named diagnostics; 58 focused claim/realization/replay tests pass; targeted
  Ruff/Ty and diff checks are clean.

This closes one manual-claim evidence → legal-state carrier seam under
UK-TOT-019/024/026.  It does not infer the editorial appropriate-place slot,
turn ``target_list_eid`` into authority, or broaden a table-row selector.

### v319 UK trailing replacement-repeal target carrier (2026-08-12)

The UK replacement-tail lowerer previously reparsed each source-generated
trailing repeal reference after the canonical target waist.  That path could
drop an explicit supplements/body compartment or the selected parent
duplicate-occurrence frame, and a missing carrier could still fall through to
ordinary path-based lowering.  Target preparation now binds every trailing
repeal display reference to the unique shared parent path/root frame owned by
the canonical affected target.  The emitted repeal operation consumes that
typed address directly; serialized refs remain bounded expansion witnesses.

If no unique frame is available, or the canonical carrier is missing, the
combined replace-plus-tail effect emits a blocking
``uk_effect_trailing_repeal_typed_target_carrier_{missing|mismatch}`` residual
and emits no operations.  Body-root omission remains compatible only with the
explicit body compartment; no other root is inferred from a path-only tail.

Evidence and gates:

- source-parent substitution-range production witness preserves
  ``root="supplements"`` and parent ``ordinals=((0, 2),)`` on the replacement
  and all three trailing repeals;
- a production-path carrier-loss witness emits the blocking missing-carrier
  residual and zero operations;
- focused source-parent/tail set: 4 passed; full UK schedule compiler: 1,495
  passed; UK replay/adjudication shard: 420 passed; targeted Ruff/Ty and diff
  checks clean.

This closes one source-elaboration → legal-state tail target-identity seam
under UK-TOT-019/024/025.  It does not expand a sibling range, infer a tail
from live order, or let a display reference authorize replay.

### v320 UK address-inventory identity ratchet (2026-08-12)

The W0B ``LegalAddress`` inventory ratchet previously keyed sites by a
file-global constructor/replacement/projection ordinal.  Adding a legitimate
typed carrier before an existing site therefore shifted unrelated ids and
could make the ratchet report a false reclassification.  Site ids now use the
normalized AST shape plus owning function and site kind, with an occurrence
counter only for identical duplicate expressions in one owner.  The catalog is
versioned to ``lawvm.uk_legal_address_inventory.v3`` and regenerated at 113
sites (constructors, typed replacements, and non-authoritative projections).

The inventory remains an audit projection, not a legal identity or replay
permit.  Direct constructors, path replacements, and narrow path/JSON
projections remain classified before the replay waist; unknown roots,
root/ordinal loss, and new dynamic seams remain visible for review.  A
production-shaped insertion-stability test proves that unrelated constructor
insertion preserves existing site ids, while the catalog schema check prevents
an unreviewed v2 baseline from silently passing.

Evidence and gates:

- ``tests/test_uk_address_inventory.py``: seven tests, including the
  insertion-stability witness and zero forbidden derived rebuilds;
- regenerated ``notes/UK_LEGAL_ADDRESS_INVENTORY.json`` v3 catalog and
  ``scripts/inventory_uk_legal_addresses.py --check``;
- structural-comparison/source-state/review/address-inventory foundation
  tests and targeted Ruff/Ty/diff checks are the checkpoint gate.

This closes the inventory identity defect under UK-TOT-001 only.  It does not
claim that every arbitrary mapping/string carrier is a typed address, close the
remaining non-structural carrier audit, or grant any inventory observation
replay authority.

### v321 UK source-first causal baseline manifest (2026-08-12)

The first small collision-total source-first comparison run is now emitted by
``scripts/uk_source_first_causal_baseline.py``.  The producer drives the real
``structural-review`` v2 path, records one complete
``UKDivergenceAccount`` per requested statute, and writes a content-addressed
run manifest containing the replay lane, exact comparison profile, archive
resource witness, source/effect/account roots, rooted conservation partition,
and every terminal row.  It does not compute or persist an EID similarity
score, and it never treats the keeper text as replay authority.

Canary witness (commit ``33756232a``; command run under a 4 GiB systemd scope):
``ukpga/1978/30`` produced 794 accounted rooted rows (574 replay universe,
351 keeper universe; 220 only-keeper, 443 replay-only, 98 text-diff, 33 same;
zero collision/duplicate/partition violations), account root
``b457a90d29c248510fcede8fdfc29bfa36b9a2a52a383126aa557493ba94a76d``, and
effect-account root
``5f02f1bc662d64c9de669d0e047c366854ef6d786c990e32ae3f8fe1a09857be``.  The
manifest root is
``sha256:6780e120b62d41e68feaaf901b821d5d8be7be46d98537d417c48d6cc59a32db``.
The run is correctly **not assurance-eligible**: no exact legal-state
coordinate was supplied and application/purpose/expiry effect owners remain
incomplete.  Those blockers are retained as typed terminals rather than
silently selecting a current date or declaring the diagnostic a clean result.

This closes the first W3 measurement-instrument deliverable only.  It does
not claim Wave 3 exact-coordinate assurance or close the remaining temporal /
extent owner frontier.

### v322 UK explicit whole-law fixed-term expiry owner (2026-08-12)

The UK temporal seam now owns one conservative fixed-term family: a sentence
that names ``this Act``/``Order``/``instrument``/``regulation`` and places one
valid calendar date after ``remain/continue in force until``, ``ceases to have
effect at the end of``, or the equivalent explicit marker emits a typed
``StatuteValidityBound``.  The provision-state overlay is jurisdiction-scoped
to ``uk`` and applies the inclusive source date / exclusive next-day cutoff;
the live date remains selected and the next day is ``expired`` with a bound
proof and source witness.

Scoped clauses, durations, event-relative dates, bare ``expires on`` forms,
invalid dates, and conflicting same-effective bounds remain conserved typed
diagnostics.  They block a live UK answer as ``expiry_unverified`` when they
would govern, rather than receiving guessed arithmetic, scope, or precedence.
The FI fixed-term extractor remains the non-UK implementation; the UK branch
does not alter other jurisdiction semantics.

Evidence and gates:

- ``tests/test_uk_fixed_term_expiry.py``: explicit-date extraction, residual
  diagnostics, conflict/extension selection, exact cutoff, non-UK isolation,
  and production provision-state blocking witnesses (11 passed);
- ``tests/test_uk_assumptions.py`` now records the narrow owner and remaining
  grammar frontier; the UK believed-spec catalog contains
  ``uk_fixed_term_expiry.explicit_date_v1``;
- targeted Ruff/Ty, catalog, CI-shard, and UK fixed-term seam tests are clean;
  the post-commit affected gate passed release hygiene, tools (857 passed,
  5 skipped, 2 expected passes), and the full UK shard (5,865 passed,
  3 skipped) under a 16 GiB systemd scope.

This closes the explicit-date whole-law temporal slice under UK-TOT-019/026.
It does not claim duration arithmetic, event resolution, scoped-law expiry,
bare-date inclusivity, or full-corpus temporal closure.

### v323 UK source-carried address identity tokens (2026-08-12)

Several UK source-parent and definition-child carriers still serialized a
typed ``LegalAddress`` with ``str(address)``.  That display form preserves a
compartment marker but drops sparse duplicate-occurrence ordinals.  A carrier
could therefore appear to name the right path while losing the exact source
node before lowering.  Those producers now emit the shared
``legal_address_identity_token``; the token remains an evidence/display
projection and is never a replay permit.  The lowerer accepts the legacy
path-only form for compatibility, but requires root and ordinal equality when
the canonical target carries either frame, otherwise it emits the blocking
``typed_*_target_scope_mismatch`` residual and no operation.

The token parser validates ordered positive ordinal pairs and preserves the
selected root through a round trip.  The W0B inventory now records all UK/UK
tool identity-token projection calls separately from path-only strings (184
sites: 57 constructors, 45 replacements, 82 projections), so future use of a
lossy display projection is visible to the ratchet.

Evidence and gates:

- typed identity-token round-trip and malformed-token negatives;
- full ``compile_effect_to_ir_ops`` guard-liveness witness proving a
  path-only connector anchor cannot target an ordinal-selected duplicate;
- source-parent/definition-child producers switched to the lossless token;
- focused address/source connector set: 17 passed; inventory ``--check``
  clean; targeted Ruff/Ty and diff checks pending at commit.

This closes one source-carrier identity seam under UK-TOT-001/019/024/025.
Other path-formatted source references (including families that construct
fresh addresses from prose labels) remain in the inventory and are not
silently promoted by this change.

### v324 UK inserted-subsection child-range typed target frame (2026-08-12)

The source-carried inserted-subsection child-range lowerer previously decoded
each replacement and trailing-repeal target from a path-formatted display
string after the canonical affected target had already crossed the typed
target waist.  That allowed a forged compartment or sparse occurrence frame to
reroute a child operation, and allowed a path-only string to erase the
canonical parent occurrence selector.  The source producer now derives every
child and trailing target token from the canonical parent ``LegalAddress``;
the token preserves its root and ancestor ordinals.  The lowerer receives the
canonical affected target, proves the carrier's section/subsection/nested
subsection frame and each payload/trailing label, and rejects any root/path/
ordinal disagreement before emitting an operation.  Trailing labels are a
required source-owned carrier field rather than being recovered from a display
path.

Evidence and gates:

- production-shaped range replacement/repeal witness preserves an explicit
  body root and sparse duplicate-parent ordinals on both operations;
- production-path forged ``annex`` root and forged parent ordinal witnesses
  emit the blocking ``typed_payload_target_scope_mismatch`` residual and zero
  operations;
- legacy rootless output remains byte-compatible for ordinary addresses;
- inserted-subsection child-range family: 10 passed; targeted Ruff/Ty and
  ``git diff --check`` clean.

This closes one source-elaboration → legal-state child-range identity seam
under UK-TOT-001/019/024/025.  It does not infer an inserted subsection from
raw prose, recover trailing labels from lossy paths, or promote a serialized
target token to replay authority.

### v325 UK schedule selector identity projections (2026-08-12)

The schedule-list and schedule-special lowerers still rendered typed target
addresses with ``str(target)`` in selector/provenance mappings.  Ordinary
addresses were byte-compatible, but a duplicate schedule/section occurrence
could lose its sparse ordinal frame as the source evidence crossed into the
lowering sidecar.  The schedule selector and schedule lowerer families now use
the shared ``legal_address_identity_token`` for every target projection.  The
change is evidence-only: replay continues to consume the typed operation
target, and no serialized selector string grants mutation authority.

Evidence and gates:

- words-before-table production lowerer preserves an explicit supplements root
  and parent ordinal in its provenance target projection;
- connector-preceding-child selector preserves an explicit body root and
  ordinal in its typed target projection;
- ordinary rootless selector output remains byte-compatible;
- schedule compiler plus sibling-deferral tests: 1,503 passed; targeted
  Ruff/Ty and ``git diff --check`` clean.

This closes one evidence/projection identity seam under UK-TOT-001/019/024/025.
It does not use selector text to resolve a live target or infer a schedule
occurrence from source prose.

### v326 UK secondary source-evidence identity projections (2026-08-12)

The remaining UK source elaboration and payload-normalization helpers carried
typed target evidence through ``str(LegalAddress)`` projections.  Those
details are not replay permits, but they are part of the causal account and
could erase a duplicate-label occurrence or compartment root before a finding
was persisted.  Payload identity diagnostics, definition-fragment and
fragment-context observations, source payload/sibling/table carriers, and
source-text reclassification details now use the shared
``legal_address_identity_token``.  Optional refined targets retain their
explicit empty representation when no refinement exists; ordinary rootless
addresses remain byte-compatible.

Evidence and gates:

- production-shaped pseudo-definition source observation preserves the full
  original and refined root/ordinal identity tokens;
- payload identity, address metadata, source-fragment, and foreign-source-id
  regressions: 40 passed;
- full UK schedule compiler: 1,499 passed; replay/adjudication plus action
  family shard: 434 passed; targeted Ruff/Ty and ``git diff --check`` clean.

This closes the audited secondary source-evidence projection tranche under
UK-TOT-001/019/024/025.  It does not reinterpret source text, widen a target,
or turn an evidence token into replay authority; remaining path-only tooling
and projection sites stay visible in the inventory for later classification.

### v327 UK keeper/state commensurability separation (2026-08-12)

The legal-state comparison waist previously required the replay and keeper
coordinates to have byte-identical ``UKKeeperManifestation`` carriers.  That
made locator, digest, source-status, and original/latest-revised metadata act
as legal-state dimensions even though they are independent evidence-plane
facts; a normal replay-versus-keeper comparison could therefore never be
commensurate.  Coordinate comparison now uses semantic dimension status/value
and the typed effect checkpoint, records matched dimensions, and exposes a
derived ``comparable`` flag plus blocking finding ids.  Keeper manifestation
identity remains descriptive, while any outstanding unapplied effect is a
named blocking residual.

The structural-review PIT loader now reads the keeper manifestation's own
typed PIT date and requires it to agree with the legal-state ``legal_as_of``
dimension.  Missing, invalid, or mismatched keeper dates block the comparison
instead of silently reusing the replay date.

Evidence and gates:

- independent evidence refs and different keeper locator/digest/kind remain
  exactly commensurate when legal-state values match;
- outstanding unapplied keeper effects emit the typed blocking finding;
- keeper PIT date mismatch is rejected by the production structural-review
  helper;
- coordinate, structural-review, and rooted-comparison tests: 40 passed,
  4 skipped; targeted Ruff/Ty clean;
- committed as ``a3177ba7a``.

This closes a W2 comparison-accounting seam only.  It does not make keeper
text authoritative, resolve unknown legal dimensions, or promote manifestation
metadata into replay state.

### v328 UK lowering evidence target identity (2026-08-12)

Several canonical UK lowering observations and payload rejections still
rendered typed targets with ``str(LegalAddress)``.  That display form omits
sparse duplicate-occurrence ordinals, so a valid source/effect observation
could lose the exact occurrence while crossing the lowering evidence waist.
The substituted-series, single-target, payload-gate, and chained-anchor
families now use ``legal_address_identity_token`` for typed target and anchor
projections.  Rootless output remains byte-compatible; rooted/ordinal output
retains the full physical identity.  These fields remain evidence only and do
not authorize replay or target recovery.

Evidence and gates:

- rooted/ordinal substituted-tail production-shaped lowering observation
  preserves target identity;
- effect lowering, payload rejection, address metadata, and promotion tests:
  78 passed;
- targeted Ruff/Ty and diff checks clean;
- committed as ``4721cbaeb``.

This is an additive W0B projection closure under UK-TOT-001/019/024/025.  The
remaining path-only diagnostic/projection sites stay catalogued and are not
silently treated as replay targets.

### v329 UK target-prelude resolution identity (2026-08-12)

The central UK target-prelude gate still projected typed metadata/refined
targets through the display string, including ``TargetResolutionCoverage``
candidate/selected fields.  Rooted or duplicate-label targets could therefore
lose their compartment or sparse occurrence witness in the causal lowering
record even though the live operation retained it.  All target-prelude
observations and target-resolution projections now use the shared lossless
identity token; raw ``t_str`` remains the source citation where it is the
authoritative surface witness.

Evidence and gates:

- production-shaped numbered schedule-entry refinement preserves supplements
  root and parent ordinals in both original and refined target evidence;
- address metadata plus schedule compiler: 1,543 passed; targeted Ruff/Ty
  clean;
- committed as ``80783e77d``.

This closes the target-prelude portion of the W0B evidence inventory.  It does
not use a projection token as a resolver input or widen any source target.

### v330 UK address inventory identity-token ratchet (2026-08-12)

The W0B catalog was regenerated after the lowering and target-prelude waves so
the static audit records every new lossless identity-token projection rather
than silently treating it as an unreviewed omission.  The catalog now contains
299 sites: 46 typed coordinate replacements, 193 projection sites, 31 reviewed
dynamic source witnesses, 28 intentional rootless source witnesses, and one
primary parser constructor.  There are no forbidden derived rebuilds.  The
inventory check and its CI ratchet pass under the repository's ``uv`` runtime;
the generated site ids are intentionally tied to that parser/runtime and must
be refreshed through the script when a constructor/projection changes.

Evidence and gates:

- ``scripts/inventory_uk_legal_addresses.py --check`` clean;
- ``tests/test_uk_address_inventory.py``: 7 passed;
- committed as ``40bd38159``.

This is static evidence-plane accounting only.  The catalog does not authorize
any address, operation, or recovery rule.

### v331 UK replay/evidence identity closure (2026-08-12)

The replay target lookup and recovery evidence lane still rendered several
typed addresses through ``str(LegalAddress)``.  That display form omits sparse
duplicate-occurrence ordinals, allowing recursive-descent witnesses,
root-shape diagnostics, resolved parent evidence, cross-heading identity
crosswalks, and amendment-program fragments to collapse distinct occurrences.
Those projections now use ``legal_address_identity_token``.  The token is
evidence-only: it does not broaden lookup, select a candidate, or grant replay
authority; malformed raw witnesses remain separately typed.

Evidence and gates:

- ordinal-bearing heading-facet lowering emits the lossless target token in a
  production-shaped observation;
- recursive-descent and heading-facet replay tests passed, plus the affected
  UK replay/lowering suites;
- targeted Ruff/Ty and inventory checks are clean; the inventory now records
  313 sites under the project runtime;
- committed as ``pending``.

This closes the replay/evidence projection portion of the W0B identity
inventory.  Remaining ``str(LegalAddress)`` sites are separately triaged as
source witnesses, semantic string inputs, or later projection families.

### v332 UK secondary lowering identity projections (2026-08-12)

The payload-normalization, text-fragment, metadata-renumber, and heading-facet
lowerers still projected typed targets with ``str(LegalAddress)``.  Those
observations and target-resolution records are evidence-plane inputs to the
causal account; the display form omits sparse duplicate-occurrence ordinals
and could collapse two source-bearing occurrences before persistence.  The
family now uses ``legal_address_identity_token`` for typed target,
source/destination, refined-target, and structural-heading projections.
Legacy rootless output remains byte-compatible, and the token remains
non-authoritative: replay still consumes the typed operation target only.

Evidence and gates:

- payload normalization, text-fragment, metadata-renumber, and heading-facet
  projections preserve rooted/ordinal typed identity;
- combined UK schedule compiler, replay/adjudication, and heading-facet suite:
  1,939 passed;
- targeted Ruff/Ty and inventory checks are clean; the catalog now records
  333 sites under the project runtime;
- committed as ``pending``.

This closes another W0B lowering-evidence projection family.  Remaining
table-selector, table-lowering, text-rewrite, and source-witness string uses
stay separately triaged; semantic string predicates are not mechanically
replaced with identity tokens.

### v333 UK table evidence identity projections (2026-08-12)

The table-source, table-lowering, and table-selector families still serialized
typed targets through ``str(LegalAddress)`` in selector payloads,
source-table observations, target-resolution details, and table-carrier
recovery witnesses.  That display form omits sparse occurrence ordinals and
could collapse duplicate table-bearing provisions in the causal evidence
account.  All typed target/parent projections in those families now use
``legal_address_identity_token``.  The seven raw string uses that remain in
table selectors are semantic table-name prefilters and remain explicitly
non-authoritative surface predicates.

Evidence and gates:

- production-shaped body-root/ordinal table selector preserves the full
  ``@body …[ordinals:…]`` identity token;
- table-heavy schedule, replay/adjudication, and effect-tooling suites pass;
- targeted Ruff/Ty and inventory checks are clean; the catalog now records
  455 sites under the project runtime;
- committed as ``pending``.

This closes the table evidence/projection tranche under W0B.  Text-rewrite
fragment projections and other explicitly source-witness strings remain
separately triaged; no serialized table selector grants replay authority.

### v334 UK text-rewrite evidence identity projections (2026-08-12)

The canonical UK text-rewrite fragment family carried more than one hundred
typed target observations through ``str(LegalAddress)``.  These records cross
the lowering/evidence waist and include bounded selector, parser-family,
source-context, and residual details; the display form omitted sparse
duplicate-occurrence ordinals.  Every typed target projection in the family
now uses ``legal_address_identity_token``.  No source prose predicate or
replay target resolution changed, and ordinary rootless output remains
byte-compatible.

Evidence and gates:

- all 106 text-rewrite target projections retain rooted/ordinal identity;
- UK schedule compiler and replay/adjudication suite: 1,920 passed;
- targeted Ruff/Ty and inventory checks are clean; the catalog now records
  561 sites under the project runtime;
- committed as ``pending``.

This closes the text-rewrite lowering evidence tranche under W0B.  Remaining
identity strings are explicitly triaged as source witnesses, semantic
prefilters, or non-UK projections; they are not silently promoted to replay
authority.

### v335 UK replay-lineage and attribution identity projections (2026-08-12)

Replay renumber diagnostics, replacement recovery witnesses, schedule-root
normalization, replay preparation rejects, nonstructural applicability rows,
range-to-container lowering records, and effect-witness attribution still had
typed addresses crossing an evidence boundary through ``str(LegalAddress)``.
Rootless output remains byte-compatible, but duplicate occurrences could lose
their sparse ordinal identity.  These projections now use the shared
``legal_address_identity_token`` (or the replay record's equivalent typed
helper), including renumber destinations and recovery parent/target witnesses.
No token is fed back into lookup or used as replay authority.

Evidence and gates:

- ordinal-bearing renumber gaps preserve the destination token in a production
  replay adjudication;
- effect-witness attribution preserves rooted/ordinal target identity;
- replay, migration, descendant-renumber, effect-witness, schedule, and
  effect-tooling subsets pass (focused replay/migration: 457 passed);
- targeted Ruff/Ty and inventory checks are clean; the catalog now records
  571 sites under the project runtime;
- committed as ``pending``.

This closes the remaining replay-lineage and attribution projection family in
the W0B identity inventory.  Raw source witnesses and semantic table-name
prefilters remain intentionally separate and non-authoritative.

### v336 UK modern source-first causal baseline ratchet (2026-08-12)

The source-first causal baseline was regenerated after the W0B identity and
replay-lineage checkpoints against the clean ``99fd2bb3f`` tree.  The run uses
the production structural-review v2 seam, the source-text-only regime, and an
exact comparison profile; it does not backfill metadata, align to the keeper,
or select an implicit date/extent.  The archive resource is recorded by its
resolved path, byte size, and modification witness in the run manifest; the
46-MB JSON output remains an ignored local evidence artifact and is not
treated as a checked-in authority surface.

Modern canary witness (``ukpga/2020/17``; command run under a 16-GiB
systemd scope) produced 24,024 accounted rooted rows from a replay universe of
15,651 and keeper universe of 15,364: 8,660 only-replay, 8,373 only-keeper,
1,405 exact-profile text differences, and 5,586 same.  There are no duplicate
row keys, identity collisions, or conservation violations.  Every row is
terminally ``coordinate_noncommensurate`` because no exact legal-state
coordinate was supplied; the run is therefore correctly assurance-blocked by
``coordinate_noncommensurate``, ``effect_account_incomplete``, and
``effect_coordinate_incomplete``.  It must not be read as a replay/oracle
score or as evidence that the keeper is authoritative.

Run witnesses:

- run root ``sha256:ff779892ee7705b76195bcafa17f836b6e392334b3460e497f2d17f1e70c49e0``;
- divergence account root
  ``d69298b05bdeeb81972c527d89087695032b33ac5ca04f4230f32da0b3b0bafb``;
- effect-account root
  ``46a07145fd2c966c528a2832baeccf719d784df49ca5f66a67254fd346a58e59``;
- source manifestation ``https://www.legislation.gov.uk/ukpga/2020/17/data.xml``
  (structured XML, body digest
  ``9c2ef67992ea22cafc8c3a82384d723cac1767d9e03403c3f87f66ccf571ad``);
- source roots: body 5,310 structural/live nodes; supplements 6,986
  structural and 6,981 live nodes.

This closes the W3 modern measurement rerun and banks its conservation
partition.  It does not promote comparison rows to replay authority, close
the legal-state coordinate dimensions, or turn the s.379 table “appropriate
place” row into an automatic insertion; that source-insufficient item remains
the owned ``uk_manual_frontier_table_appropriate_place_candidate`` frontier.

### v337 UK source-action identity projections (2026-08-12)

Three source/lowering evidence producers still rendered typed target carriers
through ``str(LegalAddress)``: label-changing substitution prelude records,
lowered operation provenance notes, and unsupported metadata-renumber
rejections.  Those strings are evidence-plane projections, not resolver input,
but they omitted sparse duplicate-occurrence ordinals and could collapse two
source-bearing occurrences in a persisted causal record.  The producers now
use ``legal_address_identity_token`` while retaining the legacy byte shape for
ordinary rootless addresses.  No source predicate, target lookup, operation,
or replay mutation changed.

Evidence and gates:

- rooted/ordinal replacement-prelude and missing-action rejection witnesses
  preserve compartment and sparse occurrence identity;
- label-changing substitution and unsupported-renumber production regressions
  pass, with the UK address-metadata family at 21 passed;
- targeted Ruff/Ty and the 571-site inventory check are clean;
- committed with the source-action identity changes as ``324601f48``.

This closes one remaining W0B lowering/evidence projection family.  Raw source
references and semantic predicates remain separately owned; no serialized
identity token grants replay authority.

### v338 UK secondary target-witness identity projections (2026-08-12)

The remaining audited UK lowerer/recovery witnesses still rendered typed
addresses through the legacy display form in nested-renumber programs,
source-chain inserts, cross-heading inserts, schedule-note target models,
repeal-table ancestor recovery, metadata target filtering, duplicate-repeal
diagnostics, and the lineage-cycle probe.  Those fields are descriptive
evidence, but sparse duplicate occurrences could collapse before persistence.
They now use ``legal_address_identity_token``; ordinary rootless strings remain
byte-compatible and no token is fed to target selection or replay.

Evidence and gates:

- typed source/program, table-recovery, cross-heading, and lineage projections
  preserve roots and sparse ordinals;
- address/repeal witness family: 33 passed; schedule/source family: 86
  passed; replay renumber regressions: 17 passed;
- targeted Ruff/Ty, inventory, and diff checks are clean; the catalog now
  records 588 reviewed sites;
- committed with the implementation and catalog as ``e86ef9e53``.

This closes another W0B evidence projection family.  Source text, path
predicates, and compatibility display wrappers remain explicitly non-authoritative.

### v339 UK address-carrier inventory closure (2026-08-12)

The W0B address-carrier audit is now closed.  The inventory covers all 588
current UK address-bearing sites across constructors, typed replacement seams,
source/lowering/replay evidence projections, and compatibility displays.  Every
site has one explicit classification and review reason: typed identity-token
projection, typed address projection carrying root and ordinals, an intentional
source/display witness, or a primary parse constructor.  The ratchet reports
zero forbidden and zero unclassified sites.

The six path-only wrappers retained in the catalog are display-only helpers
(``uk_effect``, ``uk_effects``, compiled-effect defaults, replay geometry,
replay-table geometry, and the UK replay CLI); they do not construct legal
addresses, choose targets, authorize replay, or cross back into a semantic
waist.  Source-text witnesses and semantic prefilters remain separately
classified under the no-surface-authority and no-representation-regression
rules.  This closure therefore does not claim that every UK semantic family is
complete: the appropriate-place/table and other source-insufficient cases
remain owned manual frontiers, especially UK-TOT-027.

Evidence and gates:

- complete inventory check: 588 sites, zero forbidden, zero unclassified;
- address metadata/repeal witness family: 33 passed, one expected skip;
- schedule/source target family: 86 passed; replay renumber regressions: 17
  passed;
- targeted Ruff/Ty and diff checks clean;
- ledger status rows UK-TOT-001, 019–026, 028–030, and 037 reconciled to the
  closed inventory; UK-TOT-027 remains the explicit manual frontier;
- committed as ``83d0deec1`` (this documentation checkpoint).

This closes the inventory/audit tranche without granting any evidence
projection replay authority or converting path-only display helpers into legal
addresses.

### v340 UK nested schedule-list entry resolution (2026-08-12)

The enacted UK IR commonly stores schedule definition entries below a bounded
transparent wrapper (`crossheading`, `p1group`, or `pblock`).  The schedule-list
replay lane previously searched only direct schedule children (plus one legacy
direct `p1group` arm), so a source-owned unique anchor could be present in the
enacted tree yet remain a blocking `uk_replay_schedule_list_entry_anchor_unresolved`
residual.  The selector parser now preserves an explicit “after the italic
heading …” qualifier as typed evidence.  Replay walks only the named
transparent-wrapper family, records the physical parent and heading witness,
copy-on-write mutates that parent, and rejects ambiguous anchors or plural
replacements crossing wrapper parents.  Repeal and replacement use the same
physical-parent row carrier; no oracle text or broad descendant search is used.

The production witness is `ukpga/1978/30`, affecting effect
`key-7bb1ab797efc4c472ebf7489e0abf5d7` from `ukpga/2003/44`: the `Secretary of
State` insertion now lands inside the `Definitions` crossheading.  The same
replay resolves the `Local land charges register` and `Person` insertions (three
typed nested observations).  The source-first replay still leaves genuinely
absent/flat anchors (including later EU definition operations) blocking and
visible; the old direct/grouped and manual-frontier lanes are unchanged.

Evidence and gates:

- synthetic nested insert/repeal/replace positives and ambiguous/heading
  qualifier negatives;
- archive-backed compile → replay production witness with source-root cache
  eviction;
- `tests/test_uk_schedule_compile.py`: 1,507 passed;
- UK source-adjudication ownership suite: 366 passed;
- targeted Ruff and Ty clean;
- source-first `ukpga/1978/30` replay: 112 operations, three
  `uk_replay_schedule_list_entry_nested_anchor_resolved` observations, with
  remaining absent/flat anchors conserved as blocking residuals.

This closes the nested schedule-list target-resolution family without claiming
that flattened definition payloads or source-insufficient appropriate-place
claims are mechanically executable.

### v341 UK source-action frontier classification (2026-08-12)

The source-action recognizer intentionally rejects contextual mentions such as
“as if it were a repeal” when they are not complete amendment instructions.  In
the source-first `ukpga/1978/30` report, four such blocking rows nonetheless fell
through the manual-frontier classifier as `uk_manual_frontier_unclassified`.
That was an evidence-accounting defect, not a replay gap: the lowering record
already carried the typed rejection and no operation was emitted.

The classifier now gives the rejection a narrow, precedence-safe owner,
`uk_manual_frontier_parser_or_extraction_candidate`, after specific placement,
payload, and source-pathology branches.  The named candidate remains
non-authoritative; contextual prose cannot become an action, target, or
mutation without a future complete source production and validator.

Evidence and gates:

- synthetic unresolved-source-action production-path classifier witness and
  neighboring appropriate-place precedence controls;
- source-first `ukpga/1978/30`: four unclassified rows → four named parser
  candidates, zero operation/rejection-count changes, and four specific
  appropriate-place candidates retained;
- UK source-adjudication suite: 367 passed;
- UK frontier/effect-tooling suite: 285 passed;
- targeted Ruff and Ty clean.

This closes one total-accounting classification seam without promoting any
surface predicate or manual candidate into replay authority.

### v342 Shared adjudication finding identity

The shared evidence projection previously used an operation id as a complete
finding identity.  UK replay can legitimately emit several distinct recovery
observations for one operation (for example, one per physical carrier), so the
second row collided with the first and prevented the production report from
being emitted.  Finding ids now retain the operation as their stable subject
while adding a deterministic semantic digest over the typed adjudication
identity (kind, message, source, phase, enforcement, and detail).  Exact
duplicate records still collide and fail loudly; no ordinal or order-dependent
fallback is introduced.

Evidence and gates:

- same-operation distinct-detail and exact-duplicate synthetic projection
  witnesses;
- full `tests/test_uk_replay_adjudications.py`: 421 passed;
- source-first `ukpga/2020/17` production replay: 722 operations and 814
  adjudications, including 812 accepted-non-executable frontier rows, with a
  successfully emitted report;
- targeted Ruff/Ty and `git diff --check` clean.

This closes a shared evidence-accounting seam without changing replay state,
operation authorization, or conservation behavior.

### v343 UK named Schedule definition-list insertion (2026-08-12)

The affecting source for one `ukpga/1978/30` residual is a complete
definition-list instruction: “at the appropriate place in Schedule 1 (list of
definitions) insert— …”.  It previously fell through the conservative
source-action residual even though the source names the list and supplies one
quoted term/body.  The source-action recognizer now owns only this complete,
bounded insertion production.  The source definition parser owns the term and
body marker; the UK grafter marks the enacted `Definitions` crossheading as a
typed `Definition` list when its children are source-owned schedule entries,
while preserving the two historical split-continuation children as explicit
unmarked evidence.  Replay selects exactly one marked descendant, proves the
alphabetical predecessor/successor boundary, and rebuilds only that physical
parent.  A missing, plural, or unmarked list remains a blocking residual; no
raw source-text rescan, broad descendant search, oracle text, or manual claim
can authorize the write.

Evidence and gates:

- synthetic complete/incomplete source-action productions and named-list
  definition-parser positive/negative witnesses;
- archive-backed effect
  `key-eefc71bf3a67fb0fed23972b1fd6b1f4` from `ukpga/2002/8` against enacted
  `ukpga/1978/30`: the `British overseas territory` term is inserted between
  `British Islands` and `British possession`, with a resolved typed
  adjudication and no preimage drift;
- full `tests/test_uk_schedule_compile.py`: 1,508 passed; source-action,
  definition grammar, appropriate-place, grafter, and replay-action focused
  suites: 61 passed;
- source-first `ukpga/1978/30`: operations 112→113, compile blocking residuals
  17→16, unresolved source-action residuals 5→4, with three other
  appropriate-place rows still conserved as source-insufficient/manual
  frontiers;
- targeted Ruff, Ty, and `git diff --check` clean.

This closes one vertical source→parse→grafter→replay family while preserving
the manual frontier for formulas that do not identify a unique typed list and
boundary.

### v344 UK source-parent definition action carriers (2026-08-12)

Two source-first `ukpga/1978/30` residuals were not missing legal intent: the
affecting CLML selected a `BlockAmendment` containing only the new definition
entry, while the nearest parent row owned the action formula. One parent says
`insert at the appropriate place—` and carries two quoted Police Service
aliases as one definition entry; the other says `for the definition of
“Registered” … there shall be substituted—` and carries a malformed-looking
replacement quote. Empty effect types previously reached the unsupported
action residual and could not lower either operation.

The source-action recognizer now admits a parent action only when the payload is
definition-shaped and the parent is explicitly definition-scoped. The typed
parent witness (rule `uk_effect_source_parent_definition_action_inferred`) is
retained as a non-blocking observation. Lowering resolves the parent
insertion/substitution fragment before structural payload inference, carries
source parent ids and term evidence, and passes the typed fragment into payload
preparation so the flat schedule replacement guard cannot discard a proven text
patch. The substitution-term recognizer is bounded between the formula and
substitution verb; it never greedily scans the replacement or a sibling. A
semicolon followed by another independent quoted definition row is rejected as
a multi-entry payload, while a bounded `and` alias remains admissible.

The P4 child-wrapper negative remains conservative: a child that repeats
“appropriate place” without an enclosing anchor claim emits the existing
blocking `uk_effect_appropriate_place_definition_entry_insert_rejected` finding
and no operation. Thus the new parent carrier strengthens the source-witness
link without widening a child surface predicate into replay authority.

Evidence and gates:

- source-parent insertion and substitution production-path tests, bounded
  malformed-term and independent-sibling negatives, and alias positive;
- archive-backed source-first `ukpga/1978/30` compile: `ops=115`, with both
  named effects lowered as rooted schedule-1 text patches and no
  `uk_effect_lowering_no_supported_action_rejected` row for either effect;
- full `tests/test_uk_schedule_compile.py`: 1,508 passed; source-action module:
  11 passed; focused source-definition/appropriate-place set: 26 passed;
- targeted Ruff, Ty, catalog coverage, and `git diff --check` clean.

This closes the deterministic carried-definition action family while keeping
source-insufficient, ambiguous, and independently multi-entry appropriate-place
payloads conserved on explicit residual/manual-frontier lanes.

### v345 UK typeless application-formula overlay classification (2026-08-12)

Four `ukpga/1978/30` source-first blockers were typeless application clauses,
not missing textual actions: provisions “have effect instead of” or “in place
of” a section, or a section “has effect in relation to” a scoped provision.
The same bounded source-language recognizer now supplies typed evidence to both
lowering and source adjudication.  The terminal lane records the existing
non-blocking `uk_effect_application_overlay_no_textual_action_observed` receipt
with the formula production/relation/source preview, emits no replay operation,
and leaves textual amendment verbs outside the recognizer.  Manual-frontier
classification consequently names these rows as
`uk_manual_frontier_application_by_reference_out_of_scope`; no overlay claim or
replay authority is minted.

Evidence and gates:

- synthetic `instead of`, `in place of`, and `in relation to` positives;
  quoted textual-amendment negative; production-path no-op/nonblocking receipt;
- full UK application/source-adjudication suite: 392 passed;
- full `tests/test_uk_schedule_compile.py`: 1,508 passed;
- source-first `ukpga/1978/30`: operations remain 115, blocking compile
  residuals 14→10, with the four typeless formulas reclassified from generic
  `uk_effect_lowering_no_supported_action_rejected` to 92 total typed overlay
  observations; the two missing XML rows, four contextual source-action rows,
  and three appropriate-place rows remain conserved;
- targeted Ty, Ruff, and source-first evidence checks clean.

This closes an evidence/lowering classification seam for a recurring
application-overlay construction without treating source prose, an oracle, or
an application claim as authority for textual replay.

### v346 UK Schedule terminology-table substitutions (2026-08-12)

The affecting source for three `ukpga/1978/30` residuals is a typed Part 2
terminology table with `Existing expression` and `Substituted expression`
columns.  The source-owned table recognizer now requires the affected
enactment citation, a unique provision row, and an exact heading/body facet
match before lowering a text patch.  It strips only the row's explanatory
`appropriate place` note and never infers an insertion position from that
phrase.  Nested Schedule 1 alternatives retain the enacted spaces inside
quoted terms so the preimage remains a conservative selector.

The three archive effects (`key-384029a951207560ed4481983745978c`,
`key-562f1f34e48ea308588a8172f6b189cc`, and
`key-7aaed76b0f1d83add86c3d98785e6f58`) now emit one source-table text patch
each under `uk_effect_schedule_terminology_table_word_substitution`; duplicate
or malformed rows remain blocking under its `_unresolved` diagnostic and are
classified as table-entry manual-frontier candidates.  No table-wide or
oracle-derived mutation is admitted.

Evidence and gates:

- synthetic heading, body, Schedule 1 nested-quote, duplicate-row, and
  target-mismatch witnesses through `compile_effect_to_ir_ops`;
- production source-first `ukpga/1978/30`: operations 115→118, blocking
  compile residuals 10→7, with all three table rows carrying unique source
  witnesses and no appropriate-place blocker;
- focused source-adjudication plus terminology-table tests: 372 passed;
  full `tests/test_uk_schedule_compile.py`: 1,508 passed; targeted syntax,
  Ruff/Ty, supplement-catalog, and `git diff --check` gates clean.

This closes one exact source-table substitution family while preserving
ambiguous rows and source acquisition gaps as explicit residuals.

The 2009 point-in-time replay witness also retains the existing
`uk_replay_text_patch_preimage_drift_multi_prior_same_target` residual for the
Schedule 1 row: earlier broad schedule-level patches have already changed the
same live target.  The new source row is therefore compiled and conserved
without pretending that a later replay target-granularity recovery is proved;
that separate replay seam remains an explicit next-family frontier.

### v347 UK terminology definition-entry target binding (2026-08-12)

The Schedule 1 definitions row now carries its first nested source-quoted
definition term into the typed operation address as
`schedule_entry:The Communities`.  This refinement is admitted only when the
source row is a unique `Schedule ... (definitions)` row, the original target
is an un-faceted schedule root, and the nested term is non-empty.  The lowering
emits `uk_effect_schedule_terminology_definition_entry_target_refined`; it
does not infer a child from live rendered text or from the explanatory
“appropriate place” note.

Replay matching for that logical child is likewise source-carried: the
`schedule_entry` matcher compares only the IR node's typed `definition_term`
attribute, and the target lookup descends through enacted Part/crossheading
partition wrappers only when that exact typed term matches.  The physical
wrapper binding is recorded under
`uk_replay_schedule_partition_transparent_schedule_entry_resolved`; no
generic recursive target fallback is used for this witness.  Unmarked entries
and nearby terms remain non-matches.

Evidence and gates:

- synthetic compile positives for heading/body/Schedule rows, a typed
  definition-term matcher negative, and a partition-wrapper target-resolution
  witness;
- focused terminology tests: 5 passed; targeted Ty and Ruff checks clean;
- production PIT replay (`ukpga/1978/30`, as of `2009-12-02`): the
  `key-7aaed76b0f1d83add86c3d98785e6f58` operation now resolves to
  `@supplements schedule:1/schedule_entry:The Communities` with one
  `uk_replay_schedule_partition_transparent_schedule_entry_resolved`
  observation and no `uk_replay_text_patch_preimage_drift_multi_prior_same_target`
  row for that operation.  The operation remains conservatively blocked by the
  independent `uk_replay_text_match_multi_fragment_selector_gap` residual,
which is the next replay-family frontier rather than a target-scope guess.

### v348 UK terminology-table quote-shape replay recovery (2026-08-12)

The remaining PIT residual for the Schedule 1 terminology row was not a
multi-fragment source ambiguity: the source-owned table selector used curly
quotation glyphs while the enacted IR text surface used straight quotation
glyphs.  Replay now has a narrow, rule-gated recovery under
`uk_replay_text_match_quote_shape_normalized`.  It translates only straight
and curly quote glyphs for matching, requires one unique target-local
preimage, preserves all non-quote characters and source whitespace semantics,
and records the actual matched surface.  The gate is limited to
`uk_effect_schedule_terminology_table_word_substitution`; unrelated
multi-fragment selectors and ambiguous duplicate occurrences still fail
closed.

Evidence and gates:

- full production `UKReplayExecutor.apply_op` synthetic positive and
  ambiguous/nearby negative witnesses;
- focused quote-shape, terminology, source-adjudication, and catalog tests
  pass; targeted Ty/Ruff and `git diff --check` are clean;
- production PIT replay (`ukpga/1978/30`, as of `2009-12-02`): key
  `key-7aaed76b0f1d83add86c3d98785e6f58` now emits one
  `uk_replay_text_match_quote_shape_normalized` observation and no
  `uk_replay_text_match_multi_fragment_selector_gap`; its target remains the
  typed `schedule_entry` carrier.  Other statutes' pre-existing
  multi-prior-drift counts are unchanged, and no oracle-derived mutation was
  introduced.

### v349 UK shared appropriate-place definition payload scope (2026-08-12)

Source-carried definition insertions whose parent says “insert the following
definitions at the appropriate places” now recover the shared parent formula
without allowing one sibling `BlockAmendment` to become context for the next.
The immediate source prefix excludes prior amendment payload rows, so each
typed fragment retains its own quoted definition term.  The lowering keeps the
operation at the broad `@supplements schedule:1` target: the inserted term is
absent before replay, and replay alone proves the enacted alphabetical boundary
under `uk_replay_appropriate_place_definition_entry_insert_resolved`.

Generic “in/of the definition of … substitute …” wording remains source
evidence only.  It is not marked as `source_definition_entry` authority, so a
missing live definition cannot be converted into a guessed child target.  The
new target-refinement rule is cataloged as
`uk_effect_source_definition_entry_target_refined` for the separate, existing-
entry case; appropriate-place inserts and source-carried substitutions remain
explicitly broad/residual.

Evidence and gates:

- synthetic sibling witness through `compile_effect_to_ir_ops`: Alpha and Beta
  selectors remain distinct, both retain the schedule-root target, and no
  unauthorized target-refinement observation is emitted;
- synthetic generic-definition substitution witness: the broad schedule
  target is conserved and no target-refinement rule fires;
- focused `tests/test_uk_schedule_terminology_table.py`: 7 passed;
- production source-first PIT replay (`ukpga/1978/30`, as of `2009-12-02`):
  9 appropriate-place definition inserts resolve, with no target-not-found
  residual; the independent absent-entry `Registered … health visitors`
  substitution remains the single definition-entry shape gap, and the four
  broad preimage-drift residuals remain blocking rather than being widened;
- targeted Ty/Ruff and catalog coverage gates are run before commit.

### v350 UK source-owned definition-entry text family (2026-08-12)

Definition-entry clauses that name a live entry and edit quoted text inside it
now have one source-owned lowering family.  Internal omissions, before/after
anchor insertions, after-entry definition inserts, and explicit whole-entry
repeals are emitted as bounded typed text selectors; each named term remains
separate when a single source clause names multiple entries.  Generic wording
that does not prove an entry remains on the broad source target and is not
silently upgraded.

Replay proves the unique entry/preimage at the selected schedule boundary.
Flat enacted text may use the named
`uk_replay_definition_entry_flat_target_recovered` recovery, which declares
the physical parent path while retaining the logical source target.  The
definition grammar now owns the negative `does not include` predicate, and
bounded next-definition detection prevents a repeal from consuming a following
sibling.  Nested quote candidates are rejected by the simple parser and left
to the canonical fragment parser rather than truncated.

Evidence and gates:

- synthetic omission, before/after insertion, after-entry insertion, grouped
  repeal, nested-quote, negative-predicate, sibling-preservation, and bare-word
  negative witnesses;
- production source-first PIT replay (`ukpga/1978/30`, as of `2009-12-02`):
  121 operations, 118 adjudications, 903 compile observations, 7 blocking
  compile rejections, and replay residual families split into 91 accepted
  non-executable frontier rows and 27 source-pathology rows, with no unknown
  or replay-bug bucket; the four grouped 2023/28 operation IDs are unique;
- focused terminology/source-adjudication and replay-adjudication suites pass;
  targeted catalog, syntax, Ruff/Ty, and `git diff --check` gates are required
  before commit.

Remaining definition-entry shape gaps and absent-live-anchor residuals remain
typed and conserved; this family does not widen targets or claim oracle
agreement.

### v351 UK flat definition-child ordinal replay (2026-08-12)

An enacted Schedule definition entry can flatten an ordered child list into
one text node while sibling definitions remain separate nodes.  The existing
ordinal boundary proof was correct, but replay rejected the case because it
required the entire schedule target to contain one text node.  Replay now
searches each text surface only through the source-named definition term and
child ordinal, requires exactly one changed candidate, and preserves all
unrelated sibling entries.  No label or ordinal is inferred from a global
schedule scan.

Evidence and gates:

- synthetic production-path witness with two sibling schedule entries proves
  paragraph-(a) deletion changes only the named flat entry and emits
  `uk_replay_definition_child_flat_ordinal_text_rewrite_applied`;
- real `ukpga/2003/44` witness (`Committed for trial`, paragraph (a)) now
  emits the same nonblocking recovery instead of
  `uk_replay_definition_child_shape_gap`; the source-pathology residual count
  falls 27→26 and no unrelated target or oracle surface changes;
- replay-adjudication plus full schedule-compile suites pass (1,929 combined
  focused/replay/compile tests in the validation run), with Ruff/Ty clean.

The remaining six definition-entry shape gaps are source/live chronology or
entry-shape residuals and remain conserved; this change does not synthesize
missing definitions or widen a repeal target.

### v352 UK definition-entry insertion with trailing conjunction (2026-08-12)

Some UK subparagraph rows end a complete definition-entry formula with a
joining conjunction for the next source clause, for example: `d in the
definition of “enactment”, before “does” insert “includes any retained direct
EU legislation but”, and`.  The source-owned definition recognizer now admits
only the bounded trailing `and`/`or` conjunction (optionally preceded by a
comma or semicolon) as part of that witness.  Other trailing prose remains a
non-match and stays on the conservative canonical lane.

The production `ukpga/2018/16` row now lowers to the typed
`TEXT_IN_DEFINITION_enactment` selector and replay applies the before-anchor
rewrite against the flat enacted definition carrier.  The prior schedule-list
anchor residual is removed without widening the target or treating the
conjunction as payload.

Evidence and gates:

- synthetic positive with the exact trailing conjunction and a negative with
  material trailing clause text through `compile_effect_to_ir_ops`;
- terminology-table suite: 14 passed; production `ukpga/1978/30` replay:
  121 operations, 120 adjudications, 905 compile observations, source-shape
  residuals 26→25, and similarity .8878504673→.8971962617;
- the real row emits
  `uk_replay_definition_entry_flat_target_recovered` plus
  `uk_replay_in_definition_before_anchor_text_rewrite_applied`, with no
  `uk_replay_schedule_list_entry_anchor_unresolved` for `ukpga/2018/16`.

No generic schedule-list anchor fallback or oracle-backed mutation was added;
the remaining source-shape and preimage-drift rows remain explicit residuals.

### v353 UK source-owned `before the entry for` definition insertion (2026-08-12)

The UK source family now recognizes the drafting form `before the entry for
<term> (bounded qualifier) insert— <payload>`, including the source's
italic-heading qualifier and the canonical `is to be read` definition
predicate.  It lowers to the typed
`uk_effect_source_definition_entry_before_insert` rule and
`TEXT_BEFORE_DEFINITION_<term>` selector; arbitrary trailing prose and
unresolved terms remain residuals.

Replay admits the selector against a flat enacted schedule entry only after
the executor has proved the explicit logical `schedule_entry` target and
recovered to its exact schedule parent.  The parent recovery is an explicit
opt-in to the source selector; ordinary structured parents still block, and
the rewrite requires one unique definition preimage.  The mutation emits
`uk_replay_definition_entry_flat_target_recovered` and
`uk_replay_before_definition_text_rewrite_applied`, preserving sibling
entries and the logical source target.

Evidence and gates:

- synthetic positive `entry for`/before insertion, comma-qualified
  `is to be read` predicate, flat-parent production path, and structured-child
  negative witness;
- real `ukpga/2023/28` operation `key-385f4206f3e080d9796c8ec5b957c91f`
  now applies the assimilated-law insertion to `schedule:1/schedule_entry:
  The Communities`; the prior schedule-anchor residual is absent;
- source-first `ukpga/1978/30` replay: 121 operations, 257 effects, 124
  adjudications, 908 compile observations, 7 blocking compile rejections,
  similarity `0.897196261682243`, and residual families of 100 accepted
  frontier, 22 source-pathology, and 2 topology/granularity rows;
- focused UK terminology/replay/catalog suite: 442 passed; the full UK
  schedule-compile shard also passes (1,508 tests), with targeted Ruff/Ty and
  `git diff --check` required before commit.

The recognizer remains source-owned and bounded; it does not infer a missing
entry, broaden a schedule target, or use the official projection as replay
authority.

### v354 UK complete schedule substitutions stay structural (2026-08-12)

The source-carried definition-entry recovery lane now rejects a complete
schedule payload before its ancestor-context walk.  A clause such as `for
Schedule 13 ... substitute the Schedule set out in Schedule 6` contains
quoted `means` definitions, but its typed owner is the schedule structural
replacement family, not a leaf `TEXT_DEFINITION_ENTRY_*` patch.  The named
shape guard is `_looks_like_complete_schedule_payload`; it is a pre-admission
classifier only, and the ordinary structural lowerer emits the owned `REPLACE`
operation.

Evidence and gates:

- synthetic positive/negative guard witness in
  `tests/test_uk_schedule_terminology_table.py`;
- production compile witness `ukpga/2020/17`, effect
  `key-ae9f90effa03225eb5530c9dab259c7d` (`ukpga/2021/11`): the operation is
  now `REPLACE @supplements schedule:13` with typed `PART 1`/`PART 2` payload;
- direct replay emits one rooted physical snapshot, and the full
  `ukpga/2020/17` physical-snapshot/timeline production test passes (391.97s,
  one test), preserving rootless legacy aliases and both inserted parts;
- no raw-text fallback or oracle alignment is used; definition-entry recovery
  remains leaf-scoped and the structural substitution remains auditable.

### v355 UK nested amendment wrappers preserve cross-heading facets (2026-08-12)

The source extraction lane can hand a UK amendment paragraph (`P2`/`P3`/`P4`)
to payload elaboration instead of its direct `BlockAmendment` child.  For an
instruction such as `s. 252A and cross-heading`, the authoritative titled
`Pblock` may therefore be nested below that paragraph.  The cross-heading
extractor now admits exactly one nested `Pblock` (and remains conservative for
multiple wrappers), preserving the outer cross-heading title as a typed
`CROSSHEADING` placement payload while the inner section remains the ordinary
structural insert.

Because both lowered operations share the named section address, the UK
materialization scheduler now carries the source-owned ordering dependency:
the section `INSERT`/`REPLACE` must land before the structural cross-heading
placement resolver runs.  The edge is gated by
`uk_effect_crossheading_structural_insert_before_target`; an arbitrary or
unowned cross-heading payload does not acquire replay-order authority.

Evidence and gates:

- synthetic nested-wrapper positive and unowned-order negative witnesses in
  `tests/test_uk_schedule_compile.py`, including a no-blocking-residual replay;
- production `ukpga/2020/17` compilation (`ukpga/2021/11`, sequence 1776) now
  emits `SECTION` then `CROSSHEADING` for `section:252a`; replay against the
  enacted base emits `uk_replay_crossheading_structural_insert_resolved` with
  the explicit wrapper-parent recovery and no blocking adjudication;
- the focused compile/order tests pass, and no target search or replay
  authority is re-derived from the wrapper's raw prose.

### v356 UK structural cross-heading text patches use the sibling carrier (2026-08-12)

After the nested-wrapper placement fix, a later source instruction such as
`In the italic heading before section 252A, for “terrorist” substitute
“certain”` still resolved the ordinary section heading carrier. That was a
semantic facet error: the preceding `cross-heading` instruction owns the
inserted sibling's text, while the section's own heading is a distinct node.

The replay text lane now admits a narrowly typed sibling recovery only when
the operation carries one of the source-owned cross-heading rewrite rules and
the already-resolved `p1group`/`pgroup` parent has an immediately preceding
`CROSSHEADING` whose structural-insert rule and target kind/label match exactly.
The recovery follows node identity through the existing parent index; it does
not scan rendered text, search another label, or broaden the target. It emits
`uk_replay_crossheading_structural_heading_sibling_recovered` as a nonblocking
target-resolution observation with the carrier and parent paths.

Evidence and gates:

- synthetic positive replay proves the inserted cross-heading changes to
  “certain” while the section heading remains “terrorist”;
- a negative duplicate-target witness proves a structural sibling for 252B
  cannot service a 252A patch;
- focused structural tests pass (4), and the UK heading/source-adjudication/
  schedule-compile suite passes (1,901 tests), with targeted Ruff and Ty clean.

The recovery is evidence-bearing and strict-recorded; it is not a generic
heading fallback and remains rejectable if the typed source ownership or exact
placement witness is absent.

### v357 UK source-manifestation identity mismatch gate (2026-08-12)

The post-parse source assessment already exposed a closed
``wrong_manifestation`` terminal, but no production classifier could reach it:
an enacted request paired with a latest-revised or point-in-time locator was
treated as an ordinary parsed tree.  The source-plane assessment now validates
the three canonical UK manifestation requests emitted by structural review
(``enacted``, ``latest_revised``, and ``point_in_time:YYYY-MM-DD``) against the
final ``data.xml`` path segment.  Recognizable mismatches become the blocking
``uk_source_manifestation.wrong_manifestation`` finding and are not admitted as
a replay base or oracle manifestation.  Opaque storage locators remain
unclassified rather than receiving a guessed interpretation.

Evidence and gates:

- matching enacted/latest/PIT paths and mismatched latest/enacted and PIT/latest
  paths through ``assess_uk_source_manifestation``;
- production ``dump_uk_statute`` guard-liveness witness with a mismatched
  enacted locator, which stops before XML replay;
- source-state, structural-review, and divergence-account tests: 72 passed,
  4 skipped; targeted Ruff/Ty clean.

This closes the remaining Wave 0C manifestation-identity gap.  It does not
infer legal content from a URL, classify opaque storage keys, or change the
intentional typed-empty/current-manifestation lane.

### v358 UK savings-frontier score guard follows source-first accounting (2026-08-12)

The live ``ukpga/1968/67`` savings-qualified schedule witness already proved
the substantive invariant: Sch. 1A and Sch. 2 remain conserved rather than
being replayed as unconditional whole-schedule repeals, while Sch. 1 remains
the explicitly source-backed/manual frontier.  Its aggregate replay-versus-
keeper EID overlap is below the historical ``0.95`` test threshold because the
same run contains additional typed blocking frontiers (payload, table,
ordering, and source-action residuals).  The test therefore no longer treats
that score as an assurance gate.  It asserts the named
``accepted_non_executable_frontier`` residual, ``frontier`` status, and the
source-owned savings-qualified-repeal blockers instead.

Evidence and gates:

- archive-backed ``ukpga/1968/67`` production test passes with both qualified
  schedules absent from ``only_in_oracle`` and Sch. 1 retained as a residual;
- focused ``uk_misses`` helper tests: 10 passed; targeted Ruff clean;
- affected canonical gate: Ruff, Ty, shard ownership, boundary (47 passed),
  UK shard, and release checks complete successfully under a 32-GiB systemd
  scope.

This is a test-contract/evidence-plane correction only.  It does not lower a
replay rejection, promote keeper overlap to source truth, or authorize any
new operation.

### v359 UK typed local-list appropriate-place carrier (2026-08-12)

The appropriate-place claim lane now owns one deliberately narrow generic-list
subfamily: an explicit ``local_list_entry`` claim targeting a typed body
``section``/``subsection`` and naming an existing preceding or following
``SCHEDULE_ENTRY`` sibling.  The gate emits the existing
``non_schedule_local_list`` replay selector with a typed target and a
source-owned payload; replay therefore proves the live anchor and applies the
copy-on-write insertion through the normal UK waist.  The default untyped
list/entry claim remains evidence-only, and alphabetical/index positions remain
on the manual frontier because no exact-slot carrier has been proven.

The carrier is not a late raw-text fallback: source binding, claim validation,
typed target/root checks, named-sibling checks, and the emitted selector are
all explicit and catalogued.  A validated local-list claim without an exact
named sibling is withheld under the distinct unsupported-position rule; a
missing or mismatched target is withheld under the target-carrier rule.

Evidence and gates:

- synthetic gate/replay witness inserts a local-list entry after a named
  sibling and preserves the exact section target;
- compile-to-replay guard-liveness witness emits the same typed operation;
- negative witnesses cover missing typed targets and alphabetical/index claims;
- appropriate-place claim/replay tests: 54 passed; focused schedule selector
  test: 1 passed; targeted Ruff/Ty clean.

This closes only the named-sibling local-list subfamily of UK-TOT-027.  Generic
container claims and alpha/index placement remain conserved, typed residuals;
no oracle text or self-declared path is granted replay authority.

### v360 UK exact coordinate-manifest boundary (2026-08-12)

The source-first causal baseline can now consume a strict JSON manifest of
typed replay and keeper ``UKLegalStateCoordinate`` pairs.  The manifest parser
requires the versioned schema, one complete pair per requested statute, all
eight named dimensions, an explicit effect checkpoint, and a separately
typed keeper manifestation.  It verifies any supplied coordinate digest and
rejects unknown fields, malformed enums, missing entries, duplicate statute
ids, and replay/oracle statute mismatches.  No date, extent, purpose,
checkpoint, or manifestation is defaulted.

The CLI threads the admitted coordinates into the production structural-review
seam; omission still produces the existing diagnostic-only, coordinate-blocked
account.  This closes the JSON-to-typed-query seam for Wave 2 without making a
coordinate an execution permit or claiming that an externally supplied
coordinate is source-proven.  Fresh coordinates remain subject to the
existing effect-account-root and keeper-byte digest checks.

Evidence and gates:

- strict manifest round-trip, digest-tamper, missing-statute, schema, and
  collector-forwarding witnesses: 5 new tests;
- causal-baseline and manifest tests: 9 passed, 1 archive canary skipped;
- UK believed-spec catalog discovery and targeted Ruff/Ty: green.

This adds no replay operation and does not remove any temporal, extent,
savings, or manual frontier; an absent or stale manifest remains an explicit
blocking residual.

### v361 UK effect-binding and apply-terminal account (2026-08-12)

The UK replay seam now emits an independent source-effect binding account and,
when requested, exactly one typed apply terminal for every input operation.  A
binding is proven from the affecting-act identity, typed target reference,
action family, and a reverified source-byte anchor; missing, ambiguous, or
mismatched bindings remain evidence-plane statuses and never authorize replay.
The apply account distinguishes landed writes (with the exact apply-owned
``WriteReceipt`` and before/after statute roots), no-write terminals,
preparation rejections, and exceptions.  If an exception stops the fold, the
unattempted tail is retained as typed rejected terminals rather than silently
disappearing.  Existing write-receipt, write-audit, mutation, and amendment
program sinks remain intact and share the same physical apply seam.

Evidence and gates:

- positive, ambiguous, and tampered-anchor binding witnesses;
- landed/no-write terminal witnesses, exception-tail conservation, and a
  production pipeline terminal-account witness;
- focused operation-account/receipt tests: 26 passed; full UK shard: 5,948
  passed, 3 skipped; boundary: 47 passed; Ruff, Ty, ownership, and release
  hygiene green under the bounded systemd scope.

This closes the missing source-to-operation and operation-to-terminal
accounting seams without treating evidence as authority.  A terminal with a
contradictory receipt/root transition is retained as a typed rejection; no
operation is widened, retried, or invented by the account layer.

### v362 UK structural-review causal evidence join (2026-08-12)

The production ``dump_uk_statute`` seam now collects the canonical source-effect
bindings and one-per-input apply terminals alongside the existing mutation
events, write receipts, and write audits.  The typed divergence account joins
those artifacts to rooted comparison subjects without re-resolving targets or
re-scanning source prose: rootless body operation addresses are normalized only
for the projection key, explicit compartments remain distinct, and a physical
receipt/event that cannot prove the logical target is retained as a finding.
Each row now carries landed/no-write/rejected/exception terminal statuses and
reason codes.  Duplicate and orphan evidence keys are conservation violations,
so a malformed projection cannot appear complete.  Accepted-subset evidence
uses the positional terminal account when complete and retains the legacy
op-id path only when that typed account is absent.

Evidence and gates:

- production-path rooted causal-join witness and terminal-reason projection
  witness; duplicate/orphan evidence conservation witness;
- focused structural-review, divergence-account, and operation-account tests:
  46 passed, 4 skipped;
- affected bounded gate: boundary 47 passed; tools/debug 883 passed, 5
  skipped, 2 xpassed; UK 5,951 passed, 3 skipped; release hygiene green;
- all commands ran under the bounded systemd scope with Ruff, Ty, ownership,
  and boundary checks green.

This is projection/evidence only.  It grants no replay authority, does not
invent an operation for an unjoined node, and leaves source-binding,
terminal-account, coordinate, and comparison residuals visible for later
causal queue work.

### v363 UK explicit-root lookup guard liveness (2026-08-12)

The existing UK replay target guard now has a full production-path witness for
an unknown explicit root: an operation addressed to ``root="annex"`` is
rejected before either the body or supplements forest is searched, both
compartments remain byte-for-byte unchanged, and the typed
``uk_replay_malformed_target_address`` adjudication is retained.  This closes
the Wave 0B guard-liveness gap without widening lookup or treating a seam-only
observation as authority.  No replay semantics changed; the focused root-scope
suite passed 4 tests with Ruff and Ty green under the bounded systemd scope.

### v364 UK manual-claim carrier inventory (2026-08-12)

The UK frontend now has a static AST inventory of all 15 primary manual-claim
dataclasses, including the proof-only oracle-suspect carrier and the imported
same-moment claim kind.  The checked-in catalog records the reviewed authority
kind (effect/ordering selection, evidence-only finding, effect builder, typed
target-or-evidence, or proof-only), the target-boundary phase, load-bearing
fields, and the reason the carrier cannot silently authorize replay.  Historical
effect builders are marked as parsed-at-gate; replayable appropriate-place
carriers require a typed address; evidence/proof carriers remain non-authority
planes.

The inventory ratchet fails on a new or disappeared carrier and on any field,
claim-kind, authority, target-boundary, target-field, or review-reason drift.
Manual-store claim kinds are required to appear in the inventory, while the
catalog remains descriptive evidence rather than an execution permit.  Focused
inventory tests cover clean-catalog, new-carrier, metadata-drift, target-field
loss, and claim-kind coverage witnesses.

Evidence and gates:

- 15-carrier inventory/catalog with strict JSON shape validation;
- inventory and manual-store coverage tests: 6 passed;
- script ownership routed through the UK shard; targeted Ruff/Ty and bounded
  focused pytest green.

This closes the carrier-inventory accounting question in UK-TOT-027.  It does
not promote generic appropriate-place claims, self-declared paths, or any
manual claim without its typed validation/effect gate into replay authority.

### v365 UK physical-recovery sync from the main checkout (2026-08-12)

The recent UK-only physical-recovery work from the sibling ``LOCAL_PATH``
checkout was reviewed and integrated from source commit
``22879e54067f58371d0c42496e7aa32c81dcb531`` as checkpoint
``83761e604``. The isolated UK patch was conflict-reviewed against this
branch's newer write-audit and typed recovery-witness spine.

The integrated patch adds exact, source-named physical recovery witnesses for
the direct body ``crossheading → anonymous p1group → section`` carrier and
single-root schedule insertion parents.  Specialized schedule/table lanes
declare the selected physical path before their early return; receipts carry
the declared recovery paths/rule ids and parser-owned source anchors; the
terminal account independently checks receipt identity, source-anchor
identity, changed-footprint overlap, and sequential before/after roots.  Wrong
wrapper shapes and wrong targets remain rejected; no path is widened by a
receipt or terminal account.

Evidence and gates:

- isolated sync/recovery tests plus existing root/account/receipt tests: 38
  passed;
- integrated UK foundation suite after the sync: 133 passed, 4 skipped;
- targeted Ruff/Ty and diff checks clean under bounded systemd scopes;
- branch remains a clean descendant of local and origin ``master``.

The archive census carried by the imported evidence note remains a historical,
observation-only witness; no positive R9b adapter or source/effect promotion is
claimed by this sync.

### v366 affected CI gate after UK sync (2026-08-12)

The complete change-scoped gate now passes after the isolated UK sync and shard
ownership correction: Ruff, Ty, ownership, and boundary guards are green;
``tools_audit_release`` passes 430 tests with one expected skip; the full UK
shard passes 5,966 tests with three expected skips; and release hygiene is
green.  All heavy commands ran under an 8 GiB ``systemd-run`` scope with swap
disabled.  The timing report identifies the UK shard as the expected overweight
owner (814 seconds for 226 files), not a correctness failure.

The gate caught and closed one concrete catalog-accounting omission: the typed
``uk_coordinate_manifest`` tool was not listed in ``scripts/test_shard.py``;
its ownership mapping is now covered by the shard mapping test and commit
``09bfb05ae``.  No generated timing artifact is tracked, and the worktree
remains clean and descended from local and origin ``master``.

### v367 UK keeper-status proof closure (2026-08-12)

Wave 7 oracle-suspect proof claims now carry a parser-owned keeper status
witness in addition to the manifestation digest: an exact source reference,
``live_unannotated`` annotation status, and ``repeal_not_marked`` effect status.
The proof validator requires those values to match the claim and rejects a
missing, mismatched, or positive keeper annotation/effect status before any
oracle-suspect terminal can be emitted.  The divergence account carries the
witness on the keyed evidence row; it remains comparison/evidence-only and
cannot alter replay or drop a comparison row.

Evidence and gates:

- keeper-status positive, mismatch, and missing-witness production-path tests;
- oracle-suspect and causal-divergence suite: 54 passed;
- targeted Ruff/Ty clean; manual-claim inventory ratchet refreshed for the
  new typed carrier fields.

This closes the Wave 7 keeper annotation/effect-status proof obligation.  The
legacy bare-EID claim store remains an explicitly separate comparison-only
diagnostic and is not silently migrated into the proof lane.

### v368 UK legacy oracle profile refusal (2026-08-12)

The legacy bare-EID oracle-suspect loader now emits the named
``uk_oracle_suspect_claim_legacy_profile_refused`` diagnostic for every
successfully deserialized legacy row.  The row may continue through the
ordinary, comparison-only presence projection after its existing reality
validator succeeds, but the diagnostic records the explicit
``legacy_bare_eid_comparison_only`` profile, ``proof_promotion=refused``, and
``replay_authorized=false``.  It also states the missing rooted subject,
coordinate, source-account root, keeper status, and landed-write chain; none is
inferred from the old row.  The rule is catalogued and production-tested
alongside malformed-store conservation and the exact proof lane.

This closes the plan's explicit legacy-profile migration/refusal obligation
without changing replay state, source-first operation selection, or the
comparison-only semantics of an already validated legacy claim.

### v369 UK coordinate-to-snapshot subject binding (2026-08-12)

The coordinate-gated comparison seam previously checked only the two legal-state
coordinates.  A caller could therefore attach an otherwise exact coordinate to
an IR snapshot for another statute, or pass replay and oracle snapshots with
different statute subjects; the latter delegated to the ordinary comparator and
could raise instead of producing an accountable comparison residual.  The
typed comparison now verifies both snapshot subjects against their respective
coordinates and against each other before any text rows are computed.  A
subject mismatch is a blocking ``uk_state_coordinate.dimension_mismatch`` with
named mismatch dimensions and zero comparison rows.  No replay or projection
authority is granted by the coordinate carrier.

Evidence and gates:

- direct comparison positive/negative witnesses and a structural-review seam
  guard-liveness witness for wrong snapshot subjects;
- focused comparison/review set: 37 passed, 4 skipped;
- targeted Ruff and Ty clean.

This closes the coordinate-to-projection subject-binding seam only.  It does
not claim that any omitted coordinate dimension, effect checkpoint, or keeper
manifestation is source-proven; those remain governed by the existing typed
commensurability gate.

### v370 UK source-owned named-definition substitutions (2026-08-13)

The UK source-definition parser now owns the complete ``for “old” substitute
“new”`` family when one clause names a definition entry (including the OPC
``for words … there shall be substituted …`` spelling).  The typed fragment
records the definition term, exact old-text preimage, replacement, and stable
rule ``uk_effect_source_definition_entry_internal_text_substitution``.  The
lowerer refines only a broad supplements Schedule target to that named
``schedule_entry``; a bare quoted substitution remains with the ordinary
structural lane and cannot authorize a schedule-wide patch.  Replay consumes a
``TEXT_IN_DEFINITION … REPLACE …`` selector only after proving one live entry
and one exact anchor, emitting the nonblocking
``uk_replay_in_definition_anchor_text_rewrite_applied`` recovery observation.

The real ``ukpga/2007/28`` paragraph 14 witness now compiles to
``schedule:1/schedule_entry:London borough`` with the exact ``or Part II of
the Local Government Act 1992`` preimage.  The enacted 1978 base does not yet
contain that 1992 wording, so replay retains a visible chronology/preimage
residual rather than widening to the whole Schedule or borrowing the oracle.
An executor production-path witness proves the same selector applies when the
typed live preimage exists; a bare-substitution negative, material-trailing-
clause negative, and adversarial regex timing test protect the boundary.

Evidence and gates:

- source/lowering/replay/catalog suite: 446 passed;
- named-definition source suite including the archive witness: 18 passed;
- regex safety/performance gate: 65 passed, 1 expected xfail;
- targeted Ruff and Ty checks clean under bounded 8 GiB systemd scopes.

This closes the deterministic source-owned substitution classification family;
it does not claim historical source-chain reconstruction for absent preimages,
and the remaining ``uk_replay_text_patch_preimage_drift_multi_prior_same_target``
frontier stays explicitly conservative.

### v371 UK amended/entry-for substitution variants (2026-08-13)

The same source-owned substitution production now also admits archived P3 rows
whose feed type is the generic ``amended`` label when the source clause itself
contains the complete quoted substitution, including ``there shall be
substituted the words``.  A bounded ``in the entry for …`` spelling is accepted
only with an explicit definitions-context witness; an unscoped entry/table row
continues through the ordinary lane.  This keeps one parser family while
covering the older feed's action-type loss.

The real ``ukpga/2023/28`` ``Enactment`` row now lowers to the typed entry and
replays its exact ``retained direct EU`` anchor (with the existing flat-entry
physical-parent recovery observation).  The two ``ukpga/1995/40`` rows likewise
lower to named ``the standard scale``/``statutory maximum`` entries, but their
old 1975 anchors are absent from the enacted 1978 base and remain explicit
synthetic-selector chronology residuals.  No missing preimage is widened or
oracle-filled.

Evidence: the archive-backed source/lowering test now checks both real rows;
the focused terminology/replay/catalog suite remains green, with the replay
baseline dropping the multi-prior same-target drift family from 9 to 6 rows.

### v372 UK direct after-anchor payload ownership (2026-08-13)

The canonical UK fragment parser now owns two direct ``after “anchor” insert``
source shapes that previously fell through to a source-carried parent heuristic:
nested quoted payloads (including an inner quoted expression) and punctuation-led
payloads such as ``insert ; The Treaties ...``.  The parser preserves the exact
anchor and payload boundary, scopes the nested form back to a named definition
when the clause supplies that context, and never carries the sibling row label or
instruction prose into the replacement.  The existing named punctuation-spacing
recovery also admits the archived ``Income Tax Acts ;`` surface against the
source-owned ``Income Tax Acts;`` preimage; it remains a conservative text-only
surface normalization and does not widen target scope.

The real ``ukpga/2018/16`` rows for ``Corporation Tax Acts;``, ``Income Tax Acts;``,
and ``The Tax Acts`` now compile to payload-only patches.  Replay of the direct
``Income Tax Acts`` and ``The Tax Acts`` witnesses is covered synthetically; the
``Corporation Tax Acts`` row remains a visible chronology/preimage residual when
earlier amendments have already moved the semicolon, rather than receiving a
source-unsupported insertion.  A real archive production-path test asserts all
three exact selectors/replacements and rejects instruction-text smuggling.

Evidence and gates:

- parser, schedule-source, and replay integration suite: 729 passed;
- regex safety/performance gate: 66 passed, 1 expected xfail;
- targeted Ruff/Ty and diff checks clean under bounded 8 GiB systemd scopes.

This closes the direct after-anchor payload classification family; it does not
promote chronology reconstruction or repair an absent post-amendment preimage.

### v373 UK composed operation/effect/apply evidence account (2026-08-13)

The conserved UK replay wrapper now has an opt-in, observation-only
``UKOperationAccountEvidence`` carrier that composes four independently owned
planes for every input operation: the intrinsic operation-identity projection,
the source/effect binding with a re-verified byte anchor, the apply-owned
terminal (landed/no-write/rejected/exception), and the terminal-account
conservation check.  Rows are retained in input order and carry a namespaced
``row_status``; qualified rows require matching operation ids, source artifact
and span/hash identity, and a landed terminal receipt where applicable.  The
account exposes a canonical projection/digest but has no replay authority or
mutation-granting flag.  Existing status reads remain compatibility properties;
constructors and projections use the typed ``binding_status`` and
``terminal_status`` fields to avoid cross-carrier status collisions.

The account is produced only when ``operation_account_out`` is supplied, so
legacy replay output is unchanged and evidence cannot silently become an
execution permit. Missing/ambiguous bindings, tampered source bytes, swapped
terminals, and incomplete rows remain typed residuals.

Evidence and gates:

- operation-account, structural-review, divergence-account, write-receipt,
  effect-accounting, witness, and replay-adjudication tests: 516 passed, 4
  skipped;
- targeted Ruff and Ty checks clean under bounded 8 GiB systemd scopes;
- source tree remains mutation-authority neutral: the carrier is explicitly
  ``replay_authorized=False`` and ``authorizes_mutation=False``.

This closes the UK apply-account composition seam (R9a evidence ownership); it
does not certify oracle agreement, reconstruct missing historical preimages, or
promote the account into replay authority.

### v374 UK complete-section ownership and flat definition-entry replay (2026-08-13)

The archived ``ukpga/2007/11`` filing-date witness exposed a two-stage ownership
gap in the TMA 1970 section 93 chain.  The preceding Finance Act 1994 whole-section
payload contained definition-like ``means`` clauses and could be misclassified as
a leaf definition fragment; the later source-named ``filing date`` patch then
encountered an enacted subsection whose definition list is carried as flat
paragraph text.  The first failure hid section 93 from later replay, while the
second left a deterministic text patch unresolved even when the explicit parent
was present.

The source/lowering waist now recognizes a bounded heading/section-number/
numbered-clause witness and records ``uk_effect_source_complete_section_payload_structural``
before retaining the payload as a structural section replacement.  Replay admits
``TEXT_DEFINITION_ENTRY_`` against a source-marked flat definition parent only
when the typed selector proves one unique live preimage.  A bounded drafting
article variant (``filing date`` → ``the filing date``) is likewise admitted only
under that uniqueness proof and emits
``uk_replay_definition_entry_article_normalized``; ambiguous article variants
remain a blocking ``uk_replay_definition_entry_shape_gap``.

The real Finance Act 1994/2007 prefix now emits the complete-section ownership
record, lands the filing-date rewrite against subsection 93(10), and records the
flat-parent and article recoveries without a blocking shape gap.  The regression
checks the source-marked parent, exact replacement text, and conservative final
repeal lane; synthetic tests cover the structural classifier, unique article
variant, and ambiguous production-path withholding.

Evidence and gates:

- archive-backed section-chain regression: 1 passed;
- source-definition/replay focused witnesses and ambiguity guard: passed;
- UK spec-ledger/source-adjudication coverage: 388 passed;
- targeted Ruff, Ty, byte-compile, and diff checks clean under bounded 8 GiB
  systemd scopes.

This closes the deterministic complete-section/flat-definition ownership family;
it does not reconstruct missing historical preimages or infer a source-unstated
definition, and the remaining multi-prior chronology residuals stay visible.

### v375 UK ``before the definition of`` parenthetical entry ownership (2026-08-13)

The source-owned definition-entry parser now accepts the archived spelling
``before the definition of “exit day” insert— …`` in addition to the older
``before the entry for`` form.  It retains the exact named term and payload,
refines the target to the typed schedule entry, and leaves unrelated schedule
rows outside the operation.  Replay's bounded before-definition recognizer now
admits a related-expression parenthetical (``“Exit day” (and related
expressions) have …``) as part of the same definition anchor; the selector still
requires exactly one live definition preimage and never falls back to a generic
substring insertion.

The archive-backed ``ukpga/1978/30`` chain now lands the 2020 ``exit day``
insertion after recovering only to its explicit flat schedule-entry parent.  The
production witness records the typed flat-target and before-definition rewrite
observations, contains the inserted ``EU withdrawal agreement`` text, and emits
neither a synthetic-selector gap nor a multi-prior preimage-drift finding.
Synthetic coverage pins the parenthetical anchor and the existing child-bearing
negative lane remains blocking.

Evidence and gates:

- archive-backed definition-entry witnesses: 2 passed;
- focused before-definition replay/negative tests: 5 passed;
- targeted Ruff/Ty/byte-compile and diff checks pending the cohesive commit.

This closes the deterministic ``before the definition of`` source/replay family;
it does not widen generic schedule text patches or reconstruct absent historical
preimages in the remaining multi-prior chronology frontier.

### v376 UK named complete-definition substitution ownership (2026-08-13)

Two archived ``ukpga/1978/30`` rows exposed the same source-ownership seam in a
different spelling: the clause names a definition term and then supplies the
complete replacement entry after ``substitute—``.  One row carries the formula
in a parent context with a qualifier after the quoted term; the other carries the
complete formula directly.  The old source recognizer could retain the qualifier
as part of the term or leave the broad schedule target unresolved.

The source waist now stops a quoted term at its first bounded closing quote in
``for the definition of … substitute`` formulas, and has one bounded recognizer
for the complete ``substitute— payload`` production.  Both remain source
observations: lowering refines only a supplements schedule to the typed
``schedule_entry`` named by the source, and replay still requires one live
preimage before changing text.  No generic schedule operation or absent entry is
silently invented.

The synthetic table fixture proves the exact ``Registered`` selector and payload;
the archive-backed regression proves that effect ids
``key-241796a3657c3e0cff9d674a0a38fa66`` and
``key-8f952bf941c926410ddefb094c7ed051`` both lower to
``@supplements/schedule:1/schedule_entry:Registered`` with their named
source rules.  The production replay remains conservative when chronology leaves
the enacted preimage unavailable, retaining the typed
``uk_replay_definition_entry_shape_gap`` rather than widening the target.

Evidence and gates:

- schedule-terminology synthetic complete-substitution witness: passed;
- archive-backed definition-entry ownership/replay witnesses: 3 passed;
- source-carried compile witnesses: 2 passed;
- targeted Ruff/byte-compile and diff checks run under bounded 8 GiB
  systemd scopes.

This closes the deterministic complete-definition source/target ownership family;
it does not assert a missing historical preimage, collapse qualifier text into a
legal term, or claim an oracle-score improvement where replay remains correctly
blocked.

### v377 UK named-definition substitution with bounded `etc.` qualifier (2026-08-13)

An archived `amended` row used the complete source production `in the definition
of “police area” etc., for “section 62 …” there shall be substituted “section
101(1) …”`.  The definition-entry parser already owned this construction when
the feed supplied a typed words-substituted effect, but its bounded clause span
stopped at the period in `etc.` and the source-action recognizer consequently
classified the explicit amendment as an unresolved action.  The canonical
recognizers now admit one explicit `etc.` abbreviation before the `for ...
substitute` clause.  The action recognizer remains only a family prefilter; the
definition parser still proves the named term, quoted preimage, replacement,
and schedule-entry target before lowering.

The production-shaped regression lowers the real `police area` witness to one
rooted `TEXT_IN_DEFINITION_police area` replacement with the exact old/new
quoted strings.  A sentence-boundary negative keeps `etc. unrelated. For ...`
outside the grammar.  No broad schedule fallback, raw-text replay scan, or
oracle alignment is introduced.

Evidence and gates:

- terminology-table/source-action/definition-entry suite: 39 passed;
- regex safety/performance gate: 66 passed, 1 expected xfail;
- targeted Ruff and Ty checks clean under bounded 8 GiB systemd scopes.

This closes the bounded `etc.` source-action/definition-entry spelling; it does
not claim that a missing chronological preimage can be reconstructed in replay.

### v378 UK counterfactual ``as if it were a repeal`` application formula (2026-08-13)

Three archived typeless rows for `ukpga/1978/30` used the application-language
production ``Section 16(1) shall apply to a disapplication ... as if it were a
repeal, by an Act, of an enactment.``.  The surface-action prefilter saw the
word ``repeal`` and emitted a blocking unresolved-action residual even though
the clause changes no printed text.  The canonical application-formula
recognizer now owns this bounded counterfactual production and routes it to the
existing non-textual application observation.  It never emits a replay action
or promotes the formula to overlay authority.  A mixed clause with an explicit
amendment token before the application subject remains rejected by the typed
formula recognizer and stays on the action/residual lane.

The archive-backed production compile proves effect ids
`key-da0ea1f80cccce36b701949a5fdb26f2`,
`key-11644cc90a879e48c653abd23ded1124`, and
`key-181b504a326beb9c16d24b37018a7da1` emit no operations, carry
`uk_application_formula:as_if_repeal`, and no longer emit
`uk_effect_source_action_inference_unresolved_rejected`.  Synthetic positive,
mixed-clause negative, compiler, source-adjudication, and regex-safety tests
cover the production path.

Evidence and gates:

- focused synthetic/source-action/real replay suite: 30 passed;
- targeted application-formula/source-adjudication suite: 3 passed;
- regex safety/performance gate: 66 passed, 1 expected xfail;
- targeted Ruff, Ty, and byte-compile checks clean under bounded 8 GiB
  systemd scopes.

This closes the deterministic counterfactual application-formula classification
family; it does not make application/extent overlays replay mutations or infer
an extent-scoped text state.

### v379 UK rule-reference extraction and Interpretation Act procedural overlays (2026-08-13)

Two remaining source-text residuals in the archived `ukpga/1978/30` account were
the same non-textual family at different seams.  Faculty Rules rows identify
their source as `rule 2(2)`, while the official CLML XML stores that provision as
`article-2-2` beneath the generic `P1`/`P2` tree.  The provision extractor now
owns a typed `rule` vocabulary alias and tries only the declared `rule`→`article`
eId sequence alias; it never widens an unresolved rule target to a live-unique
numbered node.  A synthetic XML witness and the two archive-backed Faculty Rules
rows pin the exact source identity.

The same rows, and section 122(11) of the Police Reform and Social Responsibility
Act 2011 source chain, carry Interpretation Act application language rather than
printed-text amendments.  The canonical application-formula recognizer now
owns two bounded productions: `The Interpretation Act 1978 shall apply for the
interpretation of ...` and the procedural exception `may (in spite of section 14
of the Interpretation Act 1978) be subject to a different procedure`.  The
second production deliberately permits contextual `revokes`, `amends`, and
`re-enacts` because the typed procedural witness—not those surface verbs—proves
that no affected-statute text is being rewritten.  Explicit substitution or
other textual action in a mixed clause remains on the action/residual lane.
Both productions lower only to the existing non-blocking application observation;
neither grants overlay replay authority.

Evidence and gates:

- application-formula synthetic/compiler suite: 21 passed;
- provision-extractor/cache synthetic suite: 25 passed;
- archive-backed Faculty Rules and procedural-exception regressions: passed;
- source-adjudication formula gate: 5 passed;
- full source-text-only `ukpga/1978/30` accounting: 122 operations; the two
  Faculty Rules rows and the procedural-exception row emit non-blocking formula
  observations; no new structural operations are synthesized.

This closes the deterministic UK `rule` eId/application-procedure family; it
does not resolve the independent missing `anaw/2019/4` source acquisition or
promote application/extent overlays into text-state mutations.

### v380 UK Interpretation Act section-application formulas (2026-08-13)

Four remaining blocking rows in the archived `ukpga/1978/30` account were
service-of-documents provisions that explicitly say section 7 of the
Interpretation Act 1978 applies ``in its application to`` the host section or
paragraph.  They are applicability language, not amendments to section 7 or to
the affected Act's printed text.  The canonical application recognizer now
owns the bounded production
`section 7 of the Interpretation Act 1978 ... in its application to`; its
bounded lazy bridge admits official parenthetical citations such as ``(c. 30)``
without scanning beyond a clause.  Mixed clauses carrying an explicit
substitution/insert/repeal token remain on the typed action/residual lane.

The archive-backed effects
`key-2c20fee6409fddf35ca431802cf534a0`,
`key-11dc8cd279f621d8bbf7b2fe89ed3f32`,
`key-f3a5136d5e4306356152689f5c23e0b7`, and
`key-fc09b11b8c615e1a64ee5d8bc37ca021` now emit only the nonblocking
`uk_effect_application_overlay_no_textual_action_observed` record with
`uk_application_formula:interpretation_act_application`; no replay operations
are synthesized.  The separate `uksi/2000/1341` article-2 residual remains
blocking because its source is an unrelated definitions article with no typed
application witness; it is preserved for adjudication rather than silenced.

Evidence and gates:

- application-formula synthetic/compiler suite: 23 passed;
- archive-backed four-row section-application regression: passed;
- source-adjudication classification witness and regex safety gate: passed;
- full source-text-only accounting after this family: pending refresh.

This closes the deterministic section-7 application family; it does not infer
authority from a generic definitions article or broaden applicability overlays
into text-state mutations.

### v381 UK definitions-article/source-target residual ownership (2026-08-13)

The final blocking row in the refreshed ukpga/1978/30 source-first account is
key-8c7fedf221d844e23abe1d2490000065 (uksi/2000/1341, art. 2, affected Act).
Its official source is a real Order definitions article beginning
"In this Order, unless the contrary intention appears" and containing only
means definitions; it has no typed amendment or application formula. The
effect feed nevertheless claims an Act-wide affected target. This is not
authority to mutate the Interpretation Act and is not a missing replay regex.

The source-adjudication layer now classifies this narrow P1/article/rule shape
as definition_article_source_without_action and maps it to the explicit
source-insufficient frontier rule
uk_manual_frontier_definition_article_source_insufficient. The blocking
uk_effect_lowering_no_supported_action_rejected remains conserved; only the
residual ownership is refined, so strict mode still prevents replay until the
effect/source relationship is reconciled.

Evidence and gates:

- synthetic pathology and manual-frontier witnesses: 2 passed;
- all prior v380 application, archive, regex, Ruff, Ty, and byte-compile gates
  remain green;
- refreshed full source-text-only account: 122 operations, one blocking row,
  now named as the definitions-article/source-target residual.

This closes the deterministic classification for the remaining canary residual;
it does not invent an Act-wide mutation from an unrelated definitions article.

### v440 UK duplicate effect applied-status refreshes are conserved (2026-08-13)

The source-first ``ukpga/2022/32`` account exposed three duplicate effect ids
whose archived page history carried the same action, target, affecting source,
and payload identity twice: an earlier ``Applied=false`` row and a later
``Applied=true`` row with the concrete in-force status.  Treating every
fingerprint difference as an unresolved conflict withheld already-effective
source-backed amendments and left three blocking acquisition receipts.

The feed normalizer now has one narrow, typed refresh lane.  It admits exactly
two rows when the source/action/target fingerprint is identical, the status
advances false→true, the feed timestamp does not regress, and every prior
in-force date/prospectivity row is preserved without an applied-status
regression.  The earlier row is retained as a supersession witness, the applied
row survives into the ordinary compile path, and a nonblocking
``uk_effect_feed_duplicate_effect_id_applied_refresh_recorded`` receipt carries
both physical row indexes.  Different action/target/payload variants,
in-force regressions, and multi-way groups remain the existing blocking
conflict lane.

Evidence and gates:

- synthetic refresh, target-conflict, and in-force-status-regression witnesses;
- real archive-backed ``ukpga/2022/32`` feed regression: all three motivating
  ids retain their applied variants and no longer produce conflict receipts;
- source-first canary: effect rows 813→816, operations 18→21, three expected
  source-backed amendments admitted, and the 46 feed observations are now
  43 semantic deduplications plus 3 typed refresh receipts; replay remains
  99.9% commenced EID with zero blocking lowering residuals;
- focused feed + UK schedule suite: 1,517 passed; targeted Ruff and Ty green;
  the new rule is cataloged and no oracle or live-text authority was used.

### v441 UK savings-note repeal-table residual is source/feed-owned (2026-08-13)

The archived ``ukpga/1970/9`` residual
``key-e735896d09388e44fac75ee92a98deb5`` is not a missing two-column table
selector.  Its feed reference is ``Sch. 18 Pt. 6(3) Note 2``: the savings note
attached to the Profit-related-pay repeal group.  The extracted source
schedule contains the parent ``(3)`` extent row, which names two table entries,
but the effect's addressed source component is the later Note 2.  Borrowing
the nearby row would therefore cross the source/feed boundary and apply an
unconditional text delete under a savings-qualified reference.

The source-adjudication classifier now carries the affecting-provisions
coordinate into its evidence-only frontier decision and names this exact
shape ``uk_manual_frontier_savings_references_qualified_repeal_candidate``.
Lowering remains unchanged and emits the blocking
``uk_effect_repeal_table_quoted_words_text_repeal_unresolved`` receipt; no
operation, oracle text, or live-table scan is promoted.  The existing
synthetic negative and a production archive-backed compile/classification
witness pin the distinction.

Evidence and gates:

- source-owned table negative: the savings-note effect remains at zero ops;
- archive-backed ``ukpga/1970/9`` witness preserves the blocking lowering
  receipt and the named manual frontier;
- source-adjudication and source-owned table tests pass; the full affected
  gate is green (tools/debug 883 passed, UK shard 6,126 passed/3 skipped,
  boundary 47 passed, Ruff/Ty, ownership, and release hygiene);
- this is a classification closure, not a claim that the savings condition is
  mechanically replayable.

### v382 UK case-only source-parent target normalization (2026-08-13)

Seven archived `ukpga/1970/9` paragraph-insert rows were blocked by a
representation-only mismatch: the source-parent carrier preserved publisher
display labels such as `9A`, `12AC`, `59E`, and `107A`, while the affected-target
parser's canonical `LegalAddress` stored those labels case-insensitively.  The
typed single-label paragraph lowerer now admits this difference only after its
normal scope check reports `typed_target_carrier_scope_mismatch` and a dedicated
case-folded coordinate proof confirms identical path kinds, labels, prefix
length, and root.  It retains the canonical parsed target and emits the
nonblocking `after_paragraph_insert_single_label_target_case_normalized`
observation with both source and canonical parent paths.  Different labels,
levels, roots, or malformed carriers continue to block; no path-only widening
or raw-text fallback is introduced.

The archive-backed regression covers all seven motivating rows:
`key-f9ed5eed1dc922ce56104adf03e7e2a6`,
`key-575a4f3776c235e15aa4643735bf862f`,
`key-8d6a27f97b0ab170c0c7e32dfa2de706`,
`key-af51e1e002b94b7b29a220e718f6f147`,
`key-38f3586dc9ff4fcd5ec7a9b9b04d28bd`,
`key-46e92a5236ed36d25d160947a7443e89`, and
`key-ed5fddaa095821d17603aeb82435a247`.  All lower to one typed operation,
emit the named observation, and have no blocking lowering residual.  A bounded
real-corpus rescan reduced the paragraph-insert blocking set from 22 to 15:
the seven case-only rows are closed; 13 missing-payload rows and two
unsupported-action rows remain conserved for the next source-family tranche.

Evidence and gates:

- synthetic and archive-backed case-normalization regression: 11 passed;
- bounded 1970/9 paragraph-insert rescan: seven former scope-mismatch rows
  resolved, 15 independent blocking residuals retained;
- targeted Ruff/Ty/byte-compile gates: green; the subsequent full affected UK
  gate passed (6,022 tests, 3 skipped).

This closes the deterministic case-only carrier spelling family; it does not
authorize a different target, root, or structural scope and does not claim the
remaining source-missing/action residuals are compiler bugs.

### v383 UK compound lettered quoted-anchor overlap ownership (2026-08-13)

The empty-effect-type compound quoted-anchor family exposed a canonical parser
overlap: the broad nested-payload recognizer consumed the following sibling's
``and b after ...`` instruction inside the first replacement, producing a third
text patch for a source paragraph that proves exactly two lettered patches.  The
recognizer now rejects that bounded continuation (including ``at the end`` and
``before`` siblings) only when the source itself is the typed compound-lettered
production; the independent quoted and end-anchored fragments remain owned by
their canonical rules.  This is a
parser-level overlap correction, not a replay deduplication or a count-based
drop, and nested quotes in a non-compound payload remain supported.

Evidence and gates:

- canonical parser positive overlap witnesses (after and at-end siblings) and
  production empty-type compile regressions: 4 passed;
- compound parser/schedule shard, including negative target and nested-payload
  variants: 4 passed;
- targeted Ruff/Ty/byte-compile gate: green; the subsequent full affected UK
  gate passed (6,022 tests, 3 skipped).

This closes the deterministic compound-fragment overlap; it does not broaden
quoted text patches or infer a target when the source's lettered scope is not
proved.

### v384 UK definition-entry occurrence qualifier preservation (2026-08-13)

An explicit source clause such as ``in the definition of “body of persons” for
“or”, in the second place it appears (before “society”), substitute “and”`` was
being claimed by the broad named-definition carrier before the canonical quoted
fragment parser could bind its occurrence.  The resulting definition sentinel
would replace every matching ``or`` in the entry, silently dropping the
second-place/before qualifier.  The definition-entry parser now defers only
these occurrence-qualified substitutions (including the bounded parenthetical
before-anchor spelling) to the canonical fragment parser, which preserves
`occurrence=2`; unqualified named-definition substitutions retain their typed
definition ownership and target refinement.

Evidence and gates:

- ordinal occurrence, named-definition block insertion, and definition anchor
  comma/substitution regressions: 3 passed;
- targeted parser/lowering ownership gates: green; the subsequent full affected
  UK gate passed (6,022 tests, 3 skipped).

This closes the deterministic occurrence-scope ownership gap; it does not
broaden definition targets or infer an occurrence where the source does not
state one.

### v385 UK amendment-program admission order and typed-carrier identity (2026-08-13)

The existing UK amendment-program projection recorded semantic operation keys
and dependency edges, but its accepted lane was key-sorted rather than a
dependency-topological order.  That made the evidence report weaker than the
ordering it claimed to explain.  The projection now computes a deterministic
Kahn order over admitted keys (semantic-key tie-break only), emits a typed
coverage account, and preserves a blocking missing-target-version conflict.
The dependency family now includes MOVE destination edits and compares
rootless legacy body addresses with explicit ``root="body"`` addresses while
keeping supplements isolated.

The operation digest and projection now retain typed anchor, text-patch,
applicability, parameter-update, and text-split carriers.  These fields remain
evidence/projection only; the existing replay preparation and apply seams stay
the sole execution owners.  Input permutation therefore cannot change the
program account root or admitted dependency order, and a carrier change cannot
silently collide with the previous operation identity.

Evidence and gates:

- amendment-program and replay-ordering production-path tests: 13 passed;
- carrier-identity, rooted dependency, legacy-body alias, conflict/cycle, and
  conservation witnesses: 12 passed;
- Ruff and Ty checks for the touched UK module/tests: green;
- the full RAM-capped affected gate before the final body-root compatibility
  follow-up: UK shard 6022 passed, 3 skipped; boundary 47 passed; release
  hygiene green.  The follow-up itself has the focused ordering suite green.

This closes the W5 admission-accounting gap.  It does not grant the projection
replay authority, implement UK MOVE execution, or resolve source-missing,
chronology/preimage, temporal, extent, or manual-compilation frontiers.

### v386 UK temporal date ownership and multi-date residuals (2026-08-13)

The observation-only temporal/extent probe selected the first parseable
``InForce`` value whenever any non-prospective date was present.  A feed row
whose prospective witness preceded its real effective date therefore projected
the future date as ``effective_date_owned``, contradicting the typed effect
model (which already selects a non-prospective date) and making the result
depend on source-row order.  The date check now has a named typed carrier,
selects a unique non-prospective candidate independent of prospective-row
ordering, and carries a canonical witness set for every non-empty feed date.

Rows with more than one distinct non-prospective or prospective date are not
given a guessed chronology: they remain ``source_date_ambiguous`` with all
date witnesses and a manual-resolution requirement.  The state-coordinate join
maps this status to ``CONFLICT`` (and keeps the prospective dimension unknown),
while duplicate copies of one date remain resolved.  Invalid companion dates
are likewise retained as ``source_date_unparseable`` instead of being silently
discarded.

Evidence and gates:

- mixed prospective/real date permutation, duplicate-date negative, and
  multi-date frontier witnesses;
- state-coordinate production join marks the multi-date row conflicting;
- focused temporal/coordinate suite: 22 passed; Ruff and Ty clean;
- real archive smoke for ``ukpga/1978/30``: 257 effect dispositions, including
  seven named multi-date ``source_date_ambiguous`` rows whose witnesses are
  retained (no replay mutation or date override was introduced).

This closes the deterministic date-ownership/projection mismatch.  It does not
promote multi-date chronology into replay, resolve staged/partial
commencement, or close the remaining source-chain, extent, savings, expiry, and
manual-compilation frontiers.

### v387 UK source-chain commencement ambiguity propagation (2026-08-13)

The temporal lowerer already emitted the typed
``uk_effect_prospective_affecting_provision_start_date_ambiguous`` finding when
one cited affecting source exposed multiple exact ``RestrictStartDate`` values.
The totality probe did not consume that carrier and instead classified the row
as an unsearched ``prospective_without_date`` residual.  The probe now binds the
existing rule, carries its canonical source-date set and locator, and emits
``source_date_ambiguous``; the state-coordinate join maps that status to
``CONFLICT`` while leaving the prospective dimension unknown.  No source-chain
date is selected and no replay operation is authorized.

Evidence and gates:

- existing effect-temporal ambiguity witness plus probe propagation test;
- production replay-fold guard-liveness test with the ambiguity diagnostic;
- focused temporal/effect/state suite: 37 passed; Ruff and Ty clean;
- full affected gate: 6,029 UK tests passed, 3 skipped; 47 boundary tests,
  ownership, and release hygiene green.

This closes the typed source-chain ambiguity accounting seam.  It does not
resolve the legal chronology of competing commencement dates or promote an
observation into replay authority.

### v388 UK apply-account E1 witness refresh and top-level schedule physical path (2026-08-13)

The current replay head has since repaired the typed appropriate-place
definition carrier, so the earlier R9a no-write candidate
``key-a697998400fb48632eb65388d1fd899e`` now lands with an apply-owned receipt.
The fixed E1 profile therefore retains the independently source-anchored
omitted-child operation ``key-b7ea0bd65f52b7891ee6f381fb46be32`` as its
negative terminal witness, alongside the landed ``key-61b275bd46eec7b3bcca117ab365a3fc``
insert.  The profile remains a read-only qualification over the full current
batch; it does not select away unrelated residual rows or authorize replay.

The production account also exposed a physical-label seam: a whole top-level
repeal targeting typed ``supplements/schedule:1`` removes an enacted node
labelled ``SCHEDULE 1``.  The resolver already proves that unique node, so the
apply seam now records ``uk_replay_target_physical_path_bound`` with the exact
physical path.  This closes the terminal-account footprint residual without
widening the target or suppressing the normalized label witness.

Evidence and gates:

- synthetic top-level schedule-label repeal guard-liveness witness;
- synthetic E1 positive/target-tamper controls and archive-backed E1 production
  qualification (current full batch: 122 operations, with unrelated residuals
  retained outside the two fixed witnesses);
- UK operation-account suite: 20 passed; focused real E1 witness: 1 passed;
- no replay-authority or oracle-alignment changes.

This refreshes the bounded R9b observation profile against the current replay
head.  It does not claim a corpus-wide source/effect crosswalk, and the
remaining independent binding residuals stay outside the fixed profile.

### v389 UK rooted comparison transparent-wrapper identity (2026-08-13)

The collision-total comparison v2 projection still used physical sibling
ordinals as the only identity for unlabeled UK ``crossheading``/``p1group``
wrappers.  A source insertion therefore shifted every later wrapper and
manufactured only-replay/only-oracle rows even when the named section subtree
was unchanged.  The projection now carries a separate evidence-only identity
token: stable labelled descendants and normalized wrapper headings anchor
transparent carriers, while exact-address fallback pairs a wrapper whose own
anchor changed.  The token never becomes a ``LegalAddress`` or replay target.

Repeated anchors remain collision-blocked, and any remaining competing
projection identities at one physical address collapse to one typed collision
row so the causal account cannot emit duplicate comparison keys.  Exact
components, topology, table coordinates, and punctuation remain governed by
the selected comparison profile; this change only makes the join key
source-structure-stable.

Evidence and gates:

- synthetic inserted-sibling witness proves a later section remains one
  ``SAME`` row despite a shifted unlabeled wrapper;
- duplicate transparent anchors remain collision evidence;
- focused rooted-comparison, structural-review, and divergence-account suite:
  59 passed, 4 skipped;
- source-first ``ukpga/1978/30`` production review now has 695 collision-total
  rows (349 only replay, 110 only oracle, 130 exact text/topology differences,
  5 collision rows, 101 same); the causal account partition is conserved with
  zero duplicate/orphan keys;
- targeted Ruff/Ty checks are clean.  Full affected CI is the next gate.

This closes the W0A wrapper-identity/accounting seam only.  It does not align
rooted schedules across compartments, delete exact structural differences, or
turn the comparison/oracle surface into replay authority.

### v390 UK collision-member conservation in the causal account (2026-08-13)

Comparison-v2 correctly withholds duplicate rooted nodes instead of selecting
the first traversal member, but its collision row intentionally carries no
``replay``/``oracle`` surface.  The downstream causal account therefore counted
only the non-colliding surfaces and silently omitted the physical members that
the collision witness had already identified.  Collision rows now carry typed
replay-side and oracle-side member cardinalities; the account projects those
counts into both ``UKDivergenceRow`` and its replay/oracle universe totals.

When both snapshots collide at one rooted key, the legacy collision witness
retains the combined raw-EID evidence while the side counts remain separate.
Address-level collision coalescing aggregates the same fields rather than
truncating them to one representative row.  No member is selected for replay,
and the cardinalities are evidence/projection data only.

Evidence and gates:

- duplicate schedule collision witness now reports two replay and two oracle
  members while retaining empty selected surfaces;
- causal-account production-shaped witness reports replay/oracle universes of
  three (synthetic body root plus two collided schedules), with the counts
  serialized into the account payload and certificate root;
- focused rooted-comparison/divergence-account set: 36 passed;
- full affected gate: 6,036 UK tests passed, 3 skipped; boundary 47 passed;
  shard ownership, Ruff, Ty, and release hygiene green under the 16-GiB
  systemd scope.

This closes one collision-total accounting omission under W0A/W3.  It does not
resolve the collision itself, align rooted schedules, or turn a collision
witness into legal-state or oracle authority.

### v391 UK unparseable temporal-coordinate terminal (2026-08-13)

The state-coordinate join previously mapped the typed temporal disposition
``source_date_unparseable`` to a generic ``UNKNOWN`` terminal.  That erased the
distinction already proved by the source probe: the in-force witness was
present, but no usable date could be parsed.  The coordinate now maps both
``source_date_missing`` and ``source_date_unparseable`` to the closed
``SOURCE_MISSING`` terminal, retains separate temporal and prospective
source-missing reasons, and emits the existing typed coordinate finding for
any source-missing dimension (including extent or a supplied blocked owner).

Evidence and gates:

- production join witness with a malformed in-force date and explicit
  non-temporal owners;
- focused state-coordinate suite: 10 passed;
- targeted Ruff and Ty checks: green.

This closes a temporal terminal/accounting mismatch only.  It does not invent
an effective date, promote source-missing evidence into replay, or resolve the
remaining application, purpose, expiry, savings, and manual frontiers.

### v392 UK unusable extent-witness terminal (2026-08-13)

The coordinate join previously treated malformed effect extent values and
extent values present only on the affected enactment as generic ``UNKNOWN``.
The source probe already distinguishes both shapes from an absent witness;
neither proves the extent on which the affecting instrument operates.  The
join now maps ``extent_witness_unparsed`` and
``extent_witness_only_on_affected_act`` (alongside a wholly missing witness)
to ``SOURCE_MISSING`` and emits the existing coordinate source-missing
finding.  It does not infer an all-territories or affected-act default.

Evidence and gates:

- parametrized production join witnesses for malformed and affected-only
  extent carriers;
- the focused state-coordinate suite and dependent temporal/divergence suite
  remain green;
- no replay or comparison authority changes.

The extent/application/purpose/expiry/savings frontiers remain explicitly
blocked where no typed owner exists.

### v393 UK effect-coordinate blocked-carrier validation (2026-08-13)

``UKEffectCoordinateDisposition`` now validates its dimension enum values and
requires every blocked terminal to carry a non-empty reason.  A
``SOURCE_MISSING`` dimension additionally requires a typed coordinate finding;
the join emits an explicit extent source-missing reason for malformed or
affected-only extent witnesses.  This prevents a caller or persisted fixture
from manufacturing an unexplained blocked coordinate that looks structurally
complete.

Evidence and gates:

- negative constructor witnesses for unexplained ``CONFLICT`` and
  ``SOURCE_MISSING`` carriers;
- focused state-coordinate and dependent temporal/divergence tests;
- no replay-authority or comparison behavior change.

### v394 UK optional-coordinate owner reason conservation (2026-08-13)

The coordinate join accepted typed application/purpose/expiry owner evidence,
but did not project a supplied blocked owner’s terminal or reason into the
effect disposition.  A caller-supplied ``UNKNOWN``/``CONFLICT``/``SOURCE_MISSING``/
``MANUAL_FRONTIER`` owner could therefore fail the disposition constructor when
it was the only blocked dimension, or leave the residual explained only by an
unrelated missing axis.  The join now emits a stable dimension/status reason,
retains the owner’s source reason, and names the explicit application conflict
when a feed territorial-application value meets a non-resolved application
owner.  No blocked owner is promoted to ``RESOLVED`` and no replay authority is
created.

Evidence and gates:

- synthetic purpose-unknown owner witness retains both canonical and source
  reasons;
- feed territorial-application versus blocked owner witness is typed as an
  application conflict with an explicit reason;
- focused state-coordinate, temporal/extent, divergence, rooted replay, and
  apply-seam suites: 66 passed;
- targeted Ruff and Ty checks: green.

### v395 UK commensurability carrier validation (2026-08-13)

``UKCheckpointCommensurability`` now rejects serialized status strings,
malformed non-empty digests, exact results without both coordinate digests, and
blocked results without a reason.  Empty digests remain valid only on the
explicitly blocked/unknown source-missing lane, which is used when one side of
the coordinate was never supplied.  This keeps the comparison gate typed and
prevents a malformed evidence projection from looking comparable; it does not
select a legal state or grant replay authority.

Evidence and gates:

- negative constructor witnesses for status, digest, exact-digest, and
  blocked-reason violations;
- focused state-coordinate suite: 19 passed;
- dependent coordinate/temporal/divergence/structural-review suite: 84 passed,
  4 skipped;
- targeted Ruff and Ty checks: green.

### v396 UK checkpoint and coordinate identity carrier validation (2026-08-13)

The legal-state coordinate waist previously accepted any non-empty checkpoint
account-root text and relied on ``.strip()`` for the top-level statute and
schema fields.  A malformed persisted carrier could therefore look like an
immutable effect-account checkpoint, or raise an untyped attribute failure
before reaching the named validation boundary.  ``UKEffectCheckpoint`` now
requires a lowercase SHA-256 account root and exact text for its source cutoff;
``UKLegalStateCoordinate`` rejects non-text statute IDs and coordinate schema
values before deriving the digest.  The account root remains evidence, not
replay authority, but its identity is now structurally checkable.

Evidence and gates:

- negative constructor witnesses for untyped checkpoint fields, malformed
  account roots, and untyped coordinate identity/schema fields;
- focused state-coordinate suite: 22 passed;
- dependent coordinate/temporal/divergence/structural-review/manifest suite:
  87 passed, 4 skipped;
- targeted Ruff and Ty checks: green.

### v397 UK comparison-row surface/cardinality validation (2026-08-13)

The rooted comparison projection had typed node keys and collision counts, but
``UKComparisonRow`` still allowed a caller to construct an impossible row:
serialized enum values, a collision with a selected replay/oracle surface, a
missing collision witness, or an ``ONLY_REPLAY``/``ONLY_ORACLE`` disposition
without the corresponding side.  The row carrier now validates its key,
disposition, profile, side subjects, collision witness/key, side cardinality
conservation, and disposition-to-surface presence.  Collision rows remain
evidence-only and cannot select a legal surface.

Evidence and gates:

- negative collision-surface and disposition-presence guard-liveness witnesses;
- focused rooted comparison/divergence/structural-review suite: 61 passed,
  4 skipped;
- targeted Ruff and Ty checks: green.

### v398 UK coordinate-manifest carrier validation (2026-08-13)

The JSON decoder already rejected malformed manifest payloads, but callers
could bypass that boundary and construct ``UKCoordinateManifestEntry`` or
``UKCoordinateManifest`` with arbitrary values.  The typed manifest waist now
checks entry identity and coordinate carrier types, rejects non-empty-invalid
lookup IDs with the named manifest error, and refuses untyped entries before
sorting or indexing them.  This keeps projection/CLI input validation from
being the only protection around the legal-state coordinate query.

Evidence and gates:

- negative direct-constructor and lookup guard-liveness witnesses;
- focused manifest/state/rooted-comparison suite: 49 passed;
- targeted Ruff and Ty checks: green.

### v399 UK comparison snapshot identity validation (2026-08-13)

The rooted comparison snapshot constructor previously checked only duplicate
node keys and identity tokens.  It could still receive an untyped statute ID,
foreign-statute node/collision members, duplicate collision keys, or a key
present in both the node and collision lanes.  ``UKComparisonNodeKey`` and
``UKComparisonSnapshot`` now validate exact typed identity, canonicalize the
tuple carriers, and reject those cross-statute/duplicate states before any
comparison map is built.  Collision evidence remains non-authorizing and
collision-total.

Evidence and gates:

- negative key, cross-statute, and duplicate-collision production-constructor
  witnesses;
- focused rooted comparison/divergence/structural-review suite: 63 passed,
  4 skipped;
- targeted Ruff and Ty checks: green.

### v400 UK effect-feed account carrier validation (2026-08-13)

The effect-feed account's source witnesses and account head were evidence
objects, but direct construction still admitted a non-bytes page body,
malformed page/occurrence digests, untyped positions, or a non-hash account
root.  Those defects could survive until a later integrity check and obscure
the source-account boundary.  Page responses, page witnesses, occurrences,
occurrence versions, and ``UKEffectFeedAccountHead`` now validate their exact
typed fields, SHA-256 identities, enum carriers, and tuple member classes at
construction.  This remains evidence-only; ``complete`` and integrity checks
still decide whether a source account is usable.

Evidence and gates:

- negative page-body, page-digest, and account-root production-carrier
  witnesses;
- focused effect-account/state/divergence suite: 60 passed;
- targeted Ruff and Ty checks: green.

### v401 UK effect-generation certificate validation (2026-08-13)

The source-generation certificate was the remaining weak carrier inside the
effect-account waist: direct callers could supply a non-boolean payload flag,
duplicate/zero page witnesses, or non-tuple page/error lanes.  The certificate
now validates its statute identity, optional page-one locator/count, payload
flag, bounded preview text, and sorted positive page/string witness tuples
before ``complete`` is evaluated.  It remains a source completeness witness;
it never authorizes effect parsing or replay by itself.

Evidence and gates:

- negative generation-certificate payload-flag and invalid-page witnesses;
- focused effect-feed/acquisition/accounting suite: 40 passed;
- targeted Ruff and Ty checks: green.

### v402 UK divergence-account evidence carrier validation (2026-08-13)

The source-first divergence account had a strict JSON/projection boundary, but
direct construction of its source witness, node evidence, count, and row
carriers still relied on attribute access and iterable shape.  A caller could
therefore pass a non-text statute id, list-shaped evidence ids, an untyped
comparison key, or a serialized count before the account partition ran.  The
carriers now validate exact key/status/field/tuple types while preserving their
existing conservative hash and evidence checks.  No comparison or replay
authority changes; malformed evidence fails at the account waist.

Evidence and gates:

- negative source-witness, node-evidence, and divergence-count constructor
  witnesses;
- focused divergence/baseline/oracle/rooted-comparison suite: 75 passed,
  1 skipped;
- targeted Ruff and Ty checks: green.

### v403 UK amendment-program carrier validation (2026-08-13)

The W5 amendment-program projection already detected cycles, duplicate
operation identities, and unresolved dependencies, but direct construction of
its operation, edge, conflict, cycle, admission, coverage, and program carriers
could bypass typed address/enum/tuple/count validation.  The program now
rejects untyped or foreign address riders, malformed source spans, non-enum
ordering rules, non-conserved partition member shapes, and non-typed nested
carriers before computing its account root.  This remains an ordering/evidence
projection and never becomes replay authority.

Evidence and gates:

- negative operation-target/identity, admission-partition, and conflict-rule
  production-constructor witnesses;
- focused amendment-program and shared ordering-parity suite: 19 passed;
- targeted Ruff and Ty checks: green.

### v404 UK source-manifestation carrier validation (2026-08-13)

The source-plane manifestation assessment carried root-partition counts and
typed findings, but direct construction could still accept negative or
serialized counts, untyped finding flags, untyped enum/identity fields, or a
list in the finding lane.  ``UKSourceRootCounts``,
``UKSourceManifestationFinding``, and ``UKSourceManifestationAssessment`` now
validate exact scalar, enum, nested-carrier, and tuple shapes before source
quality or replay-base decisions are consumed.  These checks strengthen the
source/evidence waist only: a manifestation assessment remains non-authorizing
and a typed empty legal tree is still distinct from a replayable non-empty base.

Evidence and gates:

- negative root-count, finding-flag, and manifestation-finding production-
  constructor witnesses;
- focused source-state/divergence/amendment-program suite: 75 passed;
- targeted Ruff and Ty checks: green.

### v405 UK source-state carrier validation (2026-08-13)

The legacy source availability, multiple-choice candidate, XML-content, and
XML-acquisition result carriers still accepted serialized enums, negative or
boolean-sized counts, untyped booleans, and list-shaped candidate lanes when
constructed outside the classifier.  These source-plane carriers now enforce
exact enum/scalar/nested-tuple types and non-negative sizes/counts before their
properties or wire projections are used.  The validation does not alter the
classifier's source decisions or grant replay admission; malformed direct
construction fails at the source waist.

Evidence and gates:

- negative source-state, multiple-choice-candidate, XML-content-candidate, and
  XML-acquisition status/parse-error production-constructor witnesses;
- focused source-state suite: 39 passed;
- targeted Ruff and Ty checks: green.

### v406 UK effect-feed duplicate/convergence carrier validation (2026-08-13)

The immutable effect account retained typed page and occurrence rows, but its
convergent acquisition result and duplicate-group evidence could still be
constructed with serialized attempts, list-shaped finding IDs, or malformed
row-index/variant partitions.  ``UKConvergentEffectFeedResult`` and
``UKEffectDuplicateIdGroup`` now validate their account, positive attempt,
finding tuple, duplicate identity, sorted row-index, and positive variant
carriers before convergence or deduplication decisions are consumed.  The
checks remain source/evidence-only and do not promote a partial account to
replay authority.

Evidence and gates:

- negative convergence-result and duplicate-group production-constructor
  witnesses;
- focused effect-feed-account suite: 22 passed;
- targeted Ruff and Ty checks: green.

### v407 UK legacy effect-acquisition carrier validation (2026-08-13)

The legacy XML/feed acquisition seam retained typed exceptions, but direct
construction of table-column recovery and feed-failure witnesses could still
raise an untyped comparison error or carry serialized page/position values.
``UKSourceTableColumnRecovery`` and
``UKEffectsFeedAcquisitionFailure`` now validate exact positive positions,
required source identity/rule text, and bounded textual failure fields at the
source boundary.  This preserves the existing no-overwrite and parse-failure
behavior without making a failure carrier an admission grant.

Evidence and gates:

- negative source-column and acquisition-page production-constructor witnesses;
- focused legacy effects-acquisition suite: 19 passed;
- targeted Ruff and Ty checks: green.

### v408 UK accepted-subset audit carrier validation (2026-08-13)

The checker-derived accepted-subset report validated most inputs in its
builder, but a direct projection caller could still construct an audit with
list-shaped operation/evidence lanes, serialized status, duplicate or unsorted
positional indices, or malformed certificate/account roots.  The finding,
operation-evidence, and audit carriers now validate exact tuple/member/status
types and hash identities at construction; address and receipt carriers remain
independently typed.  This strengthens the publication/checker plane only and
cannot grant replay authority or turn a projection status into an execution
permit.

Evidence and gates:

- negative direct accepted-subset partition/status constructor witnesses;
- focused accepted-subset audit suite: 15 passed;
- targeted Ruff and Ty checks: green.

### v409 UK divergence-account conservation carrier validation (2026-08-13)

The causal divergence account validated individual source/node/row evidence,
but its conservation partition and final account remained weak when directly
constructed: serialized count lanes, untyped row partitions, malformed effect
roots, and invalid account roots could bypass the projection waist.  The
conservation and account carriers now validate non-negative counts, typed
count/row/disposition lanes, exact commensurability/source carriers, and
content-addressed roots before partition or certificate properties are read.
This is projection/evidence validation only; it does not select replay state or
upgrade an oracle claim.

Evidence and gates:

- negative conservation-lane and malformed-account-root production-constructor
  witnesses;
- focused divergence-account suite: 25 passed;
- targeted Ruff and Ty checks: green.

### v410 UK comparison-surface carrier validation (2026-08-13)

The rooted comparison had collision-total keys/rows/snapshots, but direct
projection construction could still admit untyped table-cell coordinates,
surface text fields, collision witnesses, snapshot lists, or coordinate-row
lanes.  ``UKTableCellSurface``, ``UKNodeSurface``,
``UKComparisonCollision``, and ``UKCoordinateComparison`` now validate their
typed projection members and non-negative coordinates; row/snapshot checks no
longer silently coerce lists into semantic tuples.  Comparison remains a
projection-only, non-authorizing surface and exact/canonical/presentation
profiles are unchanged.

Evidence and gates:

- negative surface-cell, snapshot-lane, and coordinate-row constructor
  witnesses;
- focused rooted comparison-v2 suite: 22 passed;
- targeted Ruff and Ty checks: green.

### v411 UK legal-state coordinate carrier validation (2026-08-13)

The coordinate join already rejected malformed enums and hashes, but several
semantic sequence fields still converted arbitrary iterables to tuples at
construction.  That allowed list-shaped evidence references, included-effect
IDs, commensurability dimensions, optional-dimension source refs, or effect
coordinate evidence to cross the legal-state/evidence waist without an
explicit adapter.  The coordinate carriers now require exact tuple lanes while
preserving their existing terminal/reason and commensurability rules; no
dimension default or replay authority is introduced.

Evidence and gates:

- negative list-shaped coordinate/checkpoint/commensurability/effect-evidence
  production-constructor witnesses;
- focused state-coordinate suite: 25 passed;
- targeted Ruff and Ty checks: green.

### v412 UK oracle-suspect evidence carrier validation (2026-08-13)

The oracle/editorial adjudication lane had typed proof checks, but direct
construction of legacy claims, keeper-status witnesses, proof claims, and
validation results could still admit non-text identities, list-shaped receipt
or event lanes, or malformed subject carriers before the proof validator ran.
Those carriers now enforce exact text/enum/subject/tuple/bool shapes while
retaining the legacy claim's deliberately permissive empty-field schema
validation (the validator still emits the named rejected-schema result).  No
claim or proof can grant replay authority; the lane remains comparison-only
and requires exact source/account/coordinate/write evidence.

Evidence and gates:

- negative legacy-claim, keeper-status, proof-subject, and proof-receipt-lane
  production-constructor witnesses;
- focused oracle-suspect suite: 30 passed;
- targeted Ruff and Ty checks: green.

### v413 UK temporal/extent disposition carrier validation (2026-08-13)

The observation-only temporal/extent probe already preserved date and extent
residuals, but its internal date disposition and public effect disposition
could still be constructed with unknown status strings, boolean/negative
witness counts, or list-shaped date-witness lanes.  Those values could cross
the source-effect/coordinate join without a typed terminal.  Both carriers now
validate the closed temporal/extent status sets, exact text/scalar fields, and
tuple witness members; date-owned statuses require an owned date.  The probe
remains observation-only and still preserves source-missing/manual frontiers.

Evidence and gates:

- negative list-lane, unknown-status, and boolean-count production-carrier
  witnesses;
- typed residual construction witness with no replay authority;
- focused temporal/extent suite: 18 passed;
- targeted Ruff and Ty checks: green.

### v414 UK acquisition-frontier carrier validation (2026-08-13)

The source acquisition-frontier classifier was deterministic, but its page and
statute carriers could still be constructed with serialized enums, boolean or
negative size/count values, list-shaped reason/page lanes, or totals that did
not reconcile to the page evidence.  ``UKEffectFeedPageState`` and
``UKAcquisitionFrontierState`` now validate exact enums/scalars/nested tuples,
non-negative counts, unique reasons, and page/count conservation before a
frontier report or diagnostic is projected.  This remains acquisition evidence
only and never promotes a feed to replay authority.

Evidence and gates:

- negative page-size, list-lane, and count-drift production-carrier witnesses;
- focused acquisition-frontier suite: 22 passed;
- targeted Ruff and Ty checks: green.

### v415 UK target-placement witness validation (2026-08-13)

The observation-only insertion-placement probe derived witnesses from typed
mutation events, but its public witness carrier still accepted list-shaped or
malformed tree paths and empty source-target identity.  ``UKInsertionPlacementWitness``
now validates exact text fields, non-root canonical/placed paths, canonical
string path steps, and an optional root parent path before the lineage-gap
observation is emitted.  It remains a projection-only witness: it cannot alias
timeline identity or authorize a replay write.

Evidence and gates:

- negative list-path, root-target, and non-string path-step witnesses;
- focused target-placement probe suite: 6 passed;
- targeted Ruff and Ty checks: green.

### v416 UK replay-preparation conservation carrier validation (2026-08-13)

The UK preparation result carried accepted/rejected operations and positional
provenance for the conserved replay wrapper, but direct construction could
still admit list-shaped operation lanes, foreign adjudication values, duplicate
or boolean input indices, or a rejected-op/adjudication length mismatch.  The
carrier now validates exact tuple/member types, non-negative disjoint input
positions, and aligned rejection witnesses before exposing its filter result.
This strengthens replay conservation only; preparation ordering and apply
authority remain unchanged.

Evidence and gates:

- negative list-lane, boolean-index, and misaligned-rejection witnesses;
- focused ordering/conservation suite: 2 passed;
- targeted Ruff and Ty checks: green.

### v417 UK conserved-apply result carrier validation (2026-08-13)

The conserved UK apply wrapper already checked its filter/conservation report,
but direct construction could still admit list-shaped receipt, audit,
migration, or terminal lanes (or foreign nested values) before callers read the
conserved result.  ``UKApplyResult`` now validates the exact statute/filter/
report carriers and tuple/member types before the conservation assertion.  The
write/evidence lanes remain additive and non-authorizing; replay semantics and
receipt production are unchanged.

Evidence and gates:

- negative untyped receipt/audit/migration/terminal-lane witnesses;
- focused apply-seam/conserved-wrapper suite: 13 passed;
- targeted Ruff and Ty checks: green.

### v418 UK effect-accounting carrier validation (2026-08-13)

The source-effect conservation adapter emitted a typed ``EffectLedger`` and
operation bindings, but direct construction of its final accounting carrier
could still admit list-shaped violations or binding lanes.  ``UKEffectAccounting``
now validates the ledger identity, exact tuple lanes, non-empty violation text,
and typed binding members before disposition counts or cleanliness are read.
This is evidence accounting only and cannot create an operation or promote a
source residual to replay authority.

Evidence and gates:

- negative untyped violation/binding-lane witnesses;
- focused UK effect-accounting suite: 3 passed;
- targeted Ruff and Ty checks: green.

### v419 UK apply-terminal account carrier validation (2026-08-13)

The operation-account builder already diagnosed duplicate/missing terminal
positions, but its final ``UKApplyTerminalAccount`` carrier still accepted
list-shaped terminal/violation lanes or foreign nested terminal values.  The
carrier now validates exact tuple/member types and non-negative input counts
while deliberately retaining duplicate positions as an inspectable account
violation (the builder owns that cross-row check).  This is apply evidence only
and cannot authorize a write.

Evidence and gates:

- negative untyped terminal/violation-lane witnesses;
- production duplicate-position account regression remains conserved;
- focused operation-account suite: 21 passed;
- targeted Ruff and Ty checks: green.

### v420 UK oracle-alignment report carrier validation (2026-08-13)

The oracle-alignment adapter produced typed change/report/result objects, but
direct projection construction could still carry unknown grounding labels,
grounding on matched nodes, list-shaped changes, serialized enum values, or
negative/count-map values.  The alignment carriers now validate exact identity,
classification, enum, scalar, count-map, and tuple-member shapes before the
comparison-only report is serialized.  This does not make alignment a replay
authority; source-first callers still disable it by default.

Evidence and gates:

- negative unknown/matched-grounding, list-lane, and count witnesses;
- focused grounding/alignment suite: 16 passed, 1 skipped;
- targeted Ruff and Ty checks: green.

### v421 UK acquisition report carrier validation (2026-08-13)

The UK acquisition CLI already separated fetched-source reporting from replay
authority, but direct construction of its plan/report carriers still admitted
empty identifiers and URLs, untyped booleans/counts, non-text errors, and
non-dict affecting-event members.  ``UKAcquirePlan`` and ``UKAcquireReport``
now validate those exact scalar and list lanes before serialization.  The
acquisition report remains source/evidence accounting only; these checks do not
promote fetched material to parsed source or legal-state authority.

Evidence and gates:

- negative untyped scalar, empty URL, event-lane, and count witnesses;
- focused acquisition suite: 35 passed;
- targeted Ruff and Ty checks: green.

### v422 UK PDF acquisition carrier validation (2026-08-13)

The historical PDF-only source lane already retained embedded PDF locators and
bounded crawl summaries, but its alternative, per-statute, sample, worklist,
and crawl carriers could still be constructed with empty identities,
boolean/negative byte counts, list-shaped report lanes, or foreign nested
values.  These carriers now validate exact source/evidence shapes before
serialization.  The PDF lane remains lower-authority acquisition evidence and
cannot promote a blob to parsed legal state or replay authority.

Evidence and gates:

- negative untyped URL/date/size, report scalar, sample/worklist, and crawl
  lane witnesses;
- focused PDF grammar/acquisition suite: 20 passed;
- related PDF source-gap/marginal-note suite: 14 passed, 1 skipped;
- targeted Ruff and Ty checks: green.

### v423 UK affecting-source prefetch carrier validation (2026-08-13)

The affecting-source prefetch seam already retained every acquisition event,
but its tuple-unpackable summary could still be directly built with
boolean/negative counters, list-shaped event lanes, or foreign event members.
``UKPrefetchReport`` now validates those exact acquisition-account shapes
before CLI projection.  Event dictionaries remain diagnostic evidence only;
prefetch success or a cached source never becomes replay authorization.

Evidence and gates:

- negative counter, boolean-counter, list-lane, and foreign-event witnesses;
- focused UK tooling defaults suite: 71 passed;
- targeted Ruff and Ty checks: green.

### v424 UK enacted-base source-lane validation (2026-08-13)

The enacted-base chokepoint already attributed XML versus PDF fallback and
PDF extraction failures, but direct construction could still carry an unknown
source lane, an XML result with PDF status, or a PDF result with no status.
``EnactedBaseResult`` now validates the exact IR carrier and source-lane/status
relationship before replay drivers consume it.  This preserves the empty-base
failure attribution and keeps the PDF lane a qualified source witness rather
than an implicit replay grant.

Evidence and gates:

- negative unknown-lane, mismatched-status, missing-status, and foreign-base
  witnesses;
- focused enacted-base loader suite: 5 passed;
- targeted Ruff and Ty checks: green.

### v425 UK PDF replay-base provenance guard (2026-08-13)

The PDF-to-replay-base adapter accepted caller metadata after establishing its
PDF source lane, so an arbitrary ``extra_metadata`` mapping could overwrite
``source_lane``, ``version_label``, or ``source_ref`` and falsify provenance.
The adapter now rejects those protected overrides under the named
``uk_pdf_replay_base.provenance_override_rejected`` rule while retaining
non-authority metadata such as the PDF locator.  The PDF base remains a
lower-authority source witness and cannot disguise itself as XML.

Evidence and gates:

- production adapter test for source-lane override rejection;
- PDF replay-base plus enacted-loader suite: 17 passed, 1 skipped;
- targeted Ruff and Ty checks: green.

### v426 UK rule-catalog closure for source/provenance findings (2026-08-13)

The affected gate exposed two catalog drift classes introduced by the recent
source-lane work: the new PDF provenance rejection rule had no believed-spec,
and the existing definition-article source-insufficient frontier was emitted
but uncataloged.  The definition-article replay recovery now also has a named
module-level rule constant, so its catalog entry is discoverable rather than a
dead literal.  Both findings are now represented in the governed UK catalog;
no replay behavior was broadened.

Evidence and gates:

- production catalog discovery/anti-dead-entry suite: 5 passed;
- targeted Ruff and Ty checks: green;
- prior affected-gate failure reproduced and closed (two catalog assertions).

### v427 UK PDF/source-lane affected gate closure (2026-08-13)

The complete affected gate for the PDF/acquisition/source-lane tranche passed
after the catalog repair.  Whole-tree Ruff and Ty, shard ownership, boundary
guards, release hygiene, the tools shard, and the full UK shard were green;
the UK shard completed rather than timing out at its former 88% stall.  This
is a change-scoped gate only and does not certify the entire UK corpus.

Evidence and gates:

- tools shard: 883 passed, 5 skipped, 2 xpassed;
- UK shard: 6099 passed, 3 skipped;
- release hygiene and boundary: green;
- final marker: ``=== SHARDED CI GREEN ===``.

### v428 UK apply-observation state-head cache (2026-08-13)

The first current-tree source-first canary reached the complete typed account
but exposed a deterministic performance gap in the apply observation seam:
each operation recomputed a full ``IRStatute.to_jsonable_dict()`` commitment for
both sides of the transition.  Because UK replay is an immutable copy-on-write
fold, the previous operation's after-state is the next operation's exact
before-state.  The new core ``StateHeadCache`` memoizes only the two active
immutable state objects and is threaded through the UK seam, operation outcome,
and independent operation-observation capture.  It changes no state, receipt,
boundary, or comparison semantics and cannot retain an entire replay history.

Evidence and gates:

- production-shaped sequential ``apply_op`` witness proves identical before /
  after commitments across the cache seam;
- cache unit witnesses prove canonical-hash equality, identity reuse, and a
  two-entry retention bound;
- focused observation/calculus/checker/UK COW set: 41 passed;
- the source-first ``ukpga/2020/17`` canary now completes under the bounded
  16-GiB systemd scope and writes a current v2 dossier.  Its status remains
  correctly blocked by missing coordinate/effect-dimension proof, not by the
  former observation hashing stall.

This closes an algorithmic observation-accounting gap only.  The cache is
evidence plumbing, never replay authority; temporal/application/purpose,
savings, and source-account frontiers remain explicitly blocked.

### v429 UK apply-observation cache integration gate (2026-08-13)

The full UK shard was rerun after the state-head cache landed: 6,099 tests
passed and 3 were skipped.  The cache therefore preserves the existing UK
replay, receipt, and source-account behavior across the complete jurisdiction
test lane.  The directly affected core/apply shard reached 1,029 passing tests
before stopping on two unrelated Finland saved-campaign kernel-hash fixtures;
the fixtures' committed digests do not match their current kernel files and no
worktree changes were produced.  A serial rerun of the Finland pilot-account
module likewise remains blocked by its existing live-candidate qualification
fixture (162 setup errors), outside this tranche.

No UK failure or cache semantic regression was observed.  The source-first
canary remains intentionally non-assurance-eligible until its typed legal-state
coordinate and effect-dimension source frontiers close.

### v430 UK operation-account qualification recheck (2026-08-13)

Two isolated UK commits from the sibling integration checkout were imported
after review; the dirty divergent Finland branch was not merged.  The fixed E1
witness qualification now rechecks its source effect identity, action, target,
terminal status, and unique input positions on the caller-provided carrier.
The general operation account also rechecks terminal population/ownership and
requires an effect binding's identity and digest to agree with its retained
source occurrence.  These are evidence-account validations only: they cannot
create replay operations or promote a candidate.

Evidence and gates:

- ``tests/test_uk_operation_account.py``: 24 passed;
- targeted Ruff and Ty: green;
- imported commits: ``49e632dc7`` and ``7940df4ef``.

The source/effect/account frontiers remain explicit; no oracle alignment or
replay authority was widened.

### v431 UK source-root table lookup cache (2026-08-13)

The table-selector source recovery helper previously walked the complete
affecting-act XML root for every exact ``id`` lookup.  It now reuses the
existing root-scoped duplicate-preserving ``id``/``eId`` index owned by
``table_sources`` while retaining the old exact-``id`` match rule and
document-order behavior.  Duplicate buckets remain evidence requiring the
caller’s existing uniqueness proof; this is acquisition/source lookup only and
cannot authorize a replay target.

Evidence and gates:

- exact-id versus eId-only and duplicate-order regressions;
- table-selector performance/behavior set: 25 passed;
- targeted Ruff and Ty: green;
- adapted sibling commit: ``cfe32b9fc``.

The source-root cache remains covered by explicit lifecycle eviction; no
additional source-root retention or replay fallback was introduced.

The full UK integration shard was rerun after the imported account and lookup
changes: 6,108 passed and 3 skipped.  This is the current jurisdiction gate
for the checkpoint; it does not alter the separate Finland saved-fixture
failures recorded in v429.

### v432 current-tree source-first canary (2026-08-13)

The source-first ``ukpga/2020/17`` canary was refreshed against clean commit
``6dac6d50a`` under the bounded 16-GiB systemd scope.  It completed normally
and produced one accounted causal dossier with 22,297 comparison rows;
source/replay partitioning remains exact (``partition_ok=true``) and the
immutable account roots are stable (causal root
``a656fe704851db249eaf3034882ea88309d77217df4dda58a4e3c370d9763ebb``, effect
root ``46a07145fd2c966c528a2832baeccf719d784df49ca5f66a67254fd346a58e59``).

Assurance remains correctly blocked, not silently upgraded: all rows carry the
typed ``coordinate_noncommensurate`` terminal because no exact coordinate
manifest was supplied, and the effect account/optional coordinate dimensions
remain source-frontier blockers.  This confirms the cache removed the former
observation-hashing stall without changing the account or blocker semantics.

### v433 UK imported account/population and source-local cache closure (2026-08-13)

The fixed E1 witness qualification now rejects forged carriers
whose selected rows are outside the input population, while the source-local
instruction-text helper is memoized on the existing root-scoped cache and is
explicitly evicted with its XML root. The first change hardens evidence
qualification; the second removes repeated source-tree walks without changing
source interpretation or replay authority.

Evidence and gates:

- operation-account plus source-root lifecycle set: 53 passed;
- targeted Ruff and Ty: green;
- full UK shard after both changes: 6,109 passed, 3 skipped;
- imported commits: ``8061d1a88`` and ``765dd2212``.

No source/action/target semantics were widened.  Coordinate, effect-account,
and manual-compilation frontiers remain typed and blocking where their owners
are absent.

### v434 UK table-row probe prefilter (2026-08-13)

The table-row lowering hot path previously invoked the full source-tree row
selector for every `INSERT`, including ordinary word-level insertions that
cannot carry table geometry.  A bounded surface prefilter now routes only
table/entry/column/row construction markers or typed `BlockAmendment` /
`InlineAmendment` payloads to that optional probe.  The existing typed selector
still owns every admission, target, payload, source witness, and geometry
decision; a false prefilter result only skips the probe and leaves the generic
lowering lanes unchanged.

Evidence and gates:

- synthetic production-shaped prefilter positive/negative witnesses: 18 passed
  in `tests/test_uk_table_sources_perf.py`;
- targeted Ruff and Ty: green;
- source/action semantics and replay authority are unchanged; the table
  selector remains the sole authorizer.

### v435 UK definition-entry preimage frontier classification (2026-08-13)

The source-first canary still contains a small set of blocking synthetic
definition-entry selectors whose named target is absent from the selected
enacted manifestation.  The replay miss classifier now distinguishes that
chronology/source-preimage frontier (`definition_entry_preimage_absent`) from a
live definition term whose prose shape is not owned by the canonical rewrite
recognizer (`definition_entry_selector_unresolved`).  Both remain the existing
blocking `uk_replay_text_match_synthetic_selector_gap`; the new value is a
bounded source-shape witness only and cannot widen target scope or authorize a
fallback mutation.

Evidence and gates:

- absent-definition and live-term production-shaped negative witnesses;
- targeted replay-adjudication tests and source-first residual inspection;
- replay behavior, strict blocking, and conservation unchanged.

### v436 UK ambiguous text-preimage chains are conserved (2026-08-13)

The replay preparation seam previously emitted a blocking observation for a
same-target exact text-patch preimage graph with a branch or cycle, but still
left every operation in caller order.  That made the observation non-authority
while allowing the very input-order precedence that the finding described.
Preparation now classifies the graph by physical input position, rejects every
member of an ambiguous/cyclic group with one aligned typed adjudication, and
reorders unique exact chains through the canonical lowering helper before the
remaining dependency graph is topologically ordered.  Duplicate effect IDs
remain position-accounted rather than being collapsed.

Evidence and gates:

- production-shaped branch witness: three operations, zero writes, zero
  mutation events, three conserved blocking adjudications;
- unique-chain production witness still orders the earlier preimage first;
- focused replay/adjudication and source-classification tests: 433 + 19
  passing;
- targeted Ruff and Ty: green; the new rule is cataloged and classified as a
  source-shape residual (`uk_text_patch_preimage_chain_gap`).

This closes an ordering-authority gap only.  It does not infer a winner for a
branching chain; those source programs remain explicitly blocked until a
typed source ordering or claim exists.

### v437 UK sparse extraction-index traversal (2026-08-13)

The cached UK provision-extraction context now keeps its parent-map traversal
unchanged (including comments and processing instructions) while using a
libxml2 XPath selector for the sparse ``id``/``Id`` population that can enter
the exact and sequence indexes. This is a bounded traversal optimization,
not a new address or identity rule: document order, first-wins duplicate
ownership, and the historical exclusion of ``eId`` from these maps remain
explicitly tested.

Evidence and gates:

- extraction-context cache and selector contract: 8 passed;
- targeted Ruff and Ty: green;
- duplicate, uppercase, ``eId``-only, nested-ID, and metadata-node witnesses
  preserve the prior map/parent contracts;
- no source/action/target semantics or replay authority changed.

The appropriate-place table-entry witness in ``ukpga/2020/17`` remains a
typed manual-compilation frontier: source text supplies rows but no ordering
anchor or authored claim, so replay correctly remains blocked rather than
inferring a live table position.

### v439 UK mixed body/heading all-occurrence substitutions are source-complete (2026-08-13)

The canonical UK substitution recognizer previously missed the archived form
``for “retained EU” (in each place it appears, including the heading)
substitute “assimilated”``.  Its parenthesized all-occurrences recognizer only
treated ``in the heading`` as heading evidence, so the deterministic
``ukpga/2023/28`` Sch. 2 para. 11(4) operation was left as the blocking
``uk_effect_overlap_substitution_unlowered`` residual.  The parser now admits
the equivalent ``including (in) the heading`` wording into the existing typed
mixed body/heading rule.  An explicit ``except in the heading`` remains an
exclusion and is not promoted into that family.

Evidence and gates:

- parser positive and negative witnesses: 288 UK NLP parser tests pass;
- real archive-backed compile → replay witness in
  ``tests/test_uk_2023_28_source_first.py``: section 17 body and heading both
  change from ``retained EU`` to ``assimilated``;
- source-first ``ukpga/2023/28`` bench: 99.5% enacted, 100.0% replay, six
  operations (previously five), and the one blocking overlap residual is gone;
  the 189 typed lowering records remain conserved and nonblocking;
- targeted Ruff and Ty are green; no new rule id or authority path was added.

### v438 UK one-sided comparison collisions remain total (2026-08-13)

The rooted comparison engine previously treated a key colliding on only one
side as if the other side's ordinary surface could be selected into the
collision row.  That violated the typed collision carrier and crashed the
production source-first baseline when a replay collision met one keeper node.
Collision rows now select no surface on either side, aggregate the ambiguous
members plus the one non-collision counterpart, and exclude that key from the
subsequent identity join so it cannot be counted twice.

Evidence and gates:

- synthetic one-sided collision witness: replay cardinality 2, oracle
  counterpart cardinality 1, no selected surfaces, stable raw-EID witnesses;
- refreshed source-first modern baseline for ``ukpga/2020/17``, ``ukpga/2021/11``,
  ``ukpga/2022/32``, ``ukpga/2023/28``, and ``ukpga/2023/41`` completed without
  comparison exceptions;
- all five accounts report exact source/replay partitioning, no conservation
  violations, and zero collision rows with selected structural surfaces;
- the comparison owner remains projection-only: no replay target, operation,
  or oracle authority changed.

### v442 UK heading-to-that-section comma production (2026-08-13)

The bounded heading-facet recognizer already owned the source production
``For the heading to that section substitute ...`` but did not accept the
official CLML spelling with a comma after ``section``.  One real
``ukpga/2006/52`` effect therefore remained a blocking
``uk_effect_heading_only_ref_rejected`` row even though the source named the
heading facet, the replacement text, and the affected section exactly.

The canonical heading recognizer now permits only that punctuation in the
existing ``for the heading ... substitute`` production.  It emits the same
typed ``TEXT_ALL`` heading-facet patch, preserves the explicit heading target,
and does not alter body text or target scope.  Unqualified heading mentions,
missing substitution payloads, and deictic sidenote inserts remain rejected.

Evidence and gates:

- synthetic comma-shape recognizer and production lowering witness;
- archive-backed effect ``key-7bea8f382e147b299a208912598794f8`` from
  ``ukpga/2011/18`` against ``ukpga/2006/52`` now lowers to one rooted
  ``section:332`` heading replacement with no blocking lowering receipt;
- focused heading/schedule tests: 9 passed;
- bounded source-first ``ukpga/2006/52`` rescan: operations 1120→1121 and
  blocking lowering residuals 18→17; all unrelated repeal-table,
  appropriate-place, source-payload, schedule-note, and cross-heading
  frontiers remain conserved;
- targeted Ruff/Ty and the subsequent affected UK gate are required before
  this checkpoint is considered closed.

This closes one source-complete punctuation variant only.  It does not widen
heading targets, infer body mutations, or turn the remaining manual/source
frontiers into replay authority.

### v443 UK scoped omission-child context and plural section references (2026-08-13)

The source-first ``ukpga/2006/52`` account exposed a deterministic extraction
seam in ``ukpga/2012/10`` Sch. 10 para. 41(2)(a): the selected ``P3`` carried
only ``a the reference to sections 181 and 182 ...`` while its immediate
``P2para`` supplied the authored ``In section 196 ..., omit—`` lead-in.  The
generic parent-context recovery intentionally did not run for omission
effects, and the canonical section-reference recognizer only accepted a
singular reference, leaving a blocking source-payload residual.

The omission lane now admits only the exact text before the selected child in
its immediate source parent when that prefix ends a typed omission list
introducer (dash/colon).  It never reads a broader ancestor or sibling row.
The canonical parser extends the same section-reference repeal family with a
bounded ``sections N and M``/comma-list production, stopping before an Act
qualifier or punctuation.  Replay therefore emits one ordinary typed text
delete with the existing rule id; no target or action family was broadened.

Evidence and gates:

- synthetic positive witness proves the parent prefix is scoped and the
  sibling payload is absent from the augmented source; a later sibling remains
  blocking rather than inheriting the first item's instruction;
- parser positive/negative witnesses cover plural references and the missing
  ``to`` near-miss;
- archive-backed effect ``key-abab624f663669f1a954e1d91a5bb1d8`` now lowers to
  one ``TEXT_PATCH`` deleting ``sections 181 and 182`` with the nonblocking
  ``uk_effect_source_payload_instruction_context_augmented`` observation;
- focused augmentation/parser suite: 295 passed;
- the bounded ``ukpga/2006/52`` source-first account moved from 17 to 16
  blocking residuals (operations 1121→1122); all unrelated table, savings,
  appropriate-place, schedule-note, and cross-heading frontiers remain
  conserved.
- affected gate after the table-lane guard: Ruff, Ty, ownership, 47 boundary
  tests, 6,133 UK tests (3 skipped), and release hygiene all green.

This is a source-complete omission-list carrier, not a generic parent-text
fallback: non-first children, detached elements, and parents without an
explicit list introducer remain rejected.

### v444 UK ``each of the following places`` substitution production (2026-08-14)

The source-first ``ukpga/2006/52`` account exposed one deterministic child
context in Armed Forces Commissioner Act 2025 Sch. 2 para. 11(e), effect
``key-e73a83dad721e08915360140e89aedaa``.  The selected ``P3`` contains only
``section 340K(2);`` while its immediate parent owns the complete instruction:
``In each of the following places, for “Ombudsman” substitute “Commissioner”—``.
The former parent-list recognizer accepted ``In the following
provisions/enactments`` but did not model the equivalent ``each of the
following places/provisions`` production, leaving a blocking
``uk_effect_source_payload_without_instruction_context_rejected`` row.

The canonical typed parent-list substitution recognizer now accepts only that
bounded phrase-family variant and reuses the existing
``uk_effect_source_parent_following_provisions_substitution_text_patch`` rule.
The child remains target-only; the nearest parent supplies the two quoted
strings; target resolution still comes from the effect's ``s. 340K(2)``
metadata.  No body/schedule widening, raw-text replay fallback, or sibling
inheritance was added.

Evidence and gates:

- synthetic production-path witness lowers the child to one ``TEXT_PATCH``
  (``Ombudsman`` → ``Commissioner``) at ``section:340k/subsection:2`` and
  emits the existing nonblocking source-context observation;
- archive-backed witness ``key-e73a83dad721e08915360140e89aedaa`` now lowers
  with the same typed operation and no blocking lowering record;
- bounded source-first ``ukpga/2006/52`` rescan moved operations 1122→1123
  and blocking residuals 16→15; the previous repeal-table, savings,
  appropriate-place, schedule-note, overlap, and crossheading frontiers
  remain conserved;
- focused synthetic and archive tests are green.  The affected UK gate and
  targeted Ruff/Ty checks remain the closure gate for this checkpoint.

This closes one source-complete parent-list wording variant.  It does not
claim that the target's intermediate amendment chain is present in the
enacted base; replay still requires that chain or an owned source claim.

### v445 UK standalone definition-child omission production (2026-08-14)

The source-first ``ukpga/2006/52`` account exposed a deterministic child
omission in effect ``key-9b47675258355d79ad17aff1bfa5b30c`` (UKPGA/2020/17
Sch. 25 para. 78(3)(b)).  The selected CLML child contains only ``b omit
paragraph (ea);`` while its immediate definition parent supplies the typed
lead-in ``In the definition of “custodial sentence”—``.  The canonical
fragment parser handled this generic omission only inside a larger leading
substitution parse, so the standalone child remained a blocking
``overlap_substitution_parse_failed`` residual.

The canonical omission recognizer now owns a bounded ``omit paragraph(s)``
label-list production for standalone child fragments.  It accepts only
alphanumeric labels in parentheses, comma/``and``/``&`` lists, and terminal
punctuation; definition and schedule-entry contexts remain on their
specialized typed lanes.  Definition-context normalization therefore lowers
the child to the existing typed
``TEXT_DEFINITION_CHILD_PARAGRAPH_custodial sentence<US>ea`` selector, with
no parent/sibling payload widening and no raw-text replay fallback.

Evidence and gates:

- synthetic parser witnesses cover the standalone positive and nearby
  non-omission negative shape; the existing definition-connector and
  schedule-entry omission tests remain green;
- archive-backed witness ``key-9b47675258355d79ad17aff1bfa5b30c`` now lowers
  to one ``TEXT_PATCH`` deleting paragraph ``(ea)`` under section 374, with
  the typed ``uk_effect_definition_child_repeal_text_patch`` provenance and
  no blocking lowering record;
- bounded source-first ``ukpga/2006/52`` rescan moved operations 1123→1124
  and blocking residuals 15→14; the remaining table, instruction-payload,
  appropriate-place, savings, schedule-note, and cross-heading frontiers
  remain conserved;
- focused parser and archive schedule tests are green; targeted Ruff/Ty and
  the UK source-cache/lifecycle gates are the closure checks for this
  checkpoint.

This closes one source-complete definition-child omission family.  It does
not authorize generic omission text to mutate an arbitrary section: the
definition term and target binding must still be owned by the typed source
context and normalizer.

### v446 UK cross-heading following-places substitution carrier (2026-08-14)

The source-first ``ukpga/2006/52`` account exposed three modern cross-heading
rows in Armed Forces Commissioner Act 2025 Sch. 2 paras. 10(d), 10(k), and
19(b).  Each CLML child carries only ``the italic heading before section N``;
the immediate parent owns the complete list instruction ``In each of the
following places, for … substitute …``.  The cross-heading prelude rejected
these rows before generic fragment lowering because none had an explicit
heading-before-anchor payload, leaving ``uk_effect_crossheading_replace_rejected``
residuals.

The canonical cross-heading source-context recognizer now admits exactly the
following-places/provisions parent list and the bounded heading-before-section
child shape.  Curly double quotes delimit the quoted terms so an internal
curly apostrophe is preserved.  The result is a typed heading-facet text
patch with a source-parent witness; it never scans live body text, widens to a
body target, or imports a broader ancestor without an owned parent instruction.

Evidence and gates:

- synthetic production-path witness proves the parent list, heading facet,
  exact section target, and curly-apostrophe preimage/replacement; the existing
  unowned cross-heading negative remains rejected;
- archive witnesses ``key-388a33a445da00ef955829b960f79a56`` (s. 340H),
  ``key-8e0cf1d29e4c3f79b843941a89a03607`` (s. 340O), and
  ``key-416dbb8add5c833699aeb7542d3c0c4b`` (s. 340N) each lower to one
  heading ``TEXT_PATCH`` with no blocking lowering record;
- bounded source-first ``ukpga/2006/52`` rescan moved operations 1124→1127
  and blocking residuals 14→11; the remaining cross-heading insertion and all
  table, instruction-payload, placement, savings, schedule-note, and
  missing-payload frontiers remain conserved;
- focused synthetic/archive tests and targeted lint/type gates are the
  closure checks for this checkpoint.

This closes one parent-owned cross-heading substitution family.  A child that
names a heading without a matching typed parent list remains a strict
residual; the carrier does not authorize arbitrary heading text replacement.

### v447 UK standalone FragmentTitle cross-heading insertion (2026-08-14)

The source-first ``ukpga/2006/52`` account exposed one modern cross-heading
insertion in Armed Forces Commissioner Act 2025 Sch. 2 para. 16, effect
``key-443bc119eda9ff8b2225c6abd1b92e2f``.  Its source paragraph says ``Before
section 340J insert—`` and carries a standalone
``FragmentTitle Context="Pblock"``; there is no explicit ``Pblock`` element.
The existing typed cross-heading carrier therefore classified the source as a
heading instruction with no structured payload and blocked it.

The source payload extractor now admits exactly one standalone Pblock-context
``FragmentTitle/Title`` when its amendment wrapper has no structural
descendants.  It reuses the existing cross-heading insertion carrier, exact
section anchor resolution, stable identity key, and before-placement witness;
body payloads, multiple titles, missing context, and ambiguous wrappers remain
residuals.

Evidence and gates:

- synthetic production-path witness proves the FragmentTitle-only wrapper
  lowers to one typed ``IRNodeKind.CROSSHEADING`` insertion before section
  340J, with no body replacement;
- archive-backed witness ``key-443bc119eda9ff8b2225c6abd1b92e2f`` lowers to the
  same titled wrapper and has no blocking lowering record;
- bounded source-first ``ukpga/2006/52`` rescan moved operations 1127→1128
  and blocking residuals 11→10; table, instruction-payload, placement,
  savings, schedule-note, and missing-payload frontiers remain conserved;
- focused synthetic/archive cross-heading tests and targeted Ruff/Ty are the
  closure checks for this checkpoint.

This closes one source-complete standalone cross-heading payload shape.  It
does not treat arbitrary titles or body-containing amendment wrappers as
cross-heading authority.

### v448 UK nested schedule-paragraph repeal-table range members (2026-08-14)

The source-first ``ukpga/2006/52`` account exposed three conserved structural
repeal residuals from ``ukpga/2012/10`` Sch. 25 Pt. 2, all fed as descendants
``Sch. 16 para. 65(5)``, ``65(6)``, and ``65(7)``.  The exact source row says
``In Schedule 16, paragraphs 65(4) to (8) and 66.``  The existing schedule
matcher accepted the schedule and parent paragraph but required a literal
``(5)``/``(6)``/``(7)`` token, so it could not prove these source-owned nested
range members and conservatively blocked them.

The typed table-cell target recognizer now admits a nested schedule paragraph
range only when the nearest preceding schedule mention is the requested
schedule, the parent paragraph agrees on both endpoints, and the child label
is a numeric member of the closed range (or an explicit endpoint for an
alphanumeric range).  The structural repeal carrier records the stable
``source_schedule_nested_paragraph_range`` reason while preserving the exact
feed descendant target; it never expands the operation to the parent or to
the separately named paragraph 66.

Evidence and gates:

- synthetic production-path witnesses lower children ``(5)``, ``(6)``, and
  ``(7)`` to one exact structural repeal each, while nearby ``(9)`` remains a
  blocking unresolved residual;
- the existing UK structural repeal shard (27 tests) remains green, including
  section/subsection ranges, mixed lists, quoted references, and broad-container
  guards;
- bounded source-first ``ukpga/2006/52`` rescan moved operations 1128→1131 and
  blocking residuals 10→7, removing all three
  ``uk_effect_repeal_table_structural_repeal_unresolved`` rows while conserving
  the remaining quoted-word, instruction-payload, placement, savings,
  schedule-note, and missing-payload frontiers;
- targeted Ruff/Ty and the focused nested-range/archive gates are the closure
  checks for this checkpoint.

This closes one source-complete nested schedule-range table family.  A range
with a different parent, a foreign schedule, or an alphanumeric interior that
the source does not enumerate remains unresolved rather than guessed.
