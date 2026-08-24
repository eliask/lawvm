# LawVM difficult questions — decisions, execution order, and proof frontiers

Status: active execution record, 2026-08-24. This is not a speculative idea list. Each row states
the question, the current evidence, the decision, the proof needed to close it, and whether the
remaining step can be performed deterministically inside LawVM. “Frontier” means LawVM must retain
a typed unresolved object; it does not mean the input may be guessed.

The implementation-independent question space and the domain-by-domain stopping rule are now
separated into [LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md](LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md).
This file remains the ranked execution/evidence record; the register decides what counts as fully
accounted before jurisdiction-specific work begins. Detailed current
phase/identity/materialization ownership is controlled by
[LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md) and
[IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md), with selected
state owned in detail by
[LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md).

## What changed in this evaluation

The merge deliberately retained both official-HE policies and both closed
unresolved reasons (`no_independent_reference`, `within_source_contradiction`).

Three concrete gaps were closed while doing the evaluation:

1. `fi-he-source-authorize` makes both official-HE input policies production-live. It recomputes
   substrate manifestation identity, rejects unknown JSON shape, and emits only a
   `effect_execution_authorization=false` source-use report.
2. The stronger internal HE operation proof is now durable in a separate LawVM-owned operation
   overlay. Every native `ReferenceExact` yields exactly one no-payload-text, no-replay claim; the
3. The architecture leak ledger was reconciled with landed code instead of continuing to present
   already-fixed violations as current work.

The 2026-07-15 benchmark paragraph above is retained as a historical baseline. The current-head
measurement bundle is recorded below; it is evidence, not a release claim, because the remaining
semantic frontiers are still open.

## Current-head measurement bundle (2026-08-02)

The fresh benchmark and fast fallback census below ran from semantic LawVM
`1a68d9683591e32c44a9cfc4f9ad3f1906b16e3e` against
`data/finland/bench_corpus.csv` (SHA-256
`1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`). Heavy runs were enclosed
in a 24 GiB `systemd-run --user --scope` and the shard fan-out was bounded.
The explicit full-corpus scope-map and parser reruns below use current LawVM head
`cf35af70f6e52280f1ee65ba28c4d481d84c6a03`; that commit changes census orchestration only,
not replay semantics.

* **Full FI benchmark, `legal_pit`:** 3,544 scored, one `NO_TRUTH` exclusion, and one blocking
  compile failure (`1998/238`, source residual
  `2000/588:fi_cross_act_commencement_target_unqualified`). Mean structural error 2.74%;
  structural accuracy 97.26%; Levenshtein 99.36%; 2,445 perfect rows. Artifacts:
  CSV `251af6523981cfc6a980439cacf3cd83a508ed3a6ef936bfa6ea85d22f270c82`, evidence
  `c37dec753edf31436cb6e0d8ef5d141f3c59e6e1795985e296923ccf116cb44f`, diagnostics
  `3cdef29a2579380bcaaae1975aebc17e5d8a6d28bd1bb72fe16e635d9bd8fc38` (all SHA-256; run label
  `current-head-20260802`).
* **Fallback census (fast partition):** 58,691 `johtolause` rows, 24,605 fallback firings;
  partition `NON_AMENDMENT=23,994`, `LOAD_BEARING=611`, `MIGRATABLE=0`, with partition invariant
  true. Artifact SHA-256: `d35bca2c1e14fa188e7906c29b27126222a86db653031855b12f909610bf6f39`.
  The full production replay/PIT attribution pass was also completed under the same 24 GiB
  cgroup with two replay workers. It accounts all 611 load-bearing rows:
  `PIT_VERSION_EMITTED=490`, `REPLAY_FAILED=65`, `NO_CANONICAL_OPERATION=44`,
  `OPERATION_FAILED=7`, `NOT_INDEXED=5` (all other statuses zero). The impact JSON artifact
  SHA-256 is `67688ee9b7eb5b4707ee5b0e22bd2bad1d10c45032e9016944c9d4689c7a76cb`.
  This ranks actual source-owned replay/PIT products; candidate-op counts alone still grant no
  authority and no fallback promotion follows from either census.
* **Parser census:** 48,022 scanned, 32,358 amendment rows, 31,033 clean, 1,325 dropped;
  grammar coverage 95.905%, tier counts `unmatched_section=1,178`, `verb_no_op=574`. The
  ranked top shape remains `COMMA WORD NUM PYKALA NUM MOMENTTI` (178 occurrences). This is a
  read-only parser census; the JSON artifact SHA-256 is
  `0a3e4b799a2a23a7089153c31cedf03c4934a9b9fa24c497b25ebfccc7fd1eaa` from
  `lawvm parse-bench --workers 8 --json` under the same bounded scope.
* **Scope-confidence producer map:** 3,546 attempted, 3,545 compiled, one typed failure;
  32,380 pre-fix rows, 29,185 evidence rows, and 3,195 residuals. Producer families are
  `grammar_no_recovery=29,273`, `recovered:body=2,492`, `recovered:scope=546`,
  `recovered:payload=69`; residuals are `producer_family_not_selected=3,107` and
  `resolved_target_changed=88`. The eight previously named gaps are zero on their motivating
  statutes; the remaining recovery families stay non-authorizing until independently source-
  witnessed. The current full-corpus artifact SHA-256 is
  `fa7aa1a20a93313bb6f758add890a022f4750f1a8118d4cfae36e5899e95090c`.
  The typed failure is `1998/238` with
  `2000/588:fi_cross_act_commencement_target_unqualified`; the map therefore covers the
  succeeded 3,545-statute subset only. A current three-statute probe (`1990/1295`, `2009/953`,
  `2015/1480`) remains complete with 43 evidence rows and zero residuals (artifact SHA-256
  `79f8fc52414be098673f3311bdb4635711f50d340291e3735350c9a11cf5c043`).
* **CTSF FI #183 gate:** the current direct `run_gate_report` invocation is `PASS`: 9 residual
  rows and 102 typed residuals exactly match the frozen baseline, with zero new billable, typed,
  or resolved moves. The result artifact SHA-256 is
  `b72727560fef5ff33fe71031ce535995f235f29e8c91aeeec621266d936b72ae`.
  This is the FI gate result; the umbrella CLI additionally folds other jurisdiction lanes and
  is not used to replace this localized evidence.
* **Identity-resolver guard rerun (2026-08-02):** after LawVM commit `0420cfe23`, the same
  3,546-document corpus was replayed under the same 24 GiB/4-worker bounds. The run retained
  `3,544` scored, one `NO_TRUTH` exclusion, one typed crash, mean error `2.74%`, perfect `2,445`,
  structural accuracy `97.26%`, and Levenshtein `99.36%`; the worst-20 rows and crash residual
  were unchanged. Fresh unsaved log SHA-256:
  `952fd98cfbc8cbe4320d9b3824940e94028b5dacc75fa8ff2169cd7d2d6b8e2c`.

Structural review of the benchmark's worst rows found no safe score-chasing repair: the dominant
residuals are abridged/source-pathology, legacy commencement, missing annex/source material,
whole-section fallback, or oracle-suspect wording. The one crash is a typed cross-act target
qualification frontier and remains blocking rather than being reclassified as a successful
exclusion. This account supersedes the stale 84,920 scope-gap headline; it does not authorize
promoting any recovery family or changing the public Finland release claim.

The high-impact tail was then run through the existing typed `bench-triage` classifier (50 worst
current-head `legal_pit` rows, not a new score classifier). It produced 1,285 divergent sections:
37 class-A parser-gap candidates (2.879%), 490 oracle-error/desync (38.1%), 531
source/editorial ambiguity (41.3%), 47 bench-neutralized (3.7%), and 180 `needs_human` (14.0%).
The class-A upper-bound is 16.9% only if every undecided section is later proven fixable. The
six EV-ranked class-A statutes are `2012/747` (13 sections), `2005/767` (10), `2002/1295`
(6), `2005/768` (4), `2002/1290` (3), and `2001/711` (1). Their witnesses show coordinated
part/chapter renumbering and cross-version section replacement, not an isolated safe regex
repair; they therefore remain identity/source-chain investigations until exact operation and
lineage witnesses are available. The report is evidence only (SHA-256
`fc1906992e8a5a422888bf116fd0eceb269f48f6dea02d8252b4bd91cd88983b`,
`/tmp/lawvm_bench_triage_current_20260802.json`); no class-A item is promoted by the classifier.

