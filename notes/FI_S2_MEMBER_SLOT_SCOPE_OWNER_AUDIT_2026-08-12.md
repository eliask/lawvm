> **Status (2026-11-07):** Historical.  The production builder for this
> fixed `2022/526 -> 2021/978` account, its replay sinks and its apply
> adapter are deleted: they were a statute-specific profile with no
> reusable construction.  The comparison that remains qualifies direct
> processing of `2022/526` against `2021/978` only: IR, operations,
> receipts, audits, mutation events and findings were equal, and the two
> S2 apply-occurrence observations are retired deliberately (2 → 0).
> Full replay, timeline and PIT equivalence are unproved, because replay
> refuses upstream.  The audit below records what was observed.
>
> **Status (2026-08-12):** R3a account banked.  This is an evidence-plane
> composition decision for the fixed `2022/526 -> 2021/978` witness; it does
> not qualify §45a, create an entity identity, or grant replay authority.

# FI S2 member/slot/scope owner audit

## Pinned production observation

The normal
`replay_xml_for_test("2021/978", mode="legal_pit")` path was used only as an
observation source; no legacy binder rows were used to construct the account.

The first parser invocation for `2022/526` is grammar-owned and contains:

| parser group | action | member count | targets |
|---|---|---:|---|
| group 0 | `REPLACE` | 7 | `40/2/3`, `42/1/4`, `45`, `46`, `47`, `48`, `appendix/5` |
| group 1 | `INSERT` | 3 | `40/2/4`, `40/3`, `45a` |

Every row is a typed `RefAmend` with a legal address, action, token span, and
parser witness.  The repeated span for `45`–`48` is parser-owned shared source
evidence, not four independent source clauses.  The `appendix/5` node is a
real source member and may not be erased because it has no canonical op.

The affecting canonical stage observed on that same production path contains
9 `ResolvedOp` values with `CoverageCertificate(unit="candidate_ops",
total=9, owned=9, residual=0, violation=0)`.  Its findings retain the
material facts needed by S2, including sparse payload completeness and four
`ELAB.SPARSE_SLOT_BINDING` rows.  The stage is neutral and has no residuals,
but it has no independent source-member denominator or content-addressed
member/account root.

The registered source witness is the exact archive-backed artifact hash
`sha256:f685cdd0be7b0c81faa57a475fd9595ae9cdeb99f4d950d7fe1a048c774b3045`
and clause hash
`sha256:f3da3772380cea2853e4ee108715a895a15fdff29f3a1fc2937bd5c6c363535f`.
The account fails closed when either is replaced, rather than treating a
caller-supplied hash as sufficient source identity.

The resulting relationship is therefore `10 source members / 9 canonical
operations`, with at least the appendix member unmatched.  The canonical
stage's 9 operations include the typed `45a` recovery insert; that does not
make `45a` a qualified creation observation.

## Existing owner inventory

| Fact | Current owner | S2 disposition |
|---|---|---|
| parser groups, `RefAmend` action/address/span/witness | `ClauseParseResult` / `ClauseAST` | consume directly |
| canonical operation/effect/target/payload | `ResolvedOp` and `StageResult` | consume directly |
| sparse slot findings and payload-completeness facts | canonical stage findings / FI elaboration | retain as typed slot/status rows |
| source bytes and source witness | acquisition / `FiSourceWitnessProjection` | bind artifact and byte witness |
| source history/currentness | `FiHistoricalSourcePopulationQualification` | cite only; currentness/correction stay nonclaims |
| legacy selected source-group rows | `FiSourceGroupBinding` | forbidden as S2 input |
| parser result at replay boundary | local `canonical_parse_result` in `process_pipeline.py` | missing typed sink; concrete composition gap |
| source↔canonical total account | `fi_s2_member_account.py` | fixed-profile evidence carrier |

The existing `canonical_op_stages_out` sink is insufficient: it preserves only
the canonical value/stage findings and cannot expose the parser-owned source
population.  The existing sparse-slot compatibility sinks are dynamic
projection rows and cannot serve as a stable S2 identity or totality waist.

## Decision and implementation boundary

The implemented narrow, opt-in, evidence-only S2 result carrier and sink is
`FiS2MemberSlotScopeAccount` through `ReplayXmlSinks.fi_s2_member_accounts_out`
for the fixed
`2022/526 -> 2021/978` production path.  The carrier must keep two distinct
coverage accounts (source members and canonical operations), a named relation
row for each matched pair, the unmatched appendix row, all slot/scope facts,
stage/parser findings, residuals, source/artifact witness, and neutral
authority.  It must be permutation-stable and must not expose a selected
singleton, apply subject, entity identity, or mutation permit.

The production builder consumes the live `ClauseParseResult` and the live
canonical `StageResult` at their existing process seam.  It must not reparse
raw text, reconstruct source members from the legacy binder, or silently
discard nonblocking findings.  Any mismatch, duplicate, missing member, slot
change, scope facet loss, foreign artifact, or parser fallback is a typed
blocked result with all observed units retained.

The bounded implementation is covered by the real archive-backed sink,
appendix-removal, payload/profile, parser-fallback, permutation, unsupported
node, duplicate-join, foreign-artifact, exact-slot-census, and sink on/off
neutrality tests.  It pins the fixed 10-member source census and the 9-member
canonical payload/scope profile; a changed payload or scope becomes a typed
blocked account while all observed rows remain inspectable.

This account does not dispatch R3b group qualification or R3c §45a creation.
Those remain blocked until the total account is implemented and independently
reviewed.  S2 status is `BANKED observation account; R3b/R3c promotion_blocked`.
