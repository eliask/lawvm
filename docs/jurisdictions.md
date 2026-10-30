# Jurisdiction Status

LawVM is a shared replay kernel plus jurisdiction frontends. Frontend maturity
depends on source availability, legal authority of the available surfaces,
commencement data, and how much replay evidence has been implemented.

## Current Maturity

| Jurisdiction | v0.1 Status | Current Claim | Main Caveat |
| --- | --- | --- | --- |
| Finland | Reference frontend | National-scale amendment replay proof; 2026-04-16 snapshot measured 0.65% mean text distance against archived Finlex witness surfaces. | Finlex XML/HTML can diverge; some source XML and corrigenda need special handling. |
| Estonia | Experimental consistency frontend | Replay can be used to check authoritative Riigi Teataja consolidated text for candidate inconsistencies. Riigi Teataja confirmed and corrected one LawVM-reported omission in `Audiitortegevuse seadus` § 95^2(1). | Authoritative consolidation changes the truth model: replay is consistency evidence, not the primary legal surface. |
| United Kingdom | Experimental effects/version frontend | UK work is oriented around effect feeds, extent, commencement, and version graph reconstruction. | Commencement, extent, and prospective effects make naive text replay insufficient. |
| New Zealand | Experimental dry-run plus narrow actual-replay frontend | API-acquired source corpus with dry-run proofs against the official point-in-time XML oracle, plus an opt-in, fail-closed actual-replay lane for four operation families: direct repeal, single text substitution, whole-provision structural replacement, and whole-provision/nested insertion. The actual lane materializes only transitions whose complete change window is dry-run-verified and re-confirms the materialized target slice against the oracle. | Actual replay is intentionally partial: unverified operations block their whole transition, and unsupported families remain typed dry-run frontiers. Dry-run and actual-replay coverage must be reported separately from similarity. |
| Poland | Source-first DU frontend with conservative semantic v1 | Official ELI/Sejm identities and manifestations, immutable Farchive response observations, structural source IR, typed amendment AST/lowering, dry-run/shared-seam replay, commencement/correction/checkpoint evidence, and one-way comparison. | Corpus-wide unsupported families remain typed residuals; official publications own semantics and checkpoint/oracle surfaces never repair replay. See `notes/POLAND_FRONTEND_START_2026-08-11.md`. |
| Norway | Experimental | Structured source work exists, with replay and verification experiments. | Broad source availability is weaker before roughly 2001, so historical replay coverage has a hard source ceiling. |
| Sweden | Experimental | Source/current/official-act lanes exist for replay experiments. | Broad source availability is weaker before roughly 1999, limiting complete historical replay. |
| EU | Exploratory | Acquisition and treaty/act modeling experiments exist. | Not part of the v0.1 proof claim. |
| US federal | Exploratory | USLM Public Law and U.S. Code acquisition, candidate lowering, and dry-run accounts. | Not part of the v0.1 proof claim. |
| Switzerland | Experimental alignment frontend | German, French, and Italian expression alignment with typed cross-language admission. Not a portable replay permit. | Alignment is not a claim that Swiss replay is complete, and it is outside the v0.1 proof. |
| Japan | Experimental source and bounded-replay frontend | e-Gov and Diet source histories, observed state, typed lowering, and bounded dossier/replay. | Bounded replay is not national-scale proof and is outside the v0.1 proof. |
| South Korea | Experimental observed-history frontend | Observed source histories and bounded typed amendment-replay families. | Bounded families are not a claim that Korean replay is complete, and they are outside the v0.1 proof. |
| Open Law | Experimental codify audit | Audit of an explicit `codify:*` operation language against publication snapshots. `codify:expire` records a lifecycle tombstone, not a body deletion. | Not part of the v0.1 proof claim. |

## How To Read These Claims

Finland is the zero-to-one construction proof. It shows that human-written
amendment streams can be compiled into auditable legal text-state to a very
high extent on a real legal system.

The other frontends are important because they test whether the core model
generalizes, but v0.1 does not claim equal maturity across jurisdictions.
Different jurisdictions expose different truth surfaces:

- amendment acts;
- official gazettes;
- authoritative consolidated law;
- editorial consolidated law;
- effect feeds;
- corrigenda;
- XML, HTML, PDF, and cached archive snapshots.

LawVM's job is to keep those surfaces separate and classify disagreement rather
than force every jurisdiction into Finland's replay-first shape.

New Zealand illustrates this. Candidate operations are first applied to an
immutable parsed before-version tree and compared against the archived
on-or-after point-in-time XML as a *dry-run* proof. A separate, narrow
actual-replay lane consumes only those verified operations, materializes one
transition at a time, and fails closed when any declared operation lacks a proof.
`lawvm bench -j nz` scores that actual-replay lane; it keeps replayed,
fail-closed-blocked, refusal-only, and verification-failed transitions separate
from similarity. The relevant commands are:

- `lawvm nz-corpus build-corpus` — generate the curated bench corpora
  (`data/nz/bench_corpus.csv`, ~2383 works with at least one amendment
  operation, plus a smoke slice);
- `lawvm nz-corpus dry-run` / `dry-run-oracle` — dry-run candidate operations
  for a work and compare the after-tree to the archived oracle;
- `lawvm nz-corpus dry-run-corpus` — run the dry-run surface across a work
  population as a scoreboard;
- `lawvm nz-corpus dry-run-north-star` — report a coverage fraction whose
  denominator is pinned to ground-truth history-note operation witnesses, so the
  number is comparable across cycles instead of growing as extraction improves.
- `lawvm nz-corpus replay-actual --work-id ID` — materialize only the four
  fail-closed actual-replay families for one work;
- `lawvm bench -j nz` — score the actual-replay lane over the curated NZ bench
  corpus, with replay coverage and residual classes kept separate from scores.