The same classifier was then run over the complete current-head triage sample of 1,099 divergent
rows (the largest bounded sample supported by the tool; it is not a claim that the remaining
2,447 benchmark rows are clean). It found 13,010 divergent sections: `A=98` (0.8%), `B=3,557`
(27.3%), `C=7,531` (57.9%), `N=444` (3.4%), and `needs_human=1,380` (10.6%). Thus the
deterministically closeable fraction is 0.753%, with an 11.36% upper bound only if every
undecided section is later proven fixable. The report is
`/tmp/lawvm_bench_triage_full_current_20260802.json` (SHA-256
`7a9061316a2f0d87298ae79a48e72b23041c9917211e270c3323f66b3995891f`). Its 98 A sections are
`REPLAY_EXTRA=46`, `REPLAY_MISSING=32`, and `UNKNOWN=20`, concentrated in the coordinated
multi-part histories `2008/521` (31), `2012/747` (13), `2005/767` (10), `1993/1054` (7),
`2002/1295` (6), and `2005/768` (4), with the remaining 27 statutes contributing at most three
sections each. Five rows failed before classification with typed `LINEAGE.BRANCH_AMBIGUITY`
(`1989/495`, `1993/1501`, `1978/38`, `1966/280`, `2008/878`); they remain explicit errors,
not exclusions. The full sample therefore strengthens the same decision: investigate operation
and lineage witnesses for the coordinated histories first, and do not promote a parser or
renumbering repair from an oracle comparison alone.

To investigate the class-A rows structurally, each of the 25 A-list statutes was rerun at the
same head with `lawvm explain --mode legal_pit --threshold 0.98 --compile-summary --facade`.
This is a phase summary, not a second oracle score. In the 25 rows, 24 emitted
`APPLY.SOURCE_PATHOLOGY_DETECTED`, 22 `APPLY.SOURCE_INCOMPLETE`, 18
`REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL`, 13 `LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED`, 12
`LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION`, 11 `ELAB.STRICT_REJECTED_OPERATION`, and 10
`APPLY.FALLBACK_WHOLE_SECTION_REPLACE`; 6 emitted `APPLY.RELABEL_SKIPPED`, 2
`APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED`, and only one row each emitted the replay-product
and tree-invariant violation classes. The largest A rows confirm the distinction: `2008/521`
has 730 source-completeness issues and 36 failed operations, `2012/747` has 847 and 41,
`2005/767` has 660 and no failed operation (its loss is source/shape accounting), and
`2002/1290` has 2,089 and 4. The four bounded explain-output groups are hashed
`679b49204021b5782f9b85e6b0aa11bbf40011b95a5b32ed0cd8d0af94b6805c`,
`23f11f98e7b174a21ab46eef7204e26e1439dfd1f72f79bfe5c3638eb62bf7f1`,
`f29d85efdd0b3ede9d0b8b7ee27cdeb66066786c7aaebabfbe023eef12977997`, and
`2e1eb50d8f2d58d6fad53d6b7c6b1a986663e81643ea0aa2a71272bb56c38f97` (all run artifacts under
`/tmp`, current head `36a1104ca`). This rules out a uniform parser patch: the dominant A rows
are source-completeness/manual-frontier or identity/lineage investigations; only a later exact
operation witness can justify a semantic repair. The five pre-classification
`LINEAGE.BRANCH_AMBIGUITY` errors are the intended fail-loud core guard (the resolver rejects
multiple successors rather than choosing by event order, with a synthetic regression), not
benchmark exclusions or a missing precedence rule.

## Current-head measurement bundle (2026-08-03; measured at `5d854a525`)

This is the current reproducibility snapshot for the exact LawVM head before the new neutral-account
profile commit. The Finland source manifest remains
`1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`. Heavy runs used bounded
`systemd-run --user --scope` cgroups; these artifacts are evidence, not release or replay authority.

* **Full FI `legal_pit` benchmark:** 3,544 `OK` rows, one `NO_TRUTH` row (`2017/368`), and one
  blocking compile failure (`1998/238`, `2000/588:fi_cross_act_commencement_target_unqualified`).
  Mean structural similarity is `0.9729479677` (2.7052% error), mean Levenshtein similarity
  `0.9937627429`, and 2,458 rows are perfect. Run label `current-head-20260803`; CSV, evidence,
  and diagnostics SHA-256 are respectively
  `39f76c222f91f80130cd9d892b765023a50c96b3a208b2dedc2565cf7f28ec91`,
  `19ef35a26d6ca5652994df58f5de91e99411ae22aa22a29c2e811ed2eda85cb9`, and
  `a400fbfe43896af81edefbd6a7efc6f07bc3b3c3e048fa7b012f1fd752b82004`.
* **Parser census:** 48,022 scanned, 32,358 amendment clauses, 31,035 clean, 1,323 dropped,
  and 95.911% grammar coverage. The largest typed residue tiers are `unmatched_section=1,177`
  and `verb_no_op=573`. JSON SHA-256:
  `bbf4cf5f986d1b3ac60b1d6288caaa1a5b00fccabba4c2f95873d3b3b078c500`.
* **Fallback/PIT impact:** 58,691 `johtolause` rows and 24,498 fallback firings partition as
  `NON_AMENDMENT=23,994`, `LOAD_BEARING=504`, `MIGRATABLE=0`. Of the 504 load-bearing rows,
  `PIT_VERSION_EMITTED=389`, `REPLAY_FAILED=61`, `NO_CANONICAL_OPERATION=44`,
  `OPERATION_FAILED=6`, and `NOT_INDEXED=4`. The impact JSON SHA-256 is
  `b5966debd2c54fe1a3157ec5c83a8b79c79295287e1cd7f91a0c3b320c3f2793`.
* **Scope-confidence producer map:** 3,546 attempted and 3,545 compiled statutes; 32,099
  pre-fix rows, 29,060 evidence rows, and 3,039 residuals. Residuals are
  `producer_family_not_selected=2,968` (principally `recovered:body`/`recovered:scope`) and
  `resolved_target_changed=71` (`grammar_no_recovery`). The eight historical scope witnesses
  remain at zero residual. Full-map JSON SHA-256:
  `909bbff24b2e6e19c42b0a6364d313b5d225302f2e85d65dea53db2980f83487`; the known typed
  cross-act failure means the map covers the succeeded subset only.
* **CTSF FI #183:** `PASS`, with the frozen nine-row residual set and no new billable, typed,
  or resolved moves. JSON SHA-256: `3e047762dbf1908cb635565e636e709d75a42413e82ce36cb5effa12c14b0124`.
* **Top-100 structural triage:** 799 oracle-stale sections, 451 editorial-convention sections,
  338 source-pathology sections, 105 source-incomplete/reachability sections, and 139
  replay-missing sections; only 37 sections are class-A candidates. JSON SHA-256:
  `828133b048dcc0ccd7040e6eb79ea08179800ed8f9f2bcea217519ffaf056e44`. This confirms that
  parser work must follow replay/PIT impact and source witnesses, not zero-fallback or raw score.

## Current-head evidence delta (2026-08-03; `4d830ef19` + `6fd330fbe` + `8daab7e96` + `eb46f355a`)

The evidence-only FI replay-sink repair is committed at `4d830ef19`; the benchmark, scope, and
CTSF measurements below are bound to that exact tree. The parser/fallback delta is separately
bound to `6fd330fbe`. The source manifest is unchanged:
`data/finland/bench_corpus.csv` SHA-256
`1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`.

* **Full FI `legal_pit` benchmark:** 3,544 `OK` rows, one `NO_TRUTH` exclusion (`2017/368`),
  and one typed blocking crash (`1998/238`,
  `2000/588:fi_cross_act_commencement_target_unqualified`). Mean structural similarity is
  `0.972947956828` (2.7052% error), mean Levenshtein similarity `0.993762742946`, with
  2,458 perfect, 2,484 at least 99%, 2,894 at least 95%, and 330 below 90%. CSV, evidence,
  and diagnostics SHA-256 are respectively
  `6df83311027360c025b25e1ae6dcefa18b3f485056faac89e495860655a93a63`,
  `54d915bc521c2eed710b5790deaf7ba65edb92034da1f638ad4208bd9e316096`, and
  `2bede5f96327b0b7751612ae9ac8eb3ac3bccaf09cc02e2caf61049672cb02db` for the
  `20260803T1514_current-head-20260803-4d830ef19` run.
* **Parser census:** 48,022 scanned, 32,358 amendment clauses, 31,035 clean, 1,323
  dropped, and 95.911% grammar coverage; the largest typed residue tiers remain
  `unmatched_section=1,177` and `verb_no_op=573`. Exact-head JSON SHA-256:
  `ebd146ca5e9d10a5c31d37260a5d427d256e1309de222c9069035ab32e30df8b`.
* **Scope-confidence census:** 3,546 attempted and 3,545 compiled statutes; 32,099
  pre-fix rows, 29,060 evidence rows, and 3,039 residuals. Residuals remain
  `producer_family_not_selected=2,968` and `resolved_target_changed=71`; the eight
  historical witnesses are still at zero residual. The selected `grammar_no_recovery`
  family is 29,131 before / 29,060 evidenced / 71 remaining. Exact-head JSON SHA-256:
  `909bbff24b2e6e19c42b0a6364d313b5d225302f2e85d65dea53db2980f83487`. The one typed
  cross-act failure means this map covers the succeeded subset only; no recovery family is
  promoted by the census.
