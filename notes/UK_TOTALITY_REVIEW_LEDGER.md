> **Status (2026-08-08):** Current. Descriptive UK work/evidence ledger. This is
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

  the seam changes below are the current working-tree checkpoint).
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
| L2 replay/invariants | prepare/apply, target resolution, mutation boundary, schedules/tables, address-bearing carriers, lineage/timeline | checkpointed | Full-statute apply/receipt seam, rooted target lookup/events, no-op rollback, and typed recovery ownership are implemented and focused-tested; secondary-carrier inventory remains open. |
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
| UK-TOT-001 | — | audit_hypothesis | legal-state / replay | Secondary address-bearing carriers need a complete pre-use inventory after the primary-target guard. | Produce inventory and one falsifying production-path test before changing semantics. |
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
| UK-TOT-019 | high | in_progress | legal-state / address carriers | Secondary UK target refiners were rebuilding `LegalAddress` from path-only fields, dropping explicit compartments and duplicate-label ordinal witnesses during child/parent/table/schedule derivation. The audited family now uses typed replacement with coordinate-frame filtering, but the complete constructor inventory remains open under UK-TOT-001. | Partial closure: definition-child, word-level child, sibling, table-marker, pseudo-parent, schedule-part, and schedule-table derived-target witnesses; focused production regressions and targeted ruff/ty; commit `b5aeb37ef`. Continue from the remaining `LegalAddress(...)` inventory before marking closed. |
| UK-TOT-020 | high | in_progress | legal-state / replay recovery | UK replay diagnostics still rebuilt many recovery parent/host/child addresses without carrying the primary target's compartment root or ordinal frame, so a fallback probe could resolve in the wrong root or lose duplicate-label evidence. All derived addresses in the audited diagnostics module now use a typed rooted prefix carrier; remaining frontend/replay constructors stay in the UK-TOT-001 inventory. | Partial closure: rooted/ordinal diagnostic-prefix witness, 81 targeted replay/write-receipt regressions, targeted ruff/ty, and commit `22bdc2e80`. Continue the inventory before closing the broader carrier invariant. |
| UK-TOT-021 | high | in_progress | legal-state / replay and lowering carriers | Additional UK refiners in invariant-scope lookup, replace/renumber recovery, source-text rebound, insertion anchors, metadata renumber correction, enacted schedule-row refinement, and whole-Act snapshots still rebuilt addresses with incomplete root/ordinal metadata. The audited paths now use typed replacement or explicit supplements roots; the global constructor inventory remains open. | Partial closure: 405 replay/adjudication/write-receipt tests plus 57 schedule/lowering regressions, targeted ruff/ty, and commit `6632d2db5`. Continue from the remaining `LegalAddress(...)` sites. |
| UK-TOT-022 | high | closed | evidence / lowered-witness persistence | JSON-safe UK lowered-witness sidecars previously serialized only path and facet, so rooted or duplicate-label targets lost their compartment and ordinal identity during rehydration. The codec now persists/restores `root` and `ordinals`, rejects malformed present shapes, and keeps omitted legacy fields compatible. | Closed by rooted/ordinal sidecar round-trip and strict malformed-carrier witnesses plus the full replay/write-receipt shard (406 passed); targeted ruff/ty; commit `3fe5a903a`. |
| UK-TOT-023 | high | closed | projection / replay snapshots | UK physical/top-level replay snapshots rebuilt `LegalAddress` from path only, so a schedule snapshot could be projected as a body target when labels overlapped. Snapshot emission now carries the operation root and stamps schedule-shaped physical paths as supplements in the legacy rootless case. | Closed by the rooted production snapshot witness plus 17 replay/root/whole-act regressions; targeted ruff/ty; commit `135f03cf8`. |
| UK-TOT-024 | high | in_progress | legal-state / source and table target carriers | Letter-suffix anchors, pseudo-definition parents/children, mixed repeal-table parents/children, and fee-table refinements were still rebuilding addresses from path-only fields, dropping compartment roots or surviving duplicate-label ordinal witnesses. These audited refiners now use typed replacement with prefix filtering and extension inheritance; the global constructor inventory remains open. | Partial closure: rooted/ordinal source/table witnesses, 606 focused schedule/replay tests, 450 metadata/replay-receipt tests, targeted ruff/ty, and commit `6b89ab860`. Continue from the remaining path-derived carriers before closing the broader invariant. |
| UK-TOT-025 | high | in_progress | legal-state / replay and lowering target reductions | Schedule-parent retargets, schedule-part payload normalization, table-marker parent reductions, mixed repeal-table splits, table-cell text context, and source-carried sibling extensions still rebuilt derived addresses without the complete root/ordinal frame. These audited reductions now preserve the root and surviving ancestor ordinals through typed replacement; the global constructor inventory remains open. | Partial closure: rooted/ordinal source-sibling witness, full schedule compiler (1,436 passed), replay/adjudication/write-receipt shard (407 passed), metadata suite (10 passed), targeted ruff/ty, and commit `c8ad44b8f`. Continue from remaining path-derived carriers before closing the broader invariant. |
| UK-TOT-026 | high | in_progress | evidence / replay recovery projections | Recursive descent, source-parent schedule-item recovery, and table ancestor-candidate diagnostics still rendered path-only addresses after selecting a rooted schedule node; nested-renumber child EID derivation also dropped destination ordinals. The audited paths now carry the target root and prefix frame; the global constructor inventory remains open. | Partial closure: 270 target-resolution tests, full replay/adjudication/write-receipt shard (407 passed), metadata suite (12 passed), targeted ruff/ty, and commit `8241e4fb3`. Continue from remaining diagnostic/projection carriers before closing the broader invariant. |
| UK-TOT-027 | medium | in_progress | evidence → legal-state / manual claim lowering | A validated appropriate-place table-row claim could name a `schedule-*` container but still emitted a rootless target, deferring the compartment proof to replay's legacy stamp. The claim gate now emits an explicit supplements root for schedule containers while preserving body-section behavior; the broader manual-claim carrier inventory remains open. | Partial closure: appropriate-place claim/realization plus source-adjudication tests (58 passed), targeted ruff/ty, and commit `dc3e84c1c`. Continue auditing authored claim target carriers. |
| UK-TOT-028 | medium | in_progress | source → evidence / schedule-note target carrier | The explicit UK `Schedule + Group + Note` parser preserved a modeled note carrier but returned a rootless address, so its rejection projection could lose the schedules compartment even though executable schedule targets are rooted. The parser now stamps `root="supplements"` directly while preserving the non-executable `subparagraph` carrier; ordinary schedule canonicalization remains unchanged. | Partial closure: direct helper, `affected_provisions` production path, child-item, and multi-child negative witnesses; full schedule compiler (1,437 passed), targeted ruff/ty, and commit `0c816e5a2`. Continue the secondary source-target carrier inventory under UK-TOT-001. |
| UK-TOT-029 | medium | in_progress | legal-state / replay preparation address carriers | UK point-alias preparation covered operation targets, anchors, and destinations but left the neutral `move_destination` address rider path-only, allowing a point-kind carrier to cross the replay waist unnormalized. The same typed alias normalization now covers `move_destination` and preserves its root/ordinal frame; no current UK producer emits the rider. | Partial closure: production prepare-path rooted/ordinal move-destination witness, full replay/adjudication shard (393 passed), targeted ruff/ty, and commit `9c959043c`. Continue the remaining secondary carrier inventory under UK-TOT-001. |
| UK-TOT-030 | high | closed | legal-state / replay target resolution | UK target lookup cached only the path and resolver flags, then used an EID or first candidate even when a typed `LegalAddress.ordinals` frame selected a duplicate sibling. Explicit ordinal targets could therefore mutate the first same-labelled node, and rootless/rooted schedule carriers could share an under-specified cache identity. Lookup now bypasses EID for ordinal-bearing targets, selects ordinal schedule roots and child/recovery candidates, and keys the cache by root plus ordinals; out-of-range ordinals remain unresolved. | Closed by production-path duplicate body-section REPLACE, duplicate schedule-root rooted/rootless lookup, cache-separation assertions, full replay/adjudication shard (395 passed), full schedule compiler (1,437 passed), targeted ruff/ty, and commit `f9d4e2007`. The broader secondary address-carrier inventory remains open under UK-TOT-001. |
| UK-TOT-031 | high | closed | evidence → legal-state / conserved replay accounting | UK conserved replay attributed landed writes by `op_id` counts, so a prepare-filtered leg and a landed leg sharing an id could swap accepted/rejected ownership. Preparation now carries original input positions through normalization and ordering, the replay seam emits one landed boolean per preparation-accepted position, and the conserved filter joins those positions directly. Duplicate ids remain legal descriptive labels, never partition identity. | Closed by the production same-id malformed-then-landed witness, UK replay/adjudication/apply/receipt/guard set (422 passed), full schedule compiler (1,437 passed), targeted ruff/ty, and commit `535f2f0d2`. |
| UK-TOT-032 | high | closed | source → evidence → legal-state / typed replay waist | Structured-tail child replacement replay re-derived the parent trim selector from raw amendment text after the typed source-family lowerer had already owned the construction. That late parser could authorize a parent mutation for a raw-only operation. Lowering now validates and carries a typed selector/anchor/range witness in the lowered sidecar; replay requires the registered rule plus that carrier and otherwise leaves the parent untouched by this recovery. | Closed by source-shaped lowering sidecar assertions, typed replay recovery for `following`/`from … to the end` selectors, raw-only no-trim production-path negative, malformed-selector residual, UK replay/adjudication/source/write-receipt set (788 passed), full schedule compiler (1,437 passed), targeted ruff/ty, and commit `44c42b1e3`. Other replay recovery families remain subject to the same §1.12 audit. |
| UK-TOT-033 | high | closed | legal-state / replay lineage and target resolution | UK RENUMBER special-shape helpers compared source and destination paths without comparing their compartment roots. A body source could therefore be relabeled using a supplements-root destination carrier that was never a valid relocation authority. Replay now canonicalizes both addresses and rejects cross-compartment destinations before every RENUMBER shape; a typed MOVE/migration lane remains the required future owner for actual relocation. | Closed by the production cross-root relabel reproduction, catalogued `uk_replay_renumber_root_mismatch` source-shape residual, replay ownership/catalog checks, full replay shard (398 passed), schedule compiler (1,438 passed), write-receipt/apply/guard set (26 passed), targeted ruff/ty, and commit `ca6a98adb`. |
| UK-TOT-034 | high | closed | legal-state / replay conservation | The neutral `MOVE` action reached UK replay dispatch even though no UK relocation/migration lowerer exists, raising an unowned `ValueError` and losing the rejected lane. Dispatch now emits the existing strict-blocking unsupported-action finding with reason `uk_move_relocation_unlowered`, preserves the destination witness, and leaves the statute unchanged; conserved replay reports the op as rejected. | Closed by the production unsupported-MOVE witness, full replay shard (399 passed), schedule compiler (1,438 passed), replay-conservation/guard/write-receipt set (35 passed, one expected skip), targeted ruff/ty, and commit `b570e09b1`. |
| UK-TOT-035 | high | closed | legal-state → evidence / lineage projection | UK migration-event projection treated rooted mutation paths as literal `LegalAddress.path`, dropping the body/supplements compartment and making lineage events ambiguous. The emitter now decodes the `lawvm_root` evidence prefix into `LegalAddress.root` and compares root plus parent path when classifying renumber versus move; `MutationEvent` still carries no ordinal witness. | Closed by synthetic rooted-path and production body-RENUMBER regressions, replay/migration/lineage set (422 passed), schedule compiler (1,438 passed), replay-conservation/write-receipt set (34 passed, one expected skip), targeted ruff/ty, and commit `ae2d9e9fb`. Ordinal carrier preservation remains open. |
| UK-TOT-036 | high | closed | legal-state → evidence / lineage timing | UK migration projection emitted an empty effective date because `MutationEvent` had no source-time carrier; lineage ordering therefore could not be derived from the replay witness without a semantic reach-back. The shared event now carries `source_effective`, UK replay stamps it at the root-projection seam, and the emitter forwards it to `MigrationEvent.effective`; synthetic events without a date remain explicit legacy residuals. | Closed by effective-date synthetic and production replay/wiring regressions, replay/adjudication set (427 passed), schedule compiler (1,438 passed), conservation/write-receipt set (34 passed, one expected skip), targeted ruff/ty, and commit `f2addc0c0`. Ordinal coordinates remain an open carrier limitation. |
| UK-TOT-037 | high | closed | legal-state → evidence / lineage identity | UK migration events projected label-only mutation paths, so a duplicate-labelled source/destination pair lost the typed ordinal frame even when replay had selected the second occurrence correctly. The shared `MutationEvent` now carries source target and destination ordinal witnesses; UK stamps them from typed operation addresses at the rooted projection seam, and the emitter filters them against each event path before constructing lineage addresses. Legacy events without ordinal metadata remain valid and no raw-tree reach-back is introduced. | Closed by the production duplicate-section RENUMBER witness, replay/migration/lineage set (428 passed), replay/adjudication/apply set (409 passed), core mutation-event set (24 passed), targeted ruff/ty, and commit `1e2e257bf`. Remaining secondary address constructors stay under UK-TOT-001. |
| UK-TOT-038 | high | closed | source → legal-state / cross-heading target resolution | Standalone UK `Pblock` cross-heading payloads lowered to an empty `crossheading:` target that replay correctly blocked, while combined section lists could lose the heading payload. Lowering now binds the payload to a named section/article anchor, preserves the explicit body/supplements root, and carries the typed placement/identity witness. Multi-target Pblocks select only a uniquely matching first numbered child; unmatched or non-section/article shapes remain residuals. | Closed by body/schedule duplicate-label replay, combined-list and unmatched-witness negatives; heading-facet set (19 passed), focused schedule heading/cross-heading set (80 passed), full schedule compiler (1,438 passed), targeted ruff/ty, and commit `6c30b81c0`. |
| UK-TOT-039 | high | closed | legal-state / replay no-op accounting | An already-empty whole-act repeal rebuilt an equal `IRStatute` and emitted `whole_act_repealed` when callers invoked `UKReplayExecutor.apply_op` directly; only the higher apply seam retracted that fabricated side channel. The executor now guards the empty forest before copy-on-write, preserving exact identity and zero events/receipts for both direct and seam lanes. | Closed by the direct executor witness, conserved empty-whole-act/no-op tests, whole-act receipt tests (21 focused passed), targeted ruff/ty, and commit `597d5fda5`. |
| UK-TOT-040 | high | closed | legal-state / replay no-op accounting | Direct UK replay could still rebuild equal states for byte-identical section REPLACE and other no-write helpers, leaving `MutationEvent`, snapshot, recovery, serial, or lookup-cache residue even though the apply seam later reported `applied=False`. The executor now reconciles every direct transition against the full-statute diff and restores exact pre-op identity and per-op side channels on an empty diff. | Closed by direct identical-REPLACE and whole-act witnesses, no-op/root/receipt set (38 passed), replay/migration/lineage set (428 passed), targeted ruff/ty, and commit `7366eca63`. |
| UK-TOT-041 | high | closed | legal-state → evidence / direct replay side channel | The supported direct `UKReplayExecutor.apply_op` lane emitted relative mutation paths while seam-routed replay projected the same writes into the collision-free body/supplements forest frame. A direct caller could therefore lose compartment identity for equal labels, and rootless schedule operations could expose a different event coordinate than their receipts. Direct dispatch now projects newly emitted events with the stamped typed operation before no-op reconciliation; seam projection remains idempotent. | Closed by direct body and rootless-schedule mutation-event witnesses, replay/adjudication/receipt/migration set (449 passed), full schedule compiler (1,438 passed), targeted ruff/ty, and commit `83c863710`. |
| UK-TOT-042 | high | source → legal-state / typed fragment waist | UK fragment deduplication keyed only the serialized selector, replacement, and start occurrence. Distinct range suffixes, child scopes, end occurrences, or connector tails could therefore collapse into one candidate before lowering, silently dropping executable scope. Deduplication now keeps provenance out of identity but includes every semantic optional field carried by `UKTextRewriteFragment`; exact semantic duplicates still coalesce. | Closed by the production dedup helper witness preserving paragraph/subsection suffixes while removing an exact duplicate; parser/selector suite (356 passed), downstream effect-tooling (264), replay/adjudication (399), schedule compiler (1,438), targeted ruff/ty, and commit `f1e7aa704`. |
| UK-TOT-043 | high | source → legal-state / typed fragment scope | UK's generic `omit paragraph` recognizer was suppressed whenever any definition-child omission used the same label, so a separately scoped paragraph omission could vanish before lowering. Suppression now uses source-span overlap with the typed definition-child production; only the overlapping duplicate is removed, while an independent same-label clause remains a conserved fragment. | Closed by production parsing of scoped and independent `paragraph (d)` omissions, parser/selector suite (357 passed), effect-tooling/replay suite (663), schedule compiler (1,436 passed; two archive-only farchive schema failures), targeted ruff/ty, and commit `f3a2c9e72`. |
| UK-TOT-044 | medium | source → evidence / typed fragment provenance | The reversed-order `substitute X for Y` fallback emitted an executable fragment without a stable rule id, leaving its parser production uncatalogued and weakening the evidence path for the resulting rewrite. The fallback now carries a named module-level rule id, the UK spec ledger describes it, and legacy selector serialization remains unchanged. | Closed by the production reversed-order parser witness, parser/selector suite (358 passed), effect-tooling/replay suite (663), catalog/meta checks (20 passed), targeted ruff/ty, and commit `74223c20b`. |

