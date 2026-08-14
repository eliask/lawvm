# Switzerland frontend — tranche 1

The Switzerland frontend is currently an acquisition/evidence surface for
Federal law only.  Its bounded scope is post-2022-05-30 Fedlex material in
German, French, and Italian, with Official Compilation publications as the
change-bearing source and Classified Compilation versions as comparison
witnesses.

The current implementation owns:

- exact Work → Expression → Manifestation → exemplar provenance;
- raw response and farchive acquisition boundaries;
- typed `LegalResourceImpact` inventory rows, including rejected and unresolved
  rows;
- applicability-dated transition keys and multilingual source-completeness
  bundles;
- lossless AKN source trees and independent DE/FR/IT whole-article candidate
  lanes;
- n-ary alignment/admission, expression-local lowering, dry-run write
  receipts, observed-write audits, mutation-boundary proofs, timelines, and
  non-authorizing evidence projections;
- resumable manifest hydration with typed conflict diagnostics and read-only
  transition/source-tree/diagnostic/evidence CLI projections.

It deliberately does not infer payloads from snapshot diffs, silently resolve
missing language/source cells, or grant replay authority.  The whole-article
operation family remains profile-blocked pending a reviewed claim profile and
exact before/after/CC agreement evidence.  One source-complete OC/CC cohort is
now banked and pinned by
`jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json`; that
fixture is evidence only and remains non-authorizing.  All CLI status and
evidence surfaces therefore report no replay claim.

The next promotion steps are a reviewed strict claim profile and
three-language before/after agreement packet over the banked cohort.  A
supported operation family may be promoted only after its immutable
before-tree dry-run, mutation-boundary proof, following-consolidation
comparison, and three-language parity checks are independently evidenced.