* **CTSF FI #183:** `PASS`; the frozen nine-row residual set has no new billable, typed, or
  resolved moves. Exact-head JSON SHA-256:
  `3e047762dbf1908cb635565e636e709d75a42413e82ce36cb5effa12c14b0124`.
* **Fallback/PIT impact:** after `6fd330fbe`'s source-witnessed
  `johon [samalla] siirretään` bridge, the production census is 58,691 `johtolause` rows and
  24,493 fallback firings: `NON_AMENDMENT=23,994`, `LOAD_BEARING=499`, `MIGRATABLE=0`, with
  7,137 load-bearing candidate operations. The five promoted single-section witnesses are
  `1981/371`, `1982/601`, `1988/509`, `1997/1091`, and `1998/303`; ranges/lists remain in the
  typed fallback frontier. The current typed replay/PIT partition is 386
  `PIT_VERSION_EMITTED`, 59 `REPLAY_FAILED`, 34 `NO_CANONICAL_OPERATION`, 12
  `LANDED_WRITE_NO_PIT_VERSION`, 4 `OPERATION_FAILED`, and 4 `NOT_INDEXED`. The exact artifact
  SHA-256 is `f2c7cebb3008beef18eb3283c9cc93e855dd09078bb458296dcb990efad38355`.
* **Fallback source-witness refresh (2026-08-04; `52f9cb298`):** the same production counts and
  replay/PIT partition were regenerated as `fi_fallback_coverage_census.v3` with
  `--replay-impact --workers 4 --replay-workers 2` under a 16 GiB cgroup. All 499 load-bearing
  rows carry the bounded `grammar_decline_evidence` source witness (maximum 400 characters; 299
  are explicitly truncated). The JSON artifact is intentionally kept outside the repository;
  its SHA-256 is `d29f11a677505f7927e8dc2cc73abbf5977c8ad36ecaebd2c9956f92d07db9b0`.
* **Parser census refresh (2026-08-04; `52f9cb298`):** 48,022 scanned, 32,358 amendment
  clauses, 31,035 clean, 1,323 dropped, and 95.911% grammar coverage; JSON SHA-256
  `bbf4cf5f986d1b3ac60b1d6288caaa1a5b00fccabba4c2f95873d3b3b078c500`.
* **Scope/CTSF refresh (2026-08-04; `52f9cb298`):** the full scope map reproduced 32,099
  pre-fix rows, 29,131 evidenced, and 2,968 residuals over 3,545/3,546 succeeded statutes; the
  one `1998/238` cross-act refusal remains typed and blocking. Scope JSON SHA-256 is
  `c71e47293f0a3dc6db2bbc73db07fcbf9707056356eac3763ba543ceb6fde490`. The frozen all-frontend
  CTSF gate passed 142 tests (log SHA-256 `11181bfd07c2a610b4cf2850c6b1685ab01113616351de7388ed5f25f089e91`).
* **Full FI benchmark refresh (2026-08-04; `52f9cb298`):** the real 3,546-document
  `legal_pit` run scored 3,544, crashed one typed statute (`1998/238`), and excluded one
  `NO_TRUTH` statute (`2017/368`). Mean structural error is 2.71%; structural accuracy
  97.29%; Levenshtein 99.38%; 2,455 rows are perfect, 2,481 are at least 99%, 2,892 at least
  95%, and 332 below 90%. The unsaved run log SHA-256 is
  `feebf26d0b2e07fedc0b94fbe69f4bb5242333b18c469db9775912b77d481aa6`.

The structural decision remains family-first: only the exact single-section bridge was promoted;
the high-impact insertion and cross-verb ranges/lists remain heterogeneous source-language
residuals, not a safe global parser patch. The `1982/601` source-group dossier is still empty and
neutral: its parser-lane residual is gone, but typed `LabelAmend` and canonical-relocation
residuals still withhold qualification. The next semantic work must select one exact
source-witnessed family, prove its typed grammar and mutation boundary, and compare downstream
replay/PIT effects; zero fallback is not a valid objective. The `1998/238` appendix/cross-act
target remains a typed manual-frontier refusal, not an exclusion to silently absorb.

The production `2026/87` source-group probe is a separate authority boundary: the real
`2023/127` replay emits one complete two-member (`section:3`, `section:4`) source-to-canonical
binding with coverage `4/4`, neutral stage authority, and no canonical `group_id`; replay and
write receipts are byte-semantic-neutral with the binding sink enabled. The binding remains
`source_group_atomicity_unproved` and `replay_authorized=false`. It cannot yet feed a transition
account because this seam has no candidate-claim, resolver, occurrence, or apply-account subject;
adding those would be a new group compiler, not a harmless promotion of the evidence row.

* **Fresh exact-head benchmark recheck:** a no-save full `legal_pit` run at `eb46f355a`, under
  the bounded 24 GiB RAM / 4 GiB swap / 8-vCPU envelope, reproduced the same 3,544 scored rows,
  one `NO_TRUTH` row (`2017/368`), and the same typed crash (`1998/238` →
  `2000/588:fi_cross_act_commencement_target_unqualified`). It produced 2,458 perfect rows,
  2,484 at least 99%, 2,894 at least 95%, and 330 below 90% (97.29% structural and 99.38%
  Levenshtein at the displayed precision). The complete no-save log is hashed
  `138a3a4426bc997130663bb769afab60c42818d84aebac4a05fd171389dee963`; the source manifest
  remains `1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`. This confirms
  that the bridge, prefix-lineage guard, and temporal-binding assertion changed evidence and
  safety only, not the scored semantic population or its exclusion/crash boundary.
* **Crash-source investigation:** the raw `2000/588` source (SHA-256
  `18cb84d82708824154017a0590da067f282831565b5793953d48f1a623566d47`) explicitly binds
  `affectedDocument=1998/238` and the target phrase “liitteen 3 kohdan 1 voimaantulosäännös”,
  then supplies a fixed 2000-07-01 commencement and a separate transitional payment rule.
  The raw `1998/238` source (SHA-256
  `3944e328218bc4faf9acc0edca7872c5f9df2519e707e1afd2cab3c2a49d58de`) contains only the
  attachment link `media/2251.pdf` for annex 3; its XML body has no typed annex-3 item to bind.
  The `fi_cross_act_commencement_target_unqualified` refusal is therefore source-faithful and
  remains blocking until a typed annex source is admitted; resolving it from the attachment or
  a guessed section path would be an unauthorized XML fallback.

## Current-head identity/timeline refresh (2026-08-04; `312c40d44`, historical)

The full frozen FI `legal_pit` benchmark was rerun at LawVM commit `312c40d44` against the
same `data/finland/bench_corpus.csv` manifest (`1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`).
The bounded 8-worker run completed with 3,544 scored statutes, one `NO_TRUTH` exclusion
(`2017/368`), and the same one typed crash (`1998/238` →
`2000/588:fi_cross_act_commencement_target_unqualified`). Mean structural error is 2.67%,
structural accuracy 97.33%, Levenshtein 99.43%, with 2,459 perfect rows, 2,485 at least 99%,
2,901 at least 95%, and 327 below 90%. The complete log SHA-256 is
`23fa7f180927ed3d03c2408440df2e676b258a18b2963f81289ce07405d95514`.

Saved artifacts (run label `current-head-20260804-312c40d44-legal-pit`) are bound by SHA-256:
CSV `96d6b6fa8527b76f8323e7b00e50d956cb871697693b8ff6570bfebf0a994f13`, evidence
`443925894345675ac1e9f1ed2ab2ef709936ab4307018948ac4b1ce541d98d34`, diagnostics
`89a78e84963be8c99aeaa60da39fef9e3d758f00fc92e35afc5c8ce49bdafa52`.

The saved-run audit found 55 changed rows versus the preceding exact-head run. The large
changes are coverage/lineage improvements: 2016/673 rises from 95.21% to 97.70%; 2012/747,
2005/767, 2002/1295, and 2005/768 also improve materially. The two apparent score regressions
are not semantic rollbacks: current replay reduces missing/extra sections for 2017/320 from
187/127 to 148/83 and for 1734/4-000 from 296/54 to 180/69, bringing previously suppressed
identity paths into the compared population. The denominator shift is retained as evidence;
no oracle-driven revert is authorized.

The same frozen run was repeated after the unscoped-chapter-repeal parent-landing repair at
LawVM commit `b72fa4bd4`. The bounded 8-worker run again covered 3,544 scored statutes, one
`NO_TRUTH` exclusion (`2017/368`), and the same typed crash (`1998/238` →
`2000/588:fi_cross_act_commencement_target_unqualified`). Mean structural error remains
2.67%, structural accuracy 97.33%, with 2,459 perfect rows, 2,485 at least 99%, 2,901 at
least 95%, and 328 below 90%; Levenshtein is 99.44%. The complete log SHA-256 is
`5081612973c7478334329851310b80f837dca17df5d192ced8744b4dddfc31c0`.