| UK-TOT-045 | medium | source → evidence / typed fragment provenance | The generic `the words X is replaced with Y` production emitted an executable fragment without a stable rule id, leaving a common passive rewrite family outside the provenance ledger. The parser now carries a named module-level rule id and catalog entry while preserving the same literal selector and replacement. | Closed by the production `Alpha`→`Beta` parser witness, parser/selector/catalog set (363 passed), effect-tooling/replay set (663 passed), targeted ruff/ty, and commit `2cc5300e9`. |

| UK-TOT-046 | high | closed | source → projection / transition-graph timing | The UK transition-graph adapter derived an enacted date from the statute-id year when XML metadata lacked a date, turning a publication identifier into a false commencement witness. It also filtered undated operations out of every materialization without a residual. The adapter now accepts only one valid XML `ukm:EnactmentDate`, records a typed unavailable-date pathology when absent/ambiguous, and conserves every undated op in the bundle with a typed withheld-operation pathology while keeping it out of date-specific replay. | Closed by the production bundle-runner fakes covering valid, missing, and conflicting date metadata plus dated/undated operations; transition-graph/catalog/tooling set (9 passed), targeted ruff/ty, and commit `17604b0d0`. |
| UK-TOT-047 | high | closed | evidence / strict replay admission | The conserved UK fold captured its strict-dossier adjudication slice only after the per-op loop, so seam-drained mutation-boundary observations could be present in the ledger yet excluded from strict trigger evaluation. The fold now records its start index before preparation/replay and passes that typed boundary to the fold-exit gate. | Closed by a production-lane sibling-escape materializer through `replay_uk_ops`: the seam emits `uk_replay_mutation_boundary_per_op_violation_observed` and strict admission raises `UKStrictDossierRejected`; all 7 strict-fold tests, targeted ruff/ty, and commit `10b8e746b` passed. |
| UK-TOT-048 | high | closed | evidence / strict replay admission | The bare UK replay lane allocated its strict adjudication ledger only inside the fold-exit helper. When strict callers omitted the public `adjudications_out` sink, per-op seam observations were drained before that allocation and could not reach strict admission. Strict replay now allocates the internal ledger before preparation and the seam loop, preserving the public-sink-free path while retaining the complete evidence account. | Closed by a production-path sibling-escape materializer with no adjudication sink: strict replay raises `UKStrictDossierRejected`; all 8 strict-fold tests, 420 focused replay/adjudication tests, targeted ruff/ty and ty, and commit `8f88a39c7` passed. |
| UK-TOT-049 | high | closed | legal-state → evidence / mutation-boundary receipts | A typed table-row INSERT copy-on-writes its containing table, but the UK receipt previously described the containing section/subsection as a created path. The independent observed-write audit therefore reported an unexplained violation even though the mutation event exposed the physical table path. Receipt emission now records the landed table diff in `replaced_paths` and carries the registered `uk_effect_table_entry_row_insert` recovery rule for the provision → table placement. Ordinary structural INSERT receipts remain unchanged. | Closed by the production `replay_uk_ops(..., write_receipts_out=...)` table-row witness, exact landed/hash assertions, independent observed-write audit, and the existing mutation-event family; focused receipt/replay set: 418 passed; full UK shard: 5,470 passed, 16 skipped; targeted ruff/ty and diff checks clean; commit `a54193b6d`. |
| UK-TOT-050 | medium | closed | evidence / rooted coordinate namespace | The synthetic whole-statute receipt subject used the same `lawvm_root:forest` coordinate that an explicit compartment root named `forest` would project to, making the rooted evidence frame non-injective and allowing a malformed address to masquerade as a whole-statute subject. The core projection waist now reserves that label and fails loudly before receipt/boundary projection; ordinary frontend-local roots remain unchanged. | Closed by the production apply-seam guard-liveness regression (`apply_op` rejects the reserved explicit root before boundary projection), the 430-test seam/replay/receipt set, changed-module Ty/Ruff checks, and commits `d06fe34a6` + `98e161a19`. |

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


## 8. Verification and comparison register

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
- The current full UK run reaches 5,470 passed and 16 skipped, with no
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
- The follow-up equal-diff rollback applies the same conservation contract to
  byte-identical section REPLACE and other direct no-write helpers; 38 focused
  no-op/root/receipt tests and the 428-test replay/migration/lineage set pass.
- UK apply-seam, recursive-descent, replay-state, and action-family set: 51 passed.
- Module-role, shard, naming-hygiene, and UK rule-catalog ratchets: 102 passed;
  the standalone UK catalog gate is now also green after exposing the three
  previously dead emitted rule ids.
- Ruff and targeted `ty` pass for the changed UK replay files.

The affected gate reached global `ty` and reported 27 pre-existing diagnostics
in optional image/PDF dependencies and unrelated corpus-test fake archive
typing. No diagnostic named a changed replay file. This is a scoped result, not
a green full-CI claim.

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