Saved artifacts (run label `current-head-20260804-b72fa4bd4-legal-pit`) are bound by SHA-256:
CSV `3b47f85d89ebcad5a736565065b7d7ba70d0a25333a5ec9ec099305e0ad5ac02`, evidence
`4e0824eacae765905a024b648234e97a3ec28c3795f1bec64ffc6c176153becd`, diagnostics
`94a1eb3e72e670eafde29dab42670aa5ddf57ecca392421da05d8e7dec7f8f19`.

Only eight scored rows changed against the immediately preceding saved run. Structural
similarity falls on those rows because the repaired timeline now removes a stale parent
landing from the compared population; full-text similarity improves on each changed row.
This is a denominator/identity-boundary change, not an oracle-driven rollback. The direct
real-corpus witness is `2002/1290`: its `2026/49` unscoped repeal now emits a qualified
`part:3/chapter:7` timeline operation and no longer leaves chapter 7 materialized.

The complete frozen run was repeated once more at LawVM commit `3aa1b7c95`, after the
source-complete chapter-base merge projection was added for the same `2002/1290` history. The
bounded 8-worker run again covered 3,544 scored statutes, one `NO_TRUTH` exclusion (`2017/368`),
and the same typed crash (`1998/238` → `2000/588:fi_cross_act_commencement_target_unqualified`).
Mean structural error remains 2.67%, structural accuracy 97.33%, with 2,459 perfect rows,
2,485 at least 99%, 2,901 at least 95%, and 328 below 90%; Levenshtein is 99.44%. The run
artifacts are bound by SHA-256: CSV
`3e123b280b23b5d54ed4d2a4aaf8b44069b4174df2ecbf01b775dc2c484c14de`, evidence
`811261cb99eda98fad551e048ff4e8450a29ae18e860baadd09643e7d073f5d7`, and diagnostics
`e5bfb24d13de15ad6241eea16d5ab0ec6b459619d5df7a8fb6f84c64fa18e8b6` (run label
`current-head-20260804-3aa1b7c95-legal-pit`). Only `2002/1290` changed against the immediately
preceding `b72fa4bd4` run: structural similarity improved from `0.612245` to `0.623288` and
Levenshtein from `0.906964` to `0.924683`; all other scored rows, the exclusion, and the crash
boundary are byte-identical. The direct witness is the complete chapter-9 insert from
`2022/669`, now projected as an owned qualified base merge so stale descendant timelines no
longer overwrite its source-complete payload.

The updated `bench-triage` sample (top 20) found no class-A parser-gap sections: `B=101`,
`C=177`, `N=11`, and `needs_human=35` across the divergent sample. This is a triage result, not
a claim that the remaining worst rows are resolved; the next semantic repair still requires an
exact source operation and mutation-boundary witness.

## Current-head evidence census refresh (2026-08-04; semantic `3aa1b7c95`, measurement `d22eb1381`)

The parser, scope, fallback, and CTSF measurements were rerun against the exact semantic head;
the replay-impact status rebind is recorded at measurement commit `d22eb1381`.
The parser census scanned `48,022` clauses (`32,358` amendments), with `31,035` clean parses,
`1,323` drops, and `95.911%` grammar coverage; its JSON digest is
`ebd146ca5e9d10a5c31d37260a5d427d256e1309de222c9069035ab32e30df8b`. The scope census is
bound by digest `f60bcc2151f10653798823b18b3b8d8fe361ca5f7cd9aa78f2820621e11d2b1e`: of
`32,074` candidate gaps, `29,120` remain `grammar_no_recovery`, while `2,954` are typed
recovery-family gaps (`2,328` body, `557` scope, `69` payload); none is replay authority.

The full fallback census now reuses one read-only Farchive handle per scan worker and closes the
parent listing handle before fan-out. It completed under the bounded 16 GiB/6-CPU envelope with
`58,691` statutes carrying a johtolause, `24,493` fallback firings, and the unchanged partition
`NON_AMENDMENT=23,994`, `LOAD_BEARING=499`, `MIGRATABLE=0`; the no-replay JSON digest is
`1869dcbfa4fa101ace86bea9fe37b548acf0016db60daf0b093354830392b541`. The bounded replay-impact
extension completed with the same population and `LOAD_BEARING` candidate-op total `7,137`;
its digest is `91c5bd3e56b609432c3d3524cbf021649550df4b071bff26f760551434fe6fc3`, with
`PIT_VERSION_EMITTED=392`, `PARENT_SOURCE_UNAVAILABLE=59`, `REPLAY_FAILED=0`,
`LANDED_WRITE_NO_PIT_VERSION=12`, `NO_CANONICAL_OPERATION=31`, `NOT_INDEXED=4`, and
`OPERATION_FAILED=1` (partition valid; 62 parent-level impacts are source-unavailable).
The largest source families remain `undecodable insertion continuation` (`125` PIT rows,
`24` parent-source-unavailable impacts) and `out-of-scope insertion shape (uusi anchor present)`
(`87` PIT rows, `13` parent-source-unavailable impacts). The source-availability residual is
kept distinct from a replay/compiler failure; neither status is evidence that a parser family is
safe to promote.

The CTSF current-head report remains `WARN` with no new billable or typed moves and one resolved
telemetry row (`1978/734:temporal_mismatch 38->36`); its JSON digest is
`2a1bf89242dc0df47dd34fc3e50f78424a02693ea24a37c5cf92d9a0a182ab66`. These measurements refresh
the evidence ledger only; they do not widen replay authority or alter the frozen benchmark.

## Current-head performance seam (2026-08-04; pre-commit `aa6d29ad8`)

The bounded single-statute profile for `2002/1290` showed a real replay hot path rather than a
safe opportunity to parallelize one amendment chain: `execute_replay_plan` is state-dependent,
while the benchmark's cross-statute workers are already explicit and bounded. Per-op apply was
copying the LawVM-owned replay-history capture into a fresh plain list, forcing 1,948 repeated
section-snapshot scans (673,951 history rows examined). The seam now preserves that capture as a
read-only typed history view; tuple/plain callers retain the prior snapshot-copy behavior.

The target run used a bounded 8 GiB/400% cgroup. Profiled wall/cumulative time fell from about
13.9s to 12.0s and function calls from 45.2M to 38.5M. Of 1,948 snapshot lookups, 1,927 now use
the incremental capture index; 21 remain intentionally plain compatibility paths. The old and
new paths are byte-identical for findings (`10648`, SHA-256
`45781460f47412a3d2bd602df98ea214e21b0f6f2a8338339f71e1f3d74b2297`), fold IR
(`32bd5a7e1001b1e19c40eed154253273a842c1ca378e745942634cf3cd46353c`), PIT IR
(`e1de558b16eb0f0f15ec7a7f9e4a4d1c37e2921ea5fb20758ec1675595b076c5`), timelines
(`192df0b2a96e652a1153386188efe5b2a2f6b733238aab86a26e1d08d7103196`), and event counts
(`173` temporal / `19` migration). This is a performance-only repair; no cross-amendment
parallelism is authorized by the evidence.

## Current-head benchmark binding (2026-08-04; `8ee8ebf7c`)

The frozen FI `legal_pit` benchmark was rerun at the exact checkout head
`8ee8ebf7c7eedefa1e1a6fd353d194d78a1a76af`, using the unchanged
`data/finland/bench_corpus.csv` manifest (SHA-256
`1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`), the
`2026-08-04` selection horizon, and eight bounded workers under a 16 GiB/600% cgroup.
The no-save run (`run_20260804T1222`) covered `3,544` scored statutes, one typed crash
(`1998/238` → `2000/588:fi_cross_act_commencement_target_unqualified`), and one
`NO_TRUTH` exclusion (`2017/368`). Mean structural error is `2.67%` (structural accuracy
`97.33%`), Levenshtein is `99.44%`, with `2,459` perfect rows, `2,485` at least 99%,
`2,901` at least 95%, and `328` below 90%. The complete log SHA-256 is
`8872b9b2002ad132b024952c81a7e5e45e6ff0c4699bde849e6528bbd9e06750`.
The result is semantically unchanged from the preceding exact-head measurement; the
identity and test-only commits after `3aa1b7c95` did not widen replay authority or alter
the exclusion/crash boundary. The real CTSF gate was also rerun at this head: the
preregistered typed telemetry move for `1978/734` is now deliberately bound in the
baseline as `temporal_mismatch=36` (total residuals `100`, baseline SHA-256
`76274c3ed109e76e865ec856530df6055f79f94ba20f07ebf840dddad4e16f5b`), and all 35
focused CTSF tests pass.

The requested Finland performance check found no new production hot-path blocker. A
single-statute `2002/1290` run completed replay in `7.3s` (25.10s end-to-end benchmark
process, 3.17 GiB peak RSS) under an 8 GiB/400% cgroup; the exact-head cProfile is
`15.415s` with the known state-dependent replay/elaboration/apply stack. The full
cross-statute benchmark already completed safely with eight bounded workers, so no
cross-amendment parallelism or speculative optimization is authorized by this evidence.

### Deferred-commencement scan follow-up (2026-08-05; `796f9d3ca`)

The next current-head profile found a real repeated-work blocker in
`1734/4-000`: every replay rebuilt the same typed deferred-commencement witness
scan over the archived source corpus. The batch resolver now reuses the
source-owned witness index (the index stores only typed witnesses, never XML
roots) and clears the existing short-lived `id(tree)` metadata caches around
its scan. A real `lawvm bench --statute 1734/4-000 --mode legal_pit` run measured
one shared setup warm-up at `19.30s`, followed by an `8.0s` replay row; the hard
replay gate passed. The materialized-text SHA-256 remained
`7e992e2a1ca06cce23f0ef6b8b14a73539d629fac797b20d2749fd92f5518a60`, with
`12,777` findings and `1,197` write receipts, matching the pre-index run. The
warm-up is reported separately from each row timer and is inherited by bounded
forked workers; no legal-state or evidence accounting is removed.

### Raw body-scope lookup follow-up (2026-08-05; `99dcfac73`)

The next profile isolated the remaining near-budget cost in `2017/320`: the
raw-tree fallback for `_body_scope_for_section_label` was rescanning the same
amendment body 7,568 times (`2.43s` cumulative) during scope recovery. A
bounded cache now keys that lookup by the live amendment-root identity and
normalized section label for one normalization call only; source-model lookups
remain on their indexed owner path, and no XML root survives the phase. The
real legal-PIT replay fell from `10.07s` to `8.05s`. Disabled-cache versus
enabled-cache compile facades are identical (`594` structural ops, `84`
temporal events, `280` migration events, `11,370` findings; aggregate SHA-256
`eda1c065edeac254031b680cfea784e3e432c969b1765697725ccbc0c488fee2`).
Synthetic root-sensitivity and the full FI compile shard pass; this is a
performance-only repair with no new replay authority.

### Empty cited-scope probe follow-up (2026-08-05; `a6ef66b11`)

The next profile found that the cited-version scope bridge recursively compiled
many amendments whose typed section operations had no chapter/part scope and
whose source body supplied no unique chapter. A conservative typed preflight now
stores an empty scope map for that negative class; parser residuals, fallback
lanes, non-section output, explicit scopes, and body-owned chapter witnesses stay
on the full compiler. The real pinned `1961/395` legal-PIT row kept its `20.21%`
structural error and complete warning ledger, while replay fell from `11.22s` to
the `7.7s` CLI row time (about `5.6s` in the direct replay timer); materialized text SHA-256 is
`2eb3e9a82c118a36ba9d3b76c70d5224bd8fbcfe922f1107b587900ab02412cd`.
The positive `2017/320`, `1734/4-000`, and `1993/1501` scope witnesses retain
their prior scores and typed maps; `2017/320` remains the near-budget profile
target rather than receiving a performance exception. The focused FI compile
shard remains green (`181` passed, `11` skipped, `1` xfailed).

### Bounded heavy-lane follow-up (2026-08-05; `8a782c0a7`)

The remaining `>10s` rows were parallel-contention failures, not inherent
single-statute replay cost: serial probes measured `1993/1501` at `9.5s`,
`1734/4-000` at `8.0s`, and `2017/320` at `9.6s`, while a three-worker cohort
kept all three below the gate. The benchmark scheduler now sends rows with a
known replay estimate of at least `8s` through a one-worker lane, preserving
parallelism for the rest and leaving unknown rows subject to the hard gate.
The four-worker full current-head run at this commit had zero performance-gate
violations and preserved the prior headline: `3,544` scored, one `NO_TRUTH`
exclusion (`2017/368`), and one blocking crash (`1998/238` →
`fi_cross_act_commencement_target_unqualified`). The no-save log is bound by
SHA-256 `e47ff63c37ee1c59f9533429f0c71af435eec9b5d8297d2588396b228ff4d42c`.

### Dominant fallback witness: chapter-payload ownership (2025/303)

The highest-impact `undecodable insertion continuation` family is not uniformly a
missing operation. In `2025/303` against parent `2017/320`, the source body places
section `262` beneath the newly inserted chapter `2a`; LawVM therefore emits one
typed chapter insertion whose payload owns `262`, while uncovered-body recovery emits
`chapter_payload_owned` observations for the nested section. The legacy-parser
diagnostic remains a bounded typed residual, but a second section operation would
duplicate payload state and violate ownership. This witness is pinned by
`test_real_mixed_chapter_insert_continuation_is_owned_by_chapter_payload`; it is not
a parser-family promotion target.

### Cross-verb subsection insertion promotion (1988/1272)

The next ranked `out-of-scope insertion shape (uusi anchor present)` witness was a real
parser gap, not an ownership residual: `1988/1272` replaces section 5 subsection 3 and
then adds a new subsection 4 with `pykälään uusi 4 momentti`. The canonical grammar now
reuses the typed anaphoric-sub-target recognizer for that cross-verb `§:ILL` arm, yielding
the declared `REPLACE` + `INSERT` pair with witness `fi.anaphoric_pykala_ill`; no raw-text
fallback is promoted. Synthetic and real-corpus regressions pass, and the bounded full
run at this change has the same semantic score, crash (`1998/238`), and exclusion
(`2017/368`) as the prior head; log SHA-256 is
`dd57d56e22ad69ad193b81e8622b4bde8eb5e0c21f5539393516760a0ba4b551`.

The follow-up accounting repair is `57a95353d`: totality now accepts only the emitted
anaphoric operation's exact descendant coordinate, rule id, and projected witness tokens
when the raw phrase has no explicit host. The three real rows (`1986/824`, `1988/1272`,
`1992/324`) therefore have no residual, while an unowned sibling remains flagged. The
current-head evidence bundle is bound by these unsaved-artifact digests: benchmark
`dd57d56e22ad69ad193b81e8622b4bde8eb5e0c21f5539393516760a0ba4b551` (3,544 scored,
97.33% structural accuracy, 99.44% Levenshtein, one typed crash `1998/238`, one
`NO_TRUTH` exclusion `2017/368`), parser census
`db133d60574740066c74002729d550059b21f5539b2c540f076cab5b2a4bf589` (48,022 scanned,
32,358 amendments, 31,035 clean, 1,323 declines, 95.911% grammar coverage), scope
census `f60bcc2151f10653798823b18b3b8d8fe361ca5f7cd9aa78f2820621e11d2b1e` (32,074
before-fix rows, 29,120 evidenced, 2,954 residuals over 3,545/3,546 compiled statutes,
one typed blocking compile failure), and CTSF `846b9da61925315d527a05b49be58f7be5f1c8781a0142731d66bd16c7d4ce6a`
(PASS; frozen nine-row, 100-residual baseline unchanged). The affected LawVM gate and
release hygiene are green; the Ruff 0.16 effective rule set remains explicitly pinned and
unchanged.

### Typed scope-carrier transport (VTS and jolloin; 2026-08-04)

The next scope-confidence census was rerun after two evidence-only repairs. VTS repeal
extraction now emits an `explicit_source` witness directly from its parsed chapter/section
citation, and the `jolloin` renumber recovery emits an `explicit_source_with_context` witness
from the exact companion target. `LegalOperation → AmendmentOp` transport and producer-tag
augmentation now preserve an already-owned typed witness instead of silently reconstructing (or
erasing) it from tags. Unsupported VTS facets remain residuals; no replay authority or legal text
changed. The synthetic VTS/scope suite passed 152 tests.

The bounded full map (8 workers, 16 GiB/600% cgroup) covered 3,545 of 3,546 statutes: 31,813
candidate rows, 29,120 evidenced rows, and 2,693 remaining typed recovery gaps (`recovered:body`
2,328, `recovered:scope` 296, `recovered:payload` 69). This closes the VTS producer lane and
reduces the earlier scope residual from 2,954 to 2,693; the remaining `uncovered_body_recovery`
and `jolloin` rows are heterogeneous, canonical-operation-missing residuals and are not safe for
count-based promotion. JSON SHA-256:
`91c80b5aba2c47ca1cae7a3ea314f9c3a98d1ad7c50ceb9627b0fdf222f15f8f`. The same typed
cross-act commencement refusal (`1998/238` → `2000/588`) remains the sole compile frontier.

The follow-up `jolloin` closure keeps the grammar-owned `ParseWitness(rule_id="fi.jolloin_renumber")`
as the scope proof, including destinations whose clause omits the enclosing chapter; the generic
legacy `renumber_clause` field is not interpreted as authority. The moment-renumber supplement now
also carries its exact section witness. Focused FI verification passed 109 tests, Ruff, and ty. The
bounded map covers 3,545 of 3,546 statutes with 31,557 candidate rows, 29,120 evidenced rows, and
2,437 residuals (`recovered:body` 2,328, `recovered:payload` 65, `recovered:scope` 44), a reduction
of 256 residuals from the preceding map. No replay state, text, or admission authority changed;
the residuals remain typed and unpromoted. JSON SHA-256:
`4dca565ae9896fffbaae8ef6cafafeddd3a622a97fff6baed8d2d04190879ae5`.

The next producer-family closure made uncovered-body recovery mint a neutral
`LegalOperation` before the `ResolvedOp` shell and admitted only exact canonical-target
equivalence as evidence. No scope carrier was promoted and the strict recovery gate is
unchanged. The bounded map now has 31,557 candidate rows, 31,425 evidence rows, and 132
typed residuals: `recovered:body` 2,305 proved / 23 residual, `recovered:payload` 65
residual, and `recovered:scope` 44 residual. JSON SHA-256:
`973e3bd45d45efdc65adcef12400ba6ee88b1ec8f88aae46be6017019a0f073a`.
The run still covers 3,545/3,546 statutes and retains the typed `1998/238` → `2000/588`
compile frontier; the final 132 rows remain unpromoted pending their own canonical source
witnesses.

The 2026-08-04 architecture review confirms this is the right direction: stop adding
adjacent semantic surfaces, converge one canonical effect/transition account, freeze the
public source/address/selection/pack/checker waists, and leave intrinsic identity,
multi-axis time, proposal branches, and richer document ingestion for after the bounded
release profile. The review is a static assessment of pre-wave HEAD `3423de5d7`; it is not
a current-head certification.

## Ranked work, with decisions

| Rank | Difficult question | Decision / current state | Closure evidence |
|---:|---|---|---|
| 1 | Can any candidate, report, or source-use authorization mutate replay without completing the promotion chain? | **Contained; singleton vertical landed, generalized qualification open.** [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md) separates non-granting assessment, neutral account validation/reconstruction, isolated dry-run/adjudication evidence, and exact-head process-local admission. The neutral dossier boundary now checks content-addressed assessment, dry-run, and adjudication links as well as the selected claim; `ExecutionAuthorization`, legacy permits, and landed writes do not grant mutation authority. Core RC0 now has explicit singleton, ordered all-write, and ordered one-authorized-no-op validation profiles; each remains evidence-plane only. The FI pilot inclusion verifier now scopes fold/timeline residuals to the exact target with a fail-closed rendered-address parser, so a proven-disjoint `section:6` residual cannot masquerade as a `section:2` failure; the residual remains retained in the product evidence. The exact FI singleton now composes a carrier-complete dossier/adjudication projection in the production path. | Qualify heterogeneous FI cases and declare the occurrence denominator without adding another family; the FI strict consolidated-law promotion path remains blocked, and actual receipts must equal the admitted transition. |
| 2 | What does HE `ReferenceExact` actually certify? | **Resolved by separation.** Native LawVM promotion proves `(action,target,payload)` for 61 cells in the frozen cohort. The wire certifies declared `/ToUnicode` payload equality for 44. The new operation overlay durably carries the native proof and cannot enter the wire or authorize replay. | Overlay count equals native RX; overlay loci are a subset of native RX; no payload text; no action/target appears in wire; both lineage ids and equivalence id retained. |
| 3 | May born-digital official HE XML be used when no independent same-representation reference exists? | **Resolved as source-use, not documentary truth.** Authored pins plus manifestation identity can authorize the official source as input. Result remains `Unresolved(NO_INDEPENDENT_REFERENCE)`, unadjudicated, no-replay. | Live CLI happy path and tampered-manifestation full-path rejection; policy matrices; production module-role reachability. |
| 4 | Why are the 44 wire RX cells **not visible-PDF exactness**, and what independent audit could add that evidence? | **Human frontier.** No machine path using the same pixels/text extraction is independent enough. Execute the already-ready blinded 44/44 audit only with registered human engine, sealed Stage A, credential, and exact census completeness. Until then K-22A remains open. | 44 sealed commitments followed by 44 typed verdicts; exact audit-id set equality; no pre-reveal candidate access; report-only statistical bound, never an authority gate. |
| 5 | Is the 2023 HE cohort representative of the 8,435 paired corpus? | **Open empirical scale question.** It is a predeclared complete year, only ~1.3% of the paired corpus. Run stratified multi-year/full-corpus census; do not extrapolate percentages from 2023. | Frozen all-year manifest, per-stratum conservation, year/source-regime results, no dropped documents or cells, saved cross-repo validation. |
| 6 | How should the 1,184 HE unresolved cells be reduced? | **Family-first.** Prioritize the 951 `independent_path_unavailable` cells by construction family, then 151 census-incomplete sentinels. Extend the single independent AKN grammar; never add a shared-parser fallback or optimize the score by dropping fine-grained cells. | Production parser + downstream tests, typed residual reduction by family, negative cases, full saved census comparison, every regression adjudicated. |
| 7 | Is statute PDF↔XML equivalence ready to scale? | **Acquisition-bound.** The one-statute, 15-cell, RX=0 pilot cannot support an equivalence claim. Build a provenance-pinned statute-PDF acquisition manifest before changing semantics. | Multi-statute predeclared sample, raw byte digests, independent reading lineages, total section census, source-regime stratification. |
| 8 | Does fallback parsing have replay authority? | **Only quirks-mode recovery today; strict rejects typed `Recovered`.** The remaining hard gap is not the fallback label but the incomplete promotion carrier described in rank 1. Do not mint authority from `op_id` or “write landed.” Declines now carry a bounded normalized-source witness through the parse result, governed diagnostic, `fi-parse-explain`, and fallback census; this improves triage only and does not promote fallback output. | Full production strict test blocks a recovered op; permissive run emits its finding; future explicit promotion subject binds the recovery rule and proof. |
| 9 | Are all landed writes conserved and mutation-bounded? | **Mostly resolved for FI; cross-jurisdiction closure remains.** FI emits write receipts, observed-write audits, boundary findings, occupancy checks, migration sweeps, and totality assertions. Apply the same typed receipt contract at every frontend seam. | One receipt per landed write, no receipt for no-op, declared/observed set proof, strict blocking on undeclared touch, corpus witnesses per frontend. |
| 10 | Can a legal address rely on labels or positional identities? | **Architecture resolved; implementation open.** [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md) makes provision identity relation-first: established by a checked relation, imported over one exact locus set as a horizon-limited incarnation with entity/prehistory uncomputed, or unresolved. The executable order is scoped imported bootstrap, same-slot exact-Replace continuity/version advance, then one-to-one reassignment as the first lineage-changing family. Address is an assignment occurrence with complete occupancy, never identity; ordered `A -> B -> A` reuse is not a universal identity cycle. Current exact/prefix-wave resolvers and `IdentityLedger` remain observation/address-rekey predecessors. | Census every identity/rekey/assignment consumer and select a real reassignment witness; observe checked bootstrap on `2023/127` §§3–4 with `2024/716` §1 replication; shadow their `2026/87`/`2026/100` same-slot continuity; atomically cut the selected Replace profile with independent checker and scaffold deletion; attach internal timeline joins without placement/PIT change; only then qualify reassignment, one-way `MigrationEvent` projection, and predecessor deletion. No positional keys, invented entity/prehistory, assignment rekey on close, or legal-successor escape after identity failure. |
| 11 | Are temporal semantics complete? | **Architecture resolved; implementation open.** Portable identity lifecycle initially has only open/closed; expiry, suspension, revival, contingency, same-moment conflict, and repeal/reinsert each remain proposition-specific typed algebras until qualified. Materialization closes one exact request over a final-result-backed history subject, totally selects committed version/assignment/negative-space facts into a cut, and either purely assembles a complete legal state or withholds/reports unavailable. It never patches text, reconstructs lineage, repairs topology, or publishes a diagnostic partial cut as complete. | Census the serving materializer and classify the complete-subtree profile; observe request/subject populations from the final timeline result; shadow total selection/cut before assembly; qualify `2026/87 -> 2023/127` with `2026/100 -> 2024/716` replication after checked base/state closure; add overlap-partition relation proofs and independent checker poison tests; converge the qualified branch inside `materialize_pit_ex` with same-wave predecessor deletion. |
| 12 | Is the certificate checker independent of the compiler? | **L0/L1/L3 plus structural envelope, declared coverage attribution, and pinned-policy residue honesty are partially closed.** The substrate checker independently verifies L0 integrity and L1 finite selection; `lawvm.substrate.trace_checker.check_certified_trace` independently folds L3 transitions, payload blobs, checkpoints, byte-anchor/residual obligations, and source-unit → transition / potential-operation → transition links; and `lawvm.substrate.certificate_checker.check_certificate_bundle` composes those with source-byte, projection, residue, bundle-pinned diagnostic-code/kind/disposition checks, policy-root, and certificate-identity checks. Full source→operation/L2 entailment and public envelope admission remain open; do not infer them from these structural passes. | Real 482/2024 producer→checker path is green, including projection-universe and coverage-root reconciliation; tampered source and row-authored policy effects must be rejected. Every claimed state node still needs source/op/receipt/admission evidence. |
| 13 | Are projections safe to use as authority? | **Architecture resolved; implementation audit ongoing.** [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md) requires one plane and explicit authority/root/coverage/rebuild/import semantics per public schema. Projections are pure re-derivable views; overlays and evidence assessments cannot impersonate process-local admission or legal state. | Machine descriptor registry, emitter/consumer gates, static boundary ratchet, and round-trip deletion/rebuild with unchanged legal state. |
| 14 | Are regexes deciding law past the typed waist? | **Open census/migration program.** Keep bounded predicates; replace phrase families with one structured recognizer. No later-stage raw-text semantic reach-back. The current fallback-impact ranking says to prioritize source-witnessed subfamilies by replay/PIT effect, not to chase zero fallback: `undecodable insertion continuation` has 143 rows, of which 120 emitted PIT versions and 23 hit a source-unavailable parent; `out-of-scope insertion shape (uusi anchor present)` has 114 rows, of which 83 emitted PIT versions and 13 hit a source-unavailable parent. There were no genuine `REPLAY_FAILED` impacts in this pass. These are heterogeneous families, not a promotion target by count alone. | Registered classifier inventory, adversarial performance tests, one-parser parity/deletion gate, typed residue for every unmatched construction; each promoted subfamily must carry a real source witness and downstream replay comparison. |
| 15 | Is Finland’s latest oracle score a reliable objective? | **No.** It is a regression surface. Preserve over-retention, classify deterministic gaps/manual frontier/oracle-suspect, and publish authority-aware metrics beside raw similarity. | Fresh saved full-corpus run, source-faithful node investigations, explicit oracle-suspect journal, no score-driven deletion. |
| 16 | Is UK replay ready to claim consolidated legal state? | **No.** The saved UK evidence line explicitly makes no replay/canonical-effect/dry-run claim and carries 12,556 unresolved residual tiers. Prioritize source closure, effect lowering, commencement/extent, and conserved apply before text score. | Source-complete curated strata; every effect accepted/rejected with receipt; no oracle alignment in source-first claims; PIT examples. |
| 17 | What blocks US federal coverage? | **Target grammar and operation composition.** The observed wall (23/231 exact; 22,050 unresolved targets; 23,546 unlowered effects) is not an apply-tuning problem. | Canonical target parser families, typed unresolved reduction, multi-op composition tests, no broad target search. |
| 18 | What makes NZ more than a dry-run frontend? | **Validated transition reconstruction and exact-state process-local admission.** Current ~11% end-to-end coverage is diagnostic. Admit only source-grounded typed operations through conserved apply. | Real source witnesses, neutral account validation/reconstruction, exact-state admission evidence, mutation receipts, PIT output, explicit remaining denominator. |
| 19 | What is the right work for Norway, Sweden, and Estonia? | **Authority/source ceilings first.** Complete source acquisition lineage and honest authority classification before score chasing; harmonize only proven-shared core shapes. | Per-jurisdiction source closure and residual census, proof carrier, conserved apply, real-corpus PIT witnesses. |
| 20 | When should frontend concepts enter core? | **Only after the shape is proven across frontends.** Core owns address/IR/tree/timeline/evidence/authority primitives; local drafting grammars remain local. | At least two independent frontend implementations with identical semantic shape and deletion of duplicate kernels after migration. |
| 21 | Are unsupported lanes and exceptions totally accounted? | **Partially resolved.** Continue replacing bare filters, catch-and-continue paths, and dynamic tuples with `FilterResult`, typed residuals, and named diagnostics carrying source snippets. | Conservation equations at every seam; static no-swallow gate; full-path guard-liveness tests. |
| 22 | Are benchmark and evidence artifacts fresh and reproducible? | **Open operational discipline.** Every headline needs code revision, source snapshot, selection horizon, authority regime, and saved comparison. | Current integrated run plus per-jurisdiction saved manifests; no unversioned “latest” claims. |
| 23 | Can OCR/vision close scanned-source claims automatically? | **Not as authority by itself.** OCR/vision is an overlay proposal source. Shared-pixel or shared-model agreement is not independent documentary truth; ambiguous scans terminate in `HUMAN_REQUIRED`. | Disjoint-source or calibrated external audit evidence; otherwise typed unreadable/ambiguous verdict and no replay. |
| 24 | Which maintenance work has highest leverage? | **Boundary ratchets and dead-code reachability.** Stale architecture ledgers and born-dead semantic modules create false confidence. Keep module-role, naming, shard ownership, and documentation-language ratchets monotone. | Canonical affected CI; dead/test-only sets shrink; docs claims are mechanically linked to executable witnesses. |
| 25 | What computation lifecycle is genuinely shared across propositions? | **Shared mechanics, nominal semantics.** Exact claim, producer, computation reference, independent check, assurance seal, retention, and reuse obey one law. Outcomes, accounts, terminals, evidence/residual species, coverage, assessments, checks, and checked wrappers remain proposition-specific. `StageResult` and `PhaseResult` are transitional/predecessor carriers, not evidence for a universal result bag. Retained bytes need a real consumer and separate identity; storage belongs to a boundary; reuse never admits mutation. | Read-only constructor/consumer/optional-value/merge/store/reuse census; one real family with nominal outcome/account/check; root and poison tests; production reachability; one-way compatibility projection; predecessor deletion; whole-account cold/warm parity only when a real retained consumer exists. |
| 26 | What proves exact reuse and safe incremental reconstruction? | **A complete current dependency account, not a cache hit.** Each stage owns and qualifies its closed semantic dependencies, complete-population requirements, freshness obligations, comparison policy, and invalidation relation. Freshness is asked again for the current request. Exact reuse preserves the full checked computation/account. Population reconstruction freshly enumerates current units, uses intrinsic identity or a checked crosswalk, retains removed-prior rows, and rebuilds global accounts. Unknown edges or unproved fanout block reuse or invalidate the whole stage. | Dependency/ambient-input census; one production stage contract; per-dependency perturbation and omitted-neighbour falsifiers; current freshness adverse paths; cold/warm full-account parity; new/changed/reused/withheld/unavailable/removed conservation; global-invariant rerun; no transition-admission bypass; delete or demote storage-coupled predecessor semantics. |
| 27 | What owns legal topology and address-space closure? | **Architecture resolved; implementation open.** [LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md) separates exact source topology, total source-to-legal interpretation, ordered legal locus forest, positive and explicit-negative occupancy, identity assignments, transition topology consequences, PIT assembly, and publication topology. Current `LegalAddress` remains a one-way locator projection during migration. A materializer cannot synthesize a legal parent or repair placement from a rival fold, source identifier, wrapper overlap, oracle, or rendered shape. | Census the full Finland source/legal/publication topology route; qualify one simple transparent `statuteProvisionsWrapper` family through checked base/state and topology-preserving Replace; assemble with all late owner reads replaced by raising sentinels; project wrappers one way; delete the selected-family post-PIT repair; then falsify on `2002/1248` mixed hierarchy and `2009/1182` operative/attachment compartments. |
| 27 | What is the semantic output of whole-work source compilation? | **A checked frontend-local program, not a source-order replay state.** The exact selected source-use population first receives one complete source-compilation plan. Nominal source-unit computations conserve every formula/member/output, and a separate assembler freezes one plan-ready whole-work program/account. Compiler order and legal effective-time order remain distinct. Live-state reads are evacuated to immutable source context, exact binding requirements, bounded pre-plan refinement/withholding, or projection/deletion. Core promotion waits for a second real frontend. | Current-head `ReplayPlan`/`ReplayState`/`process_muutoslaki`/`PhaseResult` census; exact Finland amendment computation/check for the two-member Replace witness; direct transition consumption and predecessor deletion; complete source plan; program assembly/check; incumbent-history-adapter parity; state/mutation poison tests; maintained planner direct consumer; second-frontend comparison before Core promotion. |
| 28 | What is the exact origin of legal history? | **A checked base origin, not `StatuteContext.base_ir`.** Exact selected base-source roles and compartments receive a total source-to-legal account and produce either an enactment-genesis programme or an imported legal-state snapshot. Source gaps remain gaps; later amendment content cannot be retrojected into original genesis; enactment text is not automatically one simultaneous state; the planner alone commits genesis waves or an exact imported seed. Finland owns the first implementation, and Core promotion waits for a second frontend. | Complete the transformation-level Finland base producer/consumer census; land an observation-only source-set/checker; shadow qualified genesis for `2023/127` and replication `2024/716`; require `1990/1295` to withhold full genesis; make the whole-work program consume the checked origin with predecessor deletion; integrate one exact planner/history adapter after the current timeline owner stabilizes; add a real imported-snapshot witness; close compartments and identity bootstrap; compare a second frontend before Core promotion. |
| 29 | What owns the choice of compiler sources? | **Candidate-neutral requirements and total checkpointed selection, not an already chosen `SourceUseDeclaration`.** The source owner enumerates exact requirements and a complete frozen candidate universe before parsing, gives every candidate/requirement/group one terminal, and freezes one immutable selected set. Candidate-metadata closure, selected-read availability, and compilation availability remain distinct. Selected-source identity excludes the complete decision/account identity. Read/parser failure cannot reselect; provider failover is transport-only for the same selected revision and digest. The semantic read owns immutable bytes, and a separate compiler-input binding proves their consumption. Historical selection remains distinct from currentness. | Census chooser/fallback/role/identity/read/raw-byte consumers; observe requirements and frozen universes for `2026/87 -> 2023/127` plus `2026/100 -> 2024/716`; shadow pure selection without I/O; independently check universe, selection, read binding, and compiler input; test ambiguity, unreadable selected source with readable alternative, parser-invalid selected source, exact-replica success/digest mismatch, mutable-buffer rejection, and selected-but-unconsumed conservation; cut the real source-unit consumer over with same-wave chooser/fallback/reread/post-hoc-owner deletion; base-source groups and a second frontend follow before Core promotion. |
| 30 | What establishes legal absence? | **A checked transition-created negative fact, never missing positive content.** The first product is address-locus state for one exact whole-node permanent repeal. Incarnation closure is a separate identity-qualified strengthening. The transition atomically emits structural removal, the negative opening event, and a complete account; the incumbent history projects the checked occurrence and PIT selects it without source/operation/compile/migration reach-back. Null content and tombstones are one-way compatibility projections. | Complete absence/repeal/tombstone/expiry census and select one real witness; frontend-local consequence shadow and independent checker; atomic transition producer with rollback tests; incumbent-history projection parity; PIT cutover with predecessor deletion; identity/rebirth strengthening after lineage; second-frontend falsifier before Core promotion. |

## Execution batches

The safe batching boundary is dependency-based, not “all hard questions in one semantic patch”:

1. **Authority batch:** ranks 1, 8, 9, 12, 13, 21, 25. This establishes the proof and conservation
   substrate other work may rely on.
2. **Finland evidence batch:** ranks 2–7, 14, 15, 22, 23. The overlay and official-source consumer
   are closed; corpus scaling, independent grammar coverage, statute acquisition, and human audit
   remain separately measurable.
3. **Identity/temporal batch:** ranks 10–11. These are core changes with tree-wide blast radius and
   require the full canonical gate.
4. **Frontend promotion batch:** ranks 16–20. Each jurisdiction keeps its local grammar, but adopts
   the shared proof/receipt/identity waists after those are stable.
5. **Computation-owner batch:** ranks 25–30. Close nominal computation,
   dependency, compiler-source-selection, source-program, base-origin, and
   legal-negative-state owners in dependency order;
   observation scaffolds do not count as consumer cutovers.

The manual frontier is deliberately not delegated to a language model as if it were a coding
question. Human visible-source adjudication, contingent legal commencement, and genuine source
ambiguity remain typed work objects until the missing authority arrives.

Cross-jurisdiction sequencing is tracked by typed boundary rather than a jurisdiction score in
[FRONTEND_MATURITY_BY_WAIST.md](FRONTEND_MATURITY_BY_WAIST.md). Its classifications are
conservative implementation accounts, never replay authority.

## Current-head evidence and finite-selection disposition (2026-08-05)

The latest full Finland legal-PIT measurement was run at checkout `fc4cab56c` (the branch
advanced afterward only through UK-only merges, now at `af5f941bf`).  It used four bounded
workers, `--selection-as-of 2026-08-04`, one-thread native libraries, and no saved benchmark
artifacts.  The command log digest is
`31c771b04ce27ecd965a28b223bdf6cdd581654c925777714c17569772981414`.  The frozen corpus
manifest is `data/finland/bench_corpus.csv`
(`sha256:1e42b9c1b2c30c7abe1af2cdb29c695fb5bfb2b450f0831bd85941e1563ca8c8`).  The earlier
semantic-base checkout `22669c5b5`/`cab21e050` remains the binding point for the parser and
scope census artifacts below; those Finland scope commits changed only LS-05 evidence
classification, not replay authority or legal-state semantics.

The current-head legal-PIT benchmark scored `3,544` statutes,
with one `NO_TRUTH` exclusion (`2017/368`) and one blocking crash (`1998/238`,
`fi_cross_act_commencement_target_unqualified`).  Mean structural error was `2.67%`;
`2,459` rows were perfect and `2,901` were at least `95%`.  The replay-only hard `10s`
gate passed for every scored row after the bounded commencement-index warm-up (`19.33s`
setup, outside row timing).  Levenshtein accuracy was `99.44%`; the no-save run had
`2,459` perfect rows, `2,485` at least `99%`, `2,901` at least `95%`, and `328` below
`90%`.

The crash is source-frontier evidence, not a replay repair candidate: `2000/588` names annex 3 §1
of `1998/238` (with `1999/1195` as the intervening amendment), while those source XML documents
expose only attachment links to PDFs and no addressable annex tree.  Until an authoritative
attachment lane supplies the target and replacement, the blocking residual is the source-faithful
result.  The `2017/368` exclusion remains a localized `NO_TRUTH` item and is not converted into
an empty statute or a guessed replay.

The read-only census refresh is bound by artifact digests: parser
`05da3a8aca810780a6e118737a4ef9fa12af377ac39fa70476afee3f3a7a60c0` (48,022 scanned, 32,358
amendments, 31,035 clean, 1,323 dropped); scope
`7033069b1f81904c21955b4f0764bfe087413d5434f82746d68a299aa7671b68` (31,557 pre-fix rows,
31,498 evidence, 59 residual over 3,545 succeeded statutes), with scope log
`0bd44a761d15016d8358e921c8a16ddc7f95a963f6b37ea172742bfb49d888e8`.  The payload recovery
family accounts for all 65 of its rows, and three independently named recovered-scope paths
(`fi.historical_top_level_kohta_as_subsection`, `item_and_moment_target_supplement`, and
`repeal_reenact_normalized`) account for eight more through the typed canonical-target proof.
The remaining residuals are `recovered:scope`/`producer_family_not_selected` (36), chiefly
ceremonial/act-wide recoveries with empty canonical targets, and
`recovered:body`/`canonical_legal_operation_missing` (23).  This is an evidence-accounting
promotion only: recovered operations remain non-authorizing and target mismatches remain typed
residuals.  Fallback replay/PIT
`67d4c81ae3f46327208b3f7b5e3d9d9e0968a2ae5c7dd7f3629edfa8d7973163` (488 load-bearing rows,
383 PIT versions, 58 source-unavailable, 30 no canonical operation, 12 landed-without-PIT,
1 operation failure, 4 not indexed, zero replay failures), with fallback log
`e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`; and CTSF
`846b9da61925315d527a05b49be58f7be5f1c8781a0142731d66bd16c7d4ce6a` (`PASS`, no billable or
typed moves).  The top impact families remain undecodable insertion continuation/tail and
out-of-scope insertion/target-position shapes; they remain typed residual work, not authority
candidates.

The `.tmp/finite_selection_algebra/` bundle remains a non-normative discovery artifact. An adversarial
review rejected normative or production landing: unresolved event references can appear resolved;
the trust anchor omits policy/override roots; FI’s last-day temporary/background handoff and detached
expiry horizons are not represented; tombstone/placeholder projection and branch choice are unproved;
root domains need a semantic crosswalk; and per-address cells do not prove migration or tree-boundary
coherence. Bank only a test-only RC0-cell crosswalk (fact population/status/selected node, never root
byte equality), with one synthetic and one real fixed-date singleton plus expected-unsupported witnesses
for those cases. Stop if it needs raw text, oracle policy, branch/migration synthesis, a public schema,
or heterogeneous populations.

## Saved evaluation artifacts

- Run CSV: `data/bench_runs/20260715T1602_integrated-20260715.csv`
- Evidence: `data/bench_runs/20260715T1602_integrated-20260715.evidence.json`
- Diagnostics: `data/bench_runs/20260715T1602_integrated-20260715.diagnostics.jsonl`
- History label: `integrated-20260715`

These paths are local benchmark artifacts in the configured data store. They are evaluation
evidence, not replay authority and not substitutes for per-node source witnesses.
