# US dry-run findings — first end-to-end Title 11 proof

Status: descriptive. Records the result of the first US dry-run (P7.5) proof and
the typed residuals it surfaced. The dry-run is a witness comparison, not a
replay claim (`replay_authorized=False`).

## Proof window
- Title 11 (Bankruptcy), positive-law, amendments target the USC directly.
- before = USC 2023 annual edition; after-oracle = USC 2024 annual edition.
- Window amendments = Public Laws whose source-credit first appears in the 2024
  edition. Adjacent-edition deltas: 2022→2023 empty; 2023→2024 = PL 118-42 only.

## Result
- Oracle changed-section set (a fact of the two editions): {§109, §507, §1182}.
- Lowered + claimed: {§507(d)} — the one in-Title-11 op PL 118-42 carries
  (PL 118-42 is a 197-instruction omnibus; only §507(d) resolves to Title 11;
  the rest become typed `target_non_us_code` / `target_unresolved` findings, not
  hijacked targets).
- Agreements: 0. Typed residuals: §507 `oracle_suspect` (see F1), §109 + §1182
  `missing_source` (see F2). Witness-anchored coverage 0/3.

## F1 — editorial insert-after spacing (§507(d)) — RESOLVED (stays oracle_suspect)
Enacted (PL 118-42): "Section 507(d) … is amended by inserting
\"excluding subparagraph (F)\" after \"(a)(8)\"."
- before text: `…(a)(8), or (a)(9) of this section…`
- oracle after: `…(a)(8) excluding subparagraph (F), or (a)(9)…`
- faithful materialization of the enacted instruction: `(a)(8)excluding…`
The USLM `<quotedText>` literal is `excluding subparagraph (F)` with **no leading
space** (verified against the source bytes): this is case (ii) — the published USC
inserts a **courtesy space** the enacted amendment does not mandate. We do NOT
invent the space; the lowering preserves the faithful `(a)(8)excluding`.

Resolution: the OLRC insert-after-anchor courtesy space is now modelled as a
declared editorial normalization (`_EDITORIAL_INSERT_AFTER_PAREN_SPACE_RE`,
generalized F1). The residual is **demoted from `lawvm_wrong` to `oracle_suspect`**
by the editorial projection (a `)`-adjacent space is the SOLE divergence), never
repaired to the oracle. The projection is applied symmetrically to both sides and
provably cannot manufacture a false agreement between texts that differ in any
other character (pinned by `test_norm_editorial_undoes_insert_after_anchor_courtesy_space`).
The classification fix also confirms §507(d) is an **insert-after**, not a
strike-and-insert: anchor `(a)(8)`, inserted `excluding subparagraph (F)`.

## F2 — sunset reversion, not amendment (§109, §1182)
The 2023→2024 changes to §109 and §1182 are NOT textual amendments by any public
law in the window. They are the **expiry of a temporary provision**:
- §109: chapter-13 debt limit reverts `$2,750,000` → `$250,000` (adjusted).
- §1182: subchapter-V "debtor" definition collapses from the expanded SBRA form
  back to "means a small business debtor".
This is the SBRA debt-limit increase (PL 116-54, extended by PL 117-5 to
June 21, 2024) **sunsetting**. No public law amends these sections in 2024; the
text reverts because the temporary overlay expired.

Consequence: amendment-replay alone cannot produce these reversions. US has
material temporary/sunset mechanics that require LawVM's temporal/expiry model
(temporary overlay + expiry reversion to the prior permanent version), not op
lowering. The dry-run's `missing_source` was correct at the amendment layer and
correctly refused to invent an amendment.

## Sunset/temporal (F2 resolution)

The temporal layer (`src/lawvm/us_federal/sunset.py`, wired into `dry_run.py`)
now distinguishes a sunset reversion from a still-un-lowered amendment. For each
oracle-changed section the kernel did NOT claim (an otherwise-`missing_source`
gap), the detector consults the after-edition's editorial notes and the prior
editions before settling on `missing_source`, and reclassifies the disposition
to **`sunset_reversion`** (a new typed disposition) when there is evidence —
never a guess, never a repair-to-oracle, `replay_authorized=False` throughout.

**Mechanism.** The USC annual edition carries a section's temporal mechanics in
its editorial notes (`note-head`/`note-body`), which the statutory comparison
surface excludes. `source_tree.py` now also extracts those note blocks (new
`UscSection.notes` + `iter_section_notes(...)`) **without** changing the
statutory-text surface. The detector models the expiring provision with the
shared core temporal types — a `ProvisionVersion(variant_kind="temporary",
expires=<sunset date>)` reverting to a `ProvisionVersion(variant_kind=
"permanent")` — not a bespoke model. A reversion is asserted only with evidence:

- **(a) prior-edition text match** — the after-text equals an EARLIER permanent
  edition's text (the permanent form the section reverts to); and/or
- **(b) sunset note** — a temporal note ("Effective Date of YYYY Amendment",
  "Termination Date", reversion language, or a "Prior to amendment, text read as
  follows: …" quote matching the after-text) whose computed sunset date falls
  inside the edition window. The SBRA re-extension form "effective on the date
  that is N years after MONTH DD, YYYY" is parsed to its ISO sunset date.

Channel (b) requires both an in-window sunset date AND a reversion anchor
(reversion language or a substantial quoted-prior-text match) — a bare effective
date with no reversion semantics is an ordinary amendment, not a sunset, and is
emitted as a typed `us_sunset_temporal_note_present_but_reversion_unproven`
finding (self-evidencing, carrying the offending note), never a reversion claim.

**§109 / §1182 result (2023→2024 window, run from the canonical archive with the
2018/2022 prior editions loaded):**
- Oracle changed-section set: {§109, §507, §1182} (unchanged).
- §109 → `sunset_reversion`. Witness: sunset date **2024-06-21** (PL 117-151
  §2(i)(1)(A) is "effective on the date that is 2 years after June 21, 2022"),
  AND the 2024 §109 text reverts **exactly** to the **2018** edition's permanent
  text (channel a). The temporary version (`expires=2024-06-21`) and the prior
  permanent version are both modelled.
- §1182 → `sunset_reversion`. Witness: the same sunset date **2024-06-21**
  (PL 117-151 §2(i)(1)(B)), AND the Amendments note's quoted prior text "The term
  'debtor' means a small business debtor." matches the 2024 §1182 text
  (channel b; §1182 was added by SBRA in 2019, so no earlier full-section
  edition matches — the quoted-text channel carries it).
- `missing_source` for this window is now **empty**; the two reversions are
  surfaced under `sunset_reversion_sections` in the north-star and as
  `temporal_mismatch`-family residuals in the agreement surface. §507 is
  unaffected (it stays the F1 `oracle_suspect` claimed section).

**Honest scope.** This is **detection + classification using the editions and
their notes as witnesses**. The prior permanent edition IS the materialized
reversion witness; the detector does not rebuild the reverted text from a
temporary overlay's expiry. **Next step:** full temporal-replay materialization —
seed the temporary `ProvisionVersion` from the SBRA amendment ops, drive its
expiry through the core timeline at the sunset date, and materialize the reverted
permanent version, so the reversion is *produced* by the temporal layer rather
than *recognized* against the prior edition. The effective dates here are the
editions' Jan-1 anchors; day-precision commencement is part of that next step.

## Richer window (2018→2020) — the multi-law textual-amendment test

before = USC **2018** Title 11 (2018 Main Edition, current through Jan 14 2019);
after-oracle = USC **2020** Title 11 (2018 Edition and Supplement II, current
through Jan 13 2021). The 116th Congress made real substantive Title-11 textual
amendments across this window, so the SBRA/debt-limit/quoted-block changes are
in force in the 2020 edition (their 2024 sunsets are out of window). This is the
strike/insert/add lowering exercised on real ops.

**Window amending laws** (Public Laws whose source-credit first appears in the
2020 edition, via `usc_witness`): PL 116-51, 116-52, 116-54, 116-92, 116-136,
116-189, 116-260, 116-325 (8 laws). PL 116-54 (SBRA) alone newly credits 28
sections; PL 116-260 newly credits 15; PL 116-136 (CARES) 6.

**Numbers (honest, `replay_authorized=False`) — AFTER the F1/F4/F5 lowering fixes
AND the F6/F7/F8 editorial-faithfulness + sub-section-granularity levers:**
- Oracle changed-section count (a fact of the two editions): **40**.
- Sections claimed/lowered: **15** (the sub-section-scoped materialization surfaces
  §101's paragraph-redesignation op as a typed residual row instead of a blanket
  refusal).
- Section agreements: **1** (§525, PL 116-260 add-at-end materializes the oracle
  exactly once F4 preserves the block's terminal period). Witness-anchored
  coverage **1/40**; boundary `unresolved`.
- Residuals (14): **10 `lawvm_wrong`** (genuine incompleteness — multiply-amended
  sections where another window op is un-lowered, plus the F3 footnote digit) +
  **4 `oracle_suspect`** (§366 OLRC per-paragraph quote-stripping; §1329 the OLRC
  dropping the "Time period." marginal note; §330 curly-vs-straight quotes; and the
  §365 sunset is surfaced separately as a `sunset_reversion`).

**Why agreements stayed at 1/40 (honest binding-constraint finding).** The
editorial levers below correctly demote three more residuals to `oracle_suspect`
and the sub-section lever scopes the structural ops faithfully, but **no additional
section reaches a full text AGREEMENT** because the binding constraint in this
window is UPSTREAM of the dry-run: the amendatory LOWERING layer leaves 32 of
PL 116-54's (SBRA) conforming-amendment instructions un-lowered (the nested
"in section X— (A) by striking … (B) by inserting …" conforming-amendments form
and several "amend to read" sub-section redesignations). The oracle-changed
sections that are dominated by those un-lowered SBRA ops (§103, §347, §101, §364,
§1325, the §11xx subchapter-V block) cannot compose to the full oracle no matter
how the dry-run materializes the ops it DOES have — the ops do not exist yet. The
sub-section-granularity materialization is the correct architecture and is now in
place; it surfaces these as honest `subsection_target_node_not_located` /
`match_text_not_found` residuals rather than wrong materializations. The next
agreement-yielding lever is the amendatory lowering of the SBRA conforming
amendments, not the dry-run surface. An honest 1/40 with correctly-typed residuals
beats a forced number.

The single agreement is the FIRST real agreement on a substantive Title-11 textual
amendment. The remaining residuals are honest: this window's amendments are
dominated by sub-section structural redesignations (SBRA subchapter V) and
multiply-amended sections whose other window ops are not yet lowered. No agreement
was forced. What the kernel now does *correctly*:

- **Multi-op composition per section.** Title 11 §101 is amended by 5 window ops
  (PL 116-51/52/92/136). The kernel now composes a section's ops in source order
  onto its before-text and compares **once**; comparing each op independently
  against the fully-amended oracle spuriously failed every multiply-amended
  section. Fix in `dry_run.py` only (Phase-1 routing + Phase-2 composition).
- **Sub-section-granularity materialization (F8).** A REPLACE/INSERT/TEXT_REPLACE
  whose target is deeper than `section` (paragraph/clause — e.g. §101(10A)
  redesignation, §547(b) insert-after, §1325(b)(2) strike) is now materialized at
  SUB-SECTION granularity: the targeted node's before-text is located by the pinned
  USC address convention (`split_statutory_subsections`) and the edit is confined to
  that node's span inside the running section text, then recomposed. This (a) scopes
  a text patch to the right sub-section instead of string-replacing the first
  occurrence anywhere, and (b) applies an amend-to-read payload to the right node
  instead of refusing it. When the targeted node is NOT locatable in the before
  edition (the SBRA subchapter-V nodes were introduced by un-lowered sibling ops),
  the section is a typed `subsection_target_node_not_located` residual — never a
  blanket refusal, never a wrong materialization. The four prior structural refusals
  are now sub-section residuals; the structural-refusal count for this window is 0.
- **Editorial classification path (generalized F1 + F6/F7).** A residual that
  vanishes once the editorial projection is applied is typed `oracle_suspect`, never
  repaired to the oracle. The projection now folds curly AND straight quote shapes
  (F6) and the materialization prunes govinfo's marginal sidenotes and page stamps
  (F7); these demote §1329 and §330 to `oracle_suspect` on this window.

**Per-section residual decomposition (14 residuals + 1 agreement, AFTER all fixes):**
- AGREEMENT (§525): PL 116-260 add-at-end. With F4 preserving the terminal period
  inside the inserted `<quotedContent>` block, the composed section text now equals
  the 2020 oracle exactly. First substantive textual-amendment agreement.
- `oracle_suspect` (§366, §1329, §330): the composed text matches the oracle once
  the declared editorial projection is applied (F1 quote-stripping for §366; F7
  marginal-note pruning of "Time period." for §1329; F6 curly-vs-straight quote
  fold around "Chapter 7 Trustee Fund" for §330). Never repaired to the oracle.
- `subsection_target_node_not_located` (§101, §103, §1325, …): the sub-section op
  targets a node the 2018 before-edition does not expose because an un-lowered SBRA
  sibling op was to introduce/renumber it (honest upstream-lowering incompleteness).
- `match_text_not_found` (§347): PL 116-136 §347(b) strikes "1194" → "1191", but
  "1194" is only present after the un-lowered PL 116-54 SBRA §347 insert — honest
  incompleteness, never fuzzy-matched. **§547 is no longer here** — F5/F8: PL 116-54
  §3(a) is correctly read as an *insert-after* and now scoped to subsection (b).
- `materialized_text_mismatch` (§364, §501, §1328, §547): composed text disagrees
  substantively. §364 is missing "1183, 1184" from an un-lowered PL 116-54
  conforming amendment (honest incompleteness). §547 materializes the due-diligence
  clause at the right anchor but the section also acquired a `(j)` subsection from an
  un-lowered op. §501 and §1328 are blocked SOLELY by the OLRC footnote digit (F3) —
  after the F6/F7 editorial projection the only remaining divergence is the bare
  footnote `1` the oracle injects; we do NOT strip it (see F3 — an unsafe generic
  digit projection would mangle real statutory numbers, so these stay typed
  residuals rather than force agreement).
- `claimed_section_unchanged_in_oracle` (§1225, §503): an over-claim — a PL 116-260
  §320 op resolved to a Title-11 section the 2020 edition did not change.

## F3 — OLRC footnote-digit injection (§1328, §501) — INVESTIGATED, deliberately NOT forced
The 2020 consolidated §1328 and §501 each carry a bare `1`
(`… 2605(i)) 1 of the mortgage …` / `… 2605(i)) 1 with a claim …`) — an OLRC
editorial footnote-reference marker rendered as plain text in the htm. After the
F6/F7 editorial projection this bare footnote digit is the SOLE remaining
divergence for both sections. Statutory text never contains bare footnote numbers;
this is an oracle editorial insertion no amendment mandates, so the residual is
oracle-side `oracle_suspect` in spirit.

It is deliberately NOT folded into the editorial projection. A survey of the 2018
and 2020 editions shows space-flanked lone digits are pervasive in LEGITIMATE
statutory text — `1 fund`, `2 years`, `1 person`, `(I) 1 family`, `(iv) 1 radio`,
`(A) 2 years` — indistinguishable by any safe regex from the footnote markers
(`2605(i)) 1 of`, `733(g) 2 of`). A generic footnote-digit normalization would
mangle real statutory numbers and could manufacture false agreements elsewhere.
Per the Prime Directive we keep §1328/§501 as typed `lawvm_wrong` residuals
(faithful materialization; oracle carries an editorial digit) rather than force
them with an unsafe projection. This is the honest call: a self-evidencing
per-marker normalization (reading the footnote anchors from the source) is the
correct future lever, not a digit-pattern guess.

## F6 — quote-shape fold (curly vs straight) — RESOLVED (comparison-side)
The enacted USLM amendment wraps inserted matter and defined terms in CURLY quotes
(`‘CARES forbearance claim’`, `‘Chapter 7 Trustee Fund’`); the OLRC consolidated
Code re-renders them as STRAIGHT quotes (`"CARES forbearance claim"`). The editorial
projection `_norm_editorial` now folds both quote shapes (curly and straight) for
classification only. Equating quote *shape* can never manufacture agreement between
texts that differ in any non-quote character. This demotes §330 to `oracle_suspect`
(the sole divergence was the quote shape around "Chapter 7 Trustee Fund") and
removes the term-quote divergence from §501. Pinned by
`test_norm_editorial_folds_straight_and_curly_quote_shapes` (incl. the
no-false-agreement guard).

## F7 — editorial marginal sidenotes + page stamps in quoted blocks — RESOLVED (materialization-side)
govinfo PLAW USLM interleaves the legislative-counsel marginal sidenotes (topical /
effective-date markers "Time period.", "Definitions.", "Deadline.", "Effective
date.") as small-font `<p class="…fontsize8">` elements, and the Statutes-at-Large
page-break stamps ("134 STAT. 3219") as `<page>` elements, INSIDE `<quotedContent>`.
These are editorial pagination/marginalia, NOT enacted statutory text — the OLRC
consolidated USC body never renders them. The old `_quoted_content_node` flattened
them into the materialized payload (`(2) Time period.A plan …`), which the published
Code lacks. Resolution (in `amendatory.py`): `_itertext_excluding_sidenotes` prunes
the classed `fontsize8` paragraph and `<page>` subtrees everywhere, plus the
source-owned `<sidenote>` container only for the proven single-section payload
shape (terminal marker, direct under the payload `content`, no ref or tail), while
preserving their tail text and the full statutory body verbatim. PL 118-78 §2(b)(1)
is the real witness: its unclassified
`<sidenote><p>Evaluation.</p></sidenote>` used to leak `Evaluation.` into 18 U.S.C.
§1352. Other unclassified sidenotes remain source witnesses until their shape is
proven; this narrow guard avoids hiding routing/classification evidence. This is a
FAITHFULNESS fix (we were materializing sidenote text the statute does not contain),
not a comparison hack. It demotes §1329 and §1352 to `oracle_suspect` (the remaining
differences are the already-owned OLRC quote/space projection) and removes the
inline-heading divergence from §501. Pinned by
`test_add_at_end_payload_prunes_editorial_sidenotes_and_page_stamps`,
`test_add_at_end_payload_prunes_unclassified_sidenote_container`, and the
archive-backed `test_real_title18_pl118_78_sidenote_container_is_pruned_and_classified`.

## F8 — sub-section-granularity materialization — RESOLVED (dry-run-side)
A REPLACE/INSERT/TEXT_REPLACE/TEXT_REPEAL whose target is deeper than `section`
(paragraph/clause/sub-section) is now materialized at SUB-SECTION granularity. The
targeted node's before-text is located by the pinned USC address convention
(`split_statutory_subsections`, matching the op's sub-section segments) and the edit
is confined to that node's span inside the running section text, then recomposed:

- A TEXT_REPLACE on §547(b) edits only subsection (b)'s text, not the first
  occurrence of the anchor anywhere in the section.
- An amend-to-read REPLACE on a paragraph substitutes the payload for THAT node,
  not the whole section body (no fragment masquerading as the section).

When the targeted node is NOT locatable in the before edition — because an
un-lowered SBRA sibling op was to introduce or renumber it — the op is a typed
`subsection_target_node_not_located` residual (`lawvm_wrong`), never a blanket
refusal and never an unscoped whole-section string replace. The four prior
structural refusals on this window are now sub-section residuals; the
structural-refusal count is 0. Pinned by
`test_subsection_text_replace_is_scoped_to_the_target_node`,
`test_subsection_replace_op_materializes_at_the_target_node`, and
`test_subsection_op_without_locatable_node_is_typed_residual_not_wrong_materialization`.

## F4 — terminal period inside an inserted `<quotedContent>` (§366, §525, §1328) — RESOLVED
The enacted PL 116-260 inserts blocks that end `…becomes due.”` — the period is
**inside** the quoted content. The old `_quoted_content_node` did
`.strip().strip("“”\".")`, which stripped the trailing `.` along with the curly
quote, dropping the period (materialized `…becomes due` vs oracle `…becomes due.`).

Resolution (in `amendatory.py`): `_quoted_content_node` now collapses only internal
formatting whitespace, trims the block's outer serialization whitespace, and peels
**only a matched enclosing curly-quote pair** (`_peel_enclosing_quotes`). The
terminal period survives INSIDE the quote, and the leading `(d)`/`(i)` paragraph
label is kept without a leading curly quote. This is what turns §525 into the
window's first agreement. Pinned by
`test_add_at_end_payload_preserves_terminal_period_inside_quoted_block`.

## F5 — action misclassification + inverted operands (§547, PL 116-54 §3(a)) — RESOLVED
The enacted instruction is an **insert-after**: "is amended by inserting
\"<due-diligence clause>\" after \"may\"" — there is NO striking. The old lowering
mis-classified it as `strike_insert` with inverted operands (long clause as the
strike anchor, `"may"` as the replacement). Two root causes:

1. **Unit merging.** PL 116-54 SEC. 3 carries two `<subsection role="instruction">`
   units — (a) the §547(b) insert-after and (b) the §1409(b) strike-and-insert.
   `_iter_instruction_units` did not recognize `subsection` as a splittable unit, so
   it yielded the whole section as one flat instruction; (b)'s "striking" bled into
   (a)'s raw text and forced the `strike_insert` branch. Fix: `subsection` is now a
   first-class instruction-unit tag, so the two are lowered separately.
2. **Classification ordering.** `_classify_action` now tests "inserting X
   after/before Y" with NO strike verb as `insert_after` BEFORE the strike_insert
   and add_at_end branches, keyed off the actual amendingAction verbs + the
   "after"/"before" anchor prose. Genuine strike-and-insert ("striking X and
   inserting Y") still classifies as `strike_insert` with match=X (struck),
   replacement=Y (inserted) — verified against PL 116-51 §101(18).

For `insert_after` the anchor is the "after 'Y'" quotedText and the materialization
is match=`Y`, replacement=`Y`+inserted (real whitespace preserved). §547 now finds
the `"may"` anchor in the 2018 edition; it stays a residual only because the section
acquired an unrelated `(j)` subsection from another un-lowered window op — honest
incompleteness, never repaired. Pinned by `test_insert_after_classifies_and_assigns_operands_at_the_anchor`,
`test_sibling_subsections_split_so_striking_does_not_bleed_into_insert_after`, and
`test_strike_insert_operand_order_struck_matches_inserted_replaces`.

## F9 — target threading + structural lowering (coverage 23 -> 24)

The binding-constraint diagnosis in §0 was confirmed AND refined by a fresh survey:
of the ~144 `missing_source` sections, ~136 had **no lowered op targeting them at
all** — the lowering layer never produced an instruction for them. Cause: a nested
instruction leaf ("(1) in subsection (a), by inserting …" / "(B) in section
3675(b)(3), by striking …") carries no `<ref>` and no "of title N" prose, and the
old `_iter_instruction_units` only threaded the section-level ref. Three levers
landed (all in `amendatory.py` / `dry_run.py`):

- **F9a — relative-prose + nested-list target threading (THE coverage lever).**
  `_iter_instruction_units` now threads the address resolved by the nearest
  ENCLOSING instruction into each leaf (`inherited_address`).
  `parse_relative_usc_target` resolves "section X(...) of such title" /
  "in section X, by …" under the inherited title — never invents a title; a
  cross-reference "section 116 of title 18" in inserted text is NOT matched (it
  carries "of title N", handled only by the absolute parser).
  `_refine_with_leading_subunit_anchor` appends a leading "in subsection (a)"
  anchor so two sibling ops ("(1) in subsection (a), …"/"(2) in subsection (b), …")
  do not collapse onto the same section address and double-apply at the section
  surface (fixed §11:104 `1182(1),1182(1),`). This claimed §35:5 (two composed
  strike-and-inserts) into the pass's one NEW agreement (exact, hand-verified).
  `missing_source` fell 155 -> 106; `lawvm_wrong` rose 48 -> 94 because the newly-
  claimed sections are mostly multiply-amended with a still-un-lowered sibling op —
  honest typed residuals, never forced.

- **F9b — structural-op lowering + sub-section materialization.** `strike
  subsection (X)` -> sub-section REPEAL (dry-run removes the located node and
  recomposes); a FUTURE-effective strike ("Effective on the date that is N years
  after …, … striking subsection (d)") is left to the temporal layer (lowering it
  would delete an in-force node — this caused a transient §11:525 regression, fixed
  by the `_FUTURE_EFFECTIVE_RE` guard); a strike of a node absent from the before
  edition is a typed REFUSAL no-op (never an over-broad deletion that tanks the
  section's other ops — this preserved §11:1329's `oracle_suspect`). `redesignating
  paragraphs (3) through (7) as (4) through (8)` -> one RENUMBER per member
  (high-end first; relabels only each node's leading enumerator; non-numeric ranges
  stay typed findings). `inserting after paragraph (N) the following: <block>` -> an
  anchored INSERT (gated on the anchor being a SUB-SECTION so an add-at-end op,
  anchored at the whole section, still appends — fixed a §11:525 mis-route).
  On-title unlowered findings fell 96 -> 73.

- **F9c — comma-anchor editorial projection (generalized F1).** The OLRC adds a
  courtesy space after a `,` or `)` insert-after anchor the enacted quotedText does
  not carry (faithful `Tacoma,Mount Vernon,` vs published `Tacoma, Mount Vernon,`;
  verified against the source bytes). `_norm_editorial` folds that anchor-adjacent
  space symmetrically — `oracle_suspect`, never repaired, never coverage. Pinned by
  `test_norm_editorial_undoes_comma_anchor_courtesy_space` (incl. a no-false-
  agreement guard).

Net: **24/231 = 0.1039**, all 24 agreements exact materialized==oracle in the
oracle changed set. The next AGREEMENT-yielding lever is the punctuation
strike_insert form ("striking the period at the end and inserting '; and'", 16
remaining) — its strike anchor is descriptive prose, not a quotedText.

## F10 — absent source text anchor with surviving sibling composition — RESOLVED (accounting)

The section-text materializer already refuses a text patch whose exact anchor is
not present in the before/running edition.  Previously, if another operation on
the same section still landed, the final changed-oracle mismatch fell through to
the generic `lawvm_wrong` residual.  That erased the distinction between two
different witnesses:

- an anchor consumed by an earlier sibling was present in the initial before
  edition and remains a replay/order residual; and
- an anchor absent from the initial before edition is a source/lowering frontier,
  while the sibling's source-faithful composition must be retained.

The dry-run now emits
`us_dry_run_residual_text_target_node_absent_in_before_edition` for the second
shape, with `missing_source` disposition.  The original per-operation refusal
(`us_dry_run_refused_text_or_renumber_target_node_absent_in_before_edition`) and
its offending anchor remain visible; no text is repaired to the oracle and no
execution authority is granted.

The synthetic pair `test_absent_anchor_from_before_with_sibling_mismatch` /
`test_absent_anchor_on_a_later_composed_op_is_refused_not_a_section_tanking_residual`
pins both sides of the distinction.  The real witness is PL 118-31 §1411(c)(i)
on Title 50 §98h–1: its Act-relative anchor `required by section 11(a)(2) of
this Act, including a review of` is absent from the 2022 USC text, while
§1411(c)(ii) still composes.  The row is now a non-billable `missing_source`
residual with the refusal carried separately.  In the Title 50 2022→2023
manifest this reduces `lawvm_wrong` **9 → 8** and increases the accounted
`missing_source` lane **43 → 44**; the materialized text is byte-for-byte
unchanged.

## F11 — one source replacement-boundary space — RESOLVED (oracle projection)

PL 118-31 §7901(g)(5) strikes the comma-prefixed source phrase `, as a
participant` and inserts `as a participant`. Literal source composition therefore
produces `titleas`; the 2023 Code renders `title as`. The new comparison-only rule
`us_dry_run_residual_oracle_boundary_space_after_source_patch` admits this shape
only when a typed, source-backed replacement has the punctuation-plus-space match
witness and adding exactly one space at one unique candidate closes the full
materialized/oracle gap. Repeated candidates, unrelated whitespace, or any second
difference remain `lawvm_wrong`. The source-faithful materialized text is never
rewritten and the dry-run authority gate remains closed.

Pinned by `test_source_witnessed_boundary_space_cleanup_is_oracle_projection` and
the real Title 50 §3519 regression
`test_real_title50_3519_boundary_space_is_oracle_projection`.

## F12 — enacted-date phrase expansion — RESOLVED (oracle projection)

PL 118-31 §7327(d) replaces the source phrase `or more frequently as needed`
with `until the date of the enactment of the Intelligence Authorization Act for
Fiscal Year 2024`. Literal source composition preserves that enacted phrase;
the 2023 Code renders the same boundary as `until December 22, 2023`, the typed
`OperationSource.enacted` date. The new comparison-only rule
`us_dry_run_residual_oracle_enacted_date_expansion_after_source_patch` admits the
shape only when a source-backed `TEXT_PATCH` has the enacted-date phrase, the
source date formats to exactly one oracle date, and replacing exactly one
materialized occurrence closes the complete gap. Unparseable/ambiguous dates or
any second difference remain `lawvm_wrong`; the materialized source phrase is
never rewritten.

Pinned by `test_source_witnessed_enacted_date_expansion_is_oracle_projection` and
the real Title 50 §3368 regression
`test_real_title50_3368_enacted_date_is_oracle_projection`.

## F13 — section redesignation lineage annotation — RESOLVED (lowering)

PL 108-136 §1073(3) says to redesignate section 1063a, **as amended by
paragraph (2)**, as section 1064. The intervening clause is a source-lineage
annotation: it identifies the state of the old section, but it is not a second
redesignation operand. The section-renumber recognizer now strips only this
comma-bounded `as amended by …` annotation before admitting the typed
`title:10/section:1063a → title:10/section:1064` `RENUMBER` operation. The raw
instruction and `OperationSource` remain the evidence witness; an unknown
connector still emits `us_amendatory_unrecognized_redesignate_shape` rather than
being normalized by guesswork.

Pinned by the synthetic positive/negative tests and the real
`PL 108-136#instr353` regression. On the current PL 108-136 lowering, the
unrecognized-redesignation residual count falls by one while all other residuals
remain accounted for.

## F14 — qualified following-insert quoted payload — RESOLVED (lowering)

PL 108-136 §601 inserts after `purposes:` **the following new paragraph (1):**
with a typed `quotedContent` payload. The qualifier is structural evidence, not
an additional inline phrase operand: the lowerer now admits the source only when
the typed `quotedText` anchor matches the captured phrase and the payload's
leading label matches the qualified label. A mismatched label remains the named
`us_amendatory_insert_after_missing_operands` residual rather than inventing a
sibling identity. The real operation retains the existing prior-sibling target
inheritance finding and provenance, so the recovery remains visible to strict
consumers.

Pinned by the synthetic label-match/mismatch test and the real
`PL 108-136#instr565` regression. The nested payload's source quote marker is
preserved in the phrase patch; this change does not perform an editorial text
normalization.

## F15 — long terminal-punctuation quoted insert — RESOLVED (lowering)

Two real terminal-punctuation instructions were typed as
`strike_insert_end_punct` but remained in
`us_amendatory_end_punct_strike_insert_regex_miss`: PL 115-141 §203(i) (2 U.S.C.
§166(i)) carries a 356-character `the following` replacement, and PL 116-260
§3210(a)(4) (39 U.S.C. §3210(a)(4)) carries a 303-character replacement. The
surface recognizer's 300-character quoted-operand bound stopped before the
typed closing quote, so no terminal `TEXT_PATCH` could be emitted. The bound is
now a finite 1500 characters, matching the existing long insert budget; the
operation still requires the typed punctuation construction and preserves the
source payload verbatim.

Pinned by the synthetic long-operand guard and both archive-gated real
regressions. This widens coverage of an already-owned construction and does not
authorize a raw-text or whole-node replacement.

## F16 — singular redesignation operand descriptor — RESOLVED (lowering)

PL 116-260 §6063(c) redesignates subsection (m) of 42 U.S.C. §1395w–104 as
subsection (n), while identifying the source with the bounded descriptor
`(relating to program integrity transparency measures)` and an `as added by`
lineage annotation. The descriptor sanitizer already proved this family for
paired lists, but the singular destination path did not use it and emitted
`us_amendatory_unrecognized_redesignate_shape`. The lowering dispatch now tries
the same typed descriptor normalization for a single destination and tags every
resulting `RENUMBER` with `us_amend_redesignate_operand_descriptor`; unknown
parenthetical descriptors remain residual.

Pinned by the synthetic positive/negative descriptor tests and the real
`PL 116-260` regression. The source lineage remains in the instruction witness;
only the typed source label and destination authorize the migration.

## F17 — numeric-to-Roman redesignation range — RESOLVED (lowering)

PL 116-260 §9001(B) redesignates paragraphs `(1)` through `(4)` of 42 U.S.C.
§16391(c) as clauses `(i)` through `(iv)`, respectively, followed by the
formatting tail `and indenting appropriately`. The bounded Roman enumerator
already owned Roman-source ranges, but the cross-kind numeric-source path did
not admit a canonical Roman destination and emitted
`us_amendatory_unrecognized_redesignate_shape`. Lowering now proves both Roman
endpoints are canonical and bounded, checks the source/destination spans match,
and emits high-end-first typed `RENUMBER` operations tagged as a cross-kind
range. Non-canonical, mismatched, or non-clause Roman destinations remain
residuals.

Pinned by synthetic positive/negative tests and the archive-gated PL 116-260
regression. The formatting directive remains in the source witness and does
not become a legal-state operation.

## F18 — comma-separated redesignation operand lists — RESOLVED (lowering)

PL 116-260's redesignation at 20 U.S.C. §1091 lists source subsections
"(o), (p), (s), and (t), as" destination subsections "(n), (o), (q), and (r)".
The existing typed pair-list recognizer already proved the equal-length
source-order mapping, but required whitespace before "as" and therefore left
this punctuation variant as us_amendatory_unrecognized_redesignate_shape.
The recognizer now accepts the witnessed comma separator while preserving the
same typed operands and us_amend_redesignate_pairs provenance.

Pinned by the synthetic comma-before-as regression and the archive-gated
PL 116-260 witness. A nearby malformed or unequal list still fails the existing
typed cardinality checks; punctuation alone never authorizes a new target.

## F19 — insert-first sibling redesignation compound — RESOLVED (lowering)

PL 116-260 §9004 amends 42 U.S.C. §16396 by inserting subsection "(e)" after
subsection "(d)" and, in the same parenthetical chapeau, redesignating
subsections "(f)" and "(g)" as "(g)" and "(h)". The ordinary redesignation
recognizers could not see through the parenthetical after the insert anchor and
left the whole instruction as an unrecognized redesignation. A bounded
parenthetical scanner now delegates the sibling list to the existing typed
pair parser, proves the typed payload label "(e)" and anchor "(d)" share the
section target, and emits one atomic group: an anchored INSERT followed by
high-end-first RENUMBER operations. The source-shape recovery remains a
strict-rejectable finding under us_amend_insert_redesignate_compound; occupied
payload labels and mismatched parents remain residual.

Pinned by synthetic positive/negative production-path tests and the
archive-gated PL 116-260 witness.

## F20 — section-boundary structured terminal patch — RESOLVED (lowering)

PL 114-328 §812(b) / 10 U.S.C. §2330a says to strike the period at the end of
the section and insert a typed `<quotedContent>` block containing four service-
acquisition paragraphs. The existing structured terminal-punctuation parser
already proved this source shape for subsection targets, but rejected a section
target because its structural-unit set intentionally excludes the enclosing
section. That left the operation as
`us_amendatory_end_punct_strike_insert_regex_miss`, even though the source owns a
precise terminal selector and a typed payload.

The parser now admits `section` only in this terminal-punctuation path. It still
emits a `TEXT_PATCH` with a last-occurrence `"."` selector; it never promotes the
payload to a whole-section replacement. Missing or untyped quotedContent keeps
the existing typed residual. The archive witness and a synthetic section-target
case pin the accepted operation, while the existing raw-quote negative test pins
the no-authority boundary.

## F21 — titled section-anchor insert — RESOLVED (lowering)

PL 116-92 §§3012–3022 repeatedly insert a new section after a prior section
`of such title` (for example, §3012(a): “after section 2890 of such title, as
added by section 3011, the following new section”). The existing structural
anchor recognizer stopped at the numeric label, so these typed
`quotedContent` section payloads were left as
`us_amendatory_insert_after_missing_operands` residuals.

The recognizer now accepts the bounded `of such title` / `of title N` qualifier
as routing context only. The existing typed proof still requires the resolved
source container and a payload catchline before emitting an anchored `INSERT`;
the qualifier cannot supply a target or payload by itself. Synthetic positive and
missing-payload negatives, the archive-backed PL 116-92 §3012 lowerer, and the
2018→2020 Title 10 production window pin the operation and its explicit
over-materialized oracle residual (the available 2020 oracle has no §2890a row).

## F22 — explicit occurrence punctuation-word strike — RESOLVED (lowering)

PL 116-92 §7122(a)(3)(A)/(a)(4)(A) and its conforming amendments say to strike
`“or” the first place it appears` (or the last place) and insert a comma. The
existing punctuation-word family recognized only the adjacent
`“old” and inserting a comma` shape, so these typed occurrence clauses were
classified as generic `strike_insert` and retained the missing-operands finding.

The bounded surface route now admits the optional occurrence phrase, while the
existing typed occurrence parser supplies `TextSelector.occurrence` and its
`Auto`/`Last` mode. Without an occurrence phrase the historical last-occurrence
behavior is unchanged; malformed nearby wording remains the generic typed
residual. Synthetic first-occurrence replay and the archive-backed PL 116-92
first/last witnesses pin both selector modes and provenance.

## F23 — open-ended tail punctuation-word replacement — RESOLVED (lowering)

PL 116-92 §861(b)(1)(D) says to strike `“, including—” and all that follows`
in subsection (f) of 10 U.S.C. §1724 and insert `a period`. The existing
open-ended tail parser required a second quoted operand or a typed quotedContent
payload, so this source-owned punctuation replacement remained a
`us_amendatory_tail_strike_insert_missing_operands` residual.

The lowerer now admits exactly one typed quoted OLD anchor plus the bounded
punctuation-word parser, emitting a dedicated tail witness and retaining the
existing open-ended tail materializer. A punctuation-word prefix with an
additional payload/compound action, an unmapped word, or an invalid target
scope stays on the typed residual path rather than becoming a generic phrase
swap. Synthetic replay, malformed/compound negatives, and the archive-backed
PL 116-92 §861 witness pin the boundary.

## F24 — unquoted lexical-anchor insert-after — RESOLVED (lowering)

PL 116-92 §1740(b)(2) / 6 U.S.C. §347(c)(2)(B) says to insert after the
unquoted lexical anchor `review` the following quoted phrase. The generic
insert-after parser required two quoted operands, so this source-owned phrase
was previously retained as `us_amendatory_insert_after_missing_operands`.

The lowerer now routes only the bounded `inserting after <single word> the
following “…”` surface shape into a typed parser. Admission requires one
resolved USC section/subunit target, exactly one extracted `quotedText` operand,
exact capture/operand equality, no structural payload, and no compound suffix;
the emitted `TEXT_PATCH` carries the lexical anchor as its selector and joins
the replacement through the existing typed insert-after helper. Reserved
structural words, malformed quotes, and compound tails remain strict-rejectable
residuals. Synthetic positive/negative replay tests and the archive-backed
§1740 witness pin the family.

## F25 — partial structural-list replacement with explicit repeals — RESOLVED (lowering)

PL 116-92 §581(a)(3)(A) / 10 U.S.C. §1126(d) strikes paragraphs (1) through
(4) but supplies a typed replacement payload only for new paragraph (1). The
remaining struck paragraphs are intentionally removed; requiring one payload
member per struck label left the instruction as
`us_amendatory_strike_insert_structural_unit_list_payload_unresolved`.

The lowerer now admits this narrower source shape only when the typed
`quotedContent` labels are a source-ordered, non-empty subset of the struck
labels and contain no new sibling. Each payload-labelled member becomes a
`REPLACE`; each other explicitly struck member becomes a `REPEAL`. The members
share the existing atomic compound group, so replay cannot retain a struck
sibling or apply only part of the compound. Extra/out-of-order labels and
flattened payloads remain the existing strict-rejectable residual. Synthetic
positive/negative tests and the archive-backed §581 witness pin the boundary.

## F26 — subsection-bounded tail payload — RESOLVED (lowering)

PL 116-283 §2801(d)(1) / 10 U.S.C. §2808(e) strikes `“of the decision”` and
everything that follows **through the end of the subsection**, then inserts one
typed `quotedContent` replacement. The generic tail family previously could not
prove that this endpoint belonged to the exact resolved subsection, so the
instruction remained `us_amendatory_tail_strike_insert_missing_operands`.

The lowerer now admits this spelling only for an exact subsection target, one
quoted OLD anchor, one non-empty typed replacement block, and one strike/insert
action pair. It carries the ordinary tail provenance for the existing
subtree-bounded materializer and emits
`us_amend_strike_insert_tail_subsection_end_payload` as the source witness.
Child targets (such as §3503(C)), missing payloads, and compound tails are
blocked before generic through-tail branches and remain strict-rejectable typed
residuals. Synthetic replay, child/compound negatives, and the archive-backed
§2801 witness pin the boundary; sibling subsection text is preserved in replay.

## F27 — subsection-bounded quoted replacement — RESOLVED (lowering)

PL 116-92 §3506(d)(1)(B) / 46 U.S.C. §53704(a) uses the same source-bounded
endpoint but carries the NEW text as a second `quotedText` operand (`“facilities”`
→ `“facilities.”`) rather than a `quotedContent` block. The generic through-tail
parser could not distinguish that second quote from a right-bound endpoint, so
the instruction remained `us_amendatory_tail_strike_insert_missing_operands`.

The lowerer now admits this separate channel only for an exact subsection target,
one non-empty OLD quote, one non-empty NEW quote, no structural payload, and one
strike/insert action pair. It emits
`us_amend_strike_insert_tail_subsection_end_quoted` while retaining the ordinary
tail provenance/materializer. Payload-channel mixing, child targets (including
§3503(C)), and compound tails remain the existing strict-rejectable residual.
Synthetic replay and the archive-backed §3506 witness pin the boundary.

## F28 — partial structural-range replacement with explicit repeals — RESOLVED (lowering)

PL 116-260 §1011(a) / 42 U.S.C. §6872 strikes paragraphs (1) through (5) but
supplies typed replacement payloads only for paragraphs (1) and (2). The full
range proof required one payload member per struck label, leaving the whole
instruction as `us_amendatory_strike_insert_structural_unit_range_payload_unresolved`.

The lowerer now admits a strict source-ordered typed subset for an enumerable
range. Payload-labelled members become `REPLACE`s and the remaining explicitly
struck range members become `REPEAL`s in one atomic group, preserving the
mutation boundary and replay conservation. Extra or out-of-order payload labels,
cross-kind blocks, and non-enumerable ranges remain the existing residual. The
synthetic replacement/repeal witness, out-of-order negative, and archive-backed
§1011 case pin the boundary.

## F29 — unquoted terminal punctuation append — RESOLVED (lowering)

PL 116-92 §1731(a)(34) / 10 U.S.C. §2273(b)(1) says to insert a semicolon at
the end of the target section without a quoted payload. The existing terminal
punctuation parser recognized the equivalent ``adding a semicolon at the end``
wording but left the typed ``inserting`` form as
`us_amendatory_add_at_end_missing_payload`.

The source-family recognizer now admits either typed verb only for a known
punctuation word and an explicit `TEXT_END` append, refining a source-named
subsection/paragraph endpoint when present. A compound tail remains a typed
missing-payload residual, so accepting the punctuation prefix cannot drop the
rest of the instruction. Synthetic positive/compound witnesses and the
archive-backed §1731 and §2811 instructions pin the boundary.

## F30 — unquoted statutory-list insert-before — RESOLVED (lowering)

PL 116-92 §902(93)(A) / 5 U.S.C. §5314 says to insert a new item before the
unquoted list description “the Under Secretary of Defense for Acquisition and
Sustainment”. The generic insert family required two quoted operands and left
the instruction as `us_amendatory_insert_after_missing_operands`.

The lowerer now admits this one bounded list-item grammar through a typed parser:
the captured description, one extracted `quotedText` replacement, a resolved
USC section/subunit target, and a terminal-only suffix must all agree. The
operation is a phrase patch using the existing typed before-join helper; payload
channels, malformed anchors, and compound tails remain residuals. Synthetic
replay/negative witnesses and the archive-backed §902 instruction pin the rule.

## F31 — payload direction words preserve the unanchored-range residual — RESOLVED (accounting)

PL 116-283 §1055(b)(1)(B) inserts new subsections (a) through (e) into 10 U.S.C.
§8932, but the child range has no positional anchor and therefore remains the
existing `us_amendatory_subsection_range_insert_not_section_representable`
frontier. The full quoted payload includes ordinary enacted wording such as
“the day before”; the action classifier previously scanned that payload and
misrouted the instruction to the generic
`us_amendatory_insert_after_missing_operands` bucket. The classifier now limits
plain `after`/`before` prefiltering to the unquoted chapeau while retaining the
typed quoted-operand recognizer for genuine phrase anchors. Synthetic payload
direction and canonical archive witnesses pin the action-family and residual
conservation boundary; no host-section append is authorized.

## F32 — terminal punctuation inserts with a leading “following” connector — RESOLVED (lowering)

PL 116-94 §104(f)(2)(A)(ii) uses the source order
`inserting the following before the period at the end: “…”`. The typed terminal
punctuation parser already owned the same `TEXT_REPLACE` operation when the
quoted operand preceded the connector, but this colon-delimited order fell into
`us_amendatory_insert_after_missing_operands`. The recognizer now accepts the
bounded leading `the following` and colon separator, while still requiring one
quoted operand, a known terminal punctuation word, and a terminal-only suffix.
The emitted replacement preserves the enacted operand (including its source
period, yielding the witnessed `Board..` surface); synthetic and archive-backed
witnesses pin the operation and target accounting.

## F33 — leading-following sentence anchors stay typed residuals — RESOLVED (accounting)

PL 116-94 §104(f)(2)(B) says `inserting the following after the first sentence`.
The inserted text is fully quoted, but the placement subject is a rendered
sentence ordinal; the section-text waist cannot locate that boundary without an
editorial guess. The sentence-anchor recognizer now accepts this connector order
and emits the existing `us_amendatory_sentence_anchor_insert_not_section_representable`
finding instead of the generic `us_amendatory_insert_after_missing_operands`
bucket. Payload words such as “before the expiration” remain witness text only.
Synthetic and canonical archive tests pin the held-out, no-operation boundary.

## F34 — compact “after the enumerator” anchors stay typed residuals — RESOLVED (accounting)

PL 116-94 §501(d)(1)(A) inserts a catchline “after the enumerator.” The
enumerator is the structural label outside the running statutory body, so a
section-text phrase selector would either miss the subject or mutate the wrong
occurrence. The existing designation-anchor recognizer now accepts this compact
source synonym and emits `us_amendatory_designation_anchor_insert_not_section_representable`
instead of the generic missing-operands finding. Synthetic and canonical archive
witnesses pin the no-operation, strict-rejectable boundary.

## F35 — heading capitalization stays a typed residual — RESOLVED (accounting)

PL 116-92 §1114(b)(2) capitalizes selected words in the headings of §§8749 and
8749a. A heading is outside the running section body, so a word-level text patch
would have no reliable granularity and could mutate a body occurrence instead.
The source shape now emits
`us_amendatory_heading_capitalization_not_section_representable` rather than the
generic unrecognized-form finding; no operation is authorized. Synthetic and
canonical archive witnesses pin the strict-rejectable boundary and a nearby
body-level negative.

## F36 — conforming-margin redesignation tails lower through the existing parser — RESOLVED (coverage)

PL 116-92 §§861(b)(2)(A)(iii) and 870(b)(1) append the presentation-only phrase
“and conforming the margins accordingly” to otherwise explicit redesignation
pairs (including the parenthesized form in §870). The redesignation normalizer now
strips that terminal formatting synonym under an exact end boundary, so the typed
RENUMBER parser owns the labels while a later semantic connector remains
untouched. Synthetic, negative, and canonical archive witnesses pin the
four-member lowering and the no-swallow boundary.

## F37 — bare subchapter redesignations lower at chapter scope — RESOLVED (coverage)

PL 116-283 §8215(c)(1) says “by redesignating subchapter II as subchapter III”
under Chapter 25 of title 14. The lowering path now recognizes this bare-label
family and emits a typed chapter-scoped `RENUMBER` from
`title:14/chapter:25/subchapter:II` to `.../subchapter:III`. A section- or
title-scoped target does not supply the required parent proof and remains the
strict-rejectable unrecognized-redesignation residual. Synthetic positive and
negative witnesses plus the canonical archive witness pin the boundary.

## F38 — comma-separated contiguous redesignation ranges lower — RESOLVED (coverage)

PL 116-92 §3506(d)(2)(B) writes “redesignating subparagraphs (B) through (K),
as subparagraphs (A) through (J), respectively.” The existing contiguous-range
parser now admits the bounded comma before `as`; the typed range proof and
high-end-first replay order are unchanged. A non-title target remains subject
to the normal proof-title scope finding. Synthetic and canonical archive
witnesses pin the ten source/destination pairs.

## F39 — bare-colon terminal punctuation inserts lower — RESOLVED (coverage)

PL 116-94 §406(1) says “by striking the period and inserting: ‘, and shall
deny …’” in subsection (f) of 12 U.S.C. §635. The terminal-punctuation parser
now admits a bounded colon connector immediately after `inserting`; the typed
last-period selector and quoted replacement remain unchanged. Synthetic and
canonical archive witnesses pin the operation, while unrelated semantic tails
remain outside this punctuation family.

## F40 — mixed range/list redesignations lower by explicit cardinality — RESOLVED (coverage)

PL 116-94 §§302(a)(3) and 1102(a)(1)(C) pair a source list that mixes
contiguous ranges with individually named paragraphs to a destination list using
`respectively`. The typed redesignation parser now expands only bounded numeric
or single-letter ranges, requires unique labels and equal expanded cardinality,
and emits one `RENUMBER` per source-order pair under
`us_amend_redesignate_mixed_list`. Malformed counts, non-enumerable ranges, and
duplicate labels remain the strict-rejectable
`us_amendatory_unrecognized_redesignate_shape` residual.

Synthetic positive/negative witnesses and the archive-backed PL 116-94 clauses
pin the operation boundary and both target scopes.

## F41 — mixed range/list structural strikes lower as explicit REPEALs — RESOLVED (coverage)

PL 116-92 §361(b)(4) says `by striking subsections (d) through (h) and
subsection (j);`. The typed strike parser now expands the bounded range and
the repeated singular noun only when it agrees with the source head kind,
emitting one `REPEAL` per subsection under
`us_amend_strike_structural_unit_mixed_range_list`. A different repeated kind,
future-effective language, or malformed terminal remains the strict-rejectable
`us_amendatory_strike_no_quoted_anchor` residual; headings, tables, and flush
matter stay on their existing typed holdout lanes.

Synthetic positive/negative witnesses and the archive-backed PL 116-92 clause
pin the six explicit child targets.

## F42 — singular explicit-parent structural strikes lower at the named child — RESOLVED (coverage)

PL 116-94 §212(a)(3)(I)(i) says `by striking paragraph (4) of subsection (a);`.
The existing explicit-parent structural-strike parser now admits the singular
child form only when the child noun/cardinality agrees, refines the inherited
section target with the source-owned subsection parent, and emits a typed
`REPEAL` at `title:2/section:288/subsection:a/paragraph:4`. Plural parents,
singular/plural mismatches, conflicting same-level target scope, and descriptive
tails remain the strict-rejectable `us_amendatory_strike_no_quoted_anchor`
residual rather than widening to a guessed sibling.

Synthetic positive/negative witnesses and the canonical PL 116-94 archive
witness pin the child path and the mutation boundary.

## F43 — mixed nested structural strike lists lower as typed child REPEALs — RESOLVED (coverage)

PL 116-94 §1102(a)(1)(B) says `by striking paragraphs (3), (6)(E), (9),
(10), and (13); and` in 17 U.S.C. §119(a). The existing structural-list parser
now owns contiguous nested labels: the four paragraph operands remain paragraph
siblings, while `(6)(E)` is typed as subparagraph `E` under paragraph `6`.
Malformed separators, future-effective language, and non-descending label chains
remain the strict-rejectable `us_amendatory_strike_no_quoted_anchor` residual;
the operation family and `us_amend_strike_structural_unit_list` witness remain
unchanged.

Synthetic positive/negative witnesses and the canonical PL 116-94 archive
witness pin all five child paths.

## F44 — reject unscoped `such` redesignations — RESOLVED (invariant)

PL 116-283 §1846(e)(1)(A) says `Subsection (c) of section 2302d of title 10
is transferred ... and amended—(A) by redesignating such subsection as
subsection (b); and`. The sibling's inherited target resolves only to
`title:10/section:2302d`; it does not prove that the source leaf is a
subsection. The `such <kind>` lowerer now requires an exact source-leaf kind
match before constructing the destination. A parent-only mismatch therefore
stays the typed `us_amendatory_unrecognized_redesignate_shape` residual instead
of emitting the invalid sectionless `title:10/subsection:b` address. Exact
source-leaf forms such as PL 110-289 §1651 `(E) by redesignating such
subsection as subsection (b)` remain lowerable. Synthetic and archive-backed
negative witnesses pin both the residual and the absence of a destination.

## F45 — repeated same-kind redesignation ranges lower as one typed group — RESOLVED (coverage)

PL 116-261 §3(b)(1) says `redesignating paragraphs (1) through (6) and
paragraphs (7) through (9), as paragraphs (2) through (7) and paragraphs (9)
through (11), respectively`. The existing mixed-list scanner now accepts
repeated same-kind markers on both sides, strips only the bounded comma before
`as`, expands each numeric range, checks unique/equal cardinality, and emits
nine source-order `RENUMBER` operations under
`us_amend_redesignate_mixed_list`. A repeated-kind mismatch, malformed range,
or cardinality mismatch remains the strict-rejectable
`us_amendatory_unrecognized_redesignate_shape` residual. Synthetic positive and
negative witnesses plus the canonical PL 116-261 clause pin the nine target and
destination paths.

## F46 — redesignation ranges preserve the published `though` typo — RESOLVED (historical tolerance)

PL 114-94 §24332(3) / 49 U.S.C. §32304A publishes `subsections (b) through (e)
as subsections (e) though (h), respectively`. The canonical redesignation range
parser now admits this exact bounded connector typo through
`us_amend_redesignate_range_through_typo`, emits one bounded `RENUMBER` per
source member in collision-safe replay order, and carries a finding with the
original raw witness so strict
consumers can reject the historical normalization. Ordinary `through` ranges
keep `us_amend_redesignate_range`; malformed or non-enumerable ranges remain
unlowered. Synthetic positive/negative and archive-backed witnesses pin the
four target/destination pairs.

## F47 — parenthesized `by moving the subclauses` tails stay presentation-only — RESOLVED

PL 114-94 §1120(a)(1)(A) appends `(and by moving the subclauses 2 ems to the
right)` to a clause-to-subclause redesignation. The existing presentation-only
layout normalizer now recognizes this parenthesized `by` transport variant,
strips only that terminal margin directive, and lets the canonical paired
redesignation parser emit the two typed `RENUMBER` operations. The matcher stays
restricted to generic plural unit nouns and a terminal em-count, so a named
semantic move remains untouched. Synthetic layout-tail variants, the existing
semantic-move negative, and the archive-backed PL 114-94 witness pin the seam.

## F48 — quoted-old / bare-section-reference replacements stay typed — RESOLVED

PL 114-94 §3012(a)(2)(A)(i) says to strike `section 5338(i)` in quotes and insert
`section 5338(f)` without quotes. The lowerer now admits this narrow one-quoted-OLD
form only when the extracted quote, bounded section-reference grammar, and resolved
text target agree; it emits the existing `TEXT_PATCH` shape under
`us_amend_strike_insert_unquoted_reference`. Mismatched extracted quotes and
ordinary two-quoted replacements remain on their existing typed lanes. Synthetic
positive/negative witnesses and the archive-backed PL 114-94 instruction pin the
selector, replacement, and target address.

## F49 — terminal duplicate-period strikes stay node-scoped — RESOLVED

PL 114-94 §4005(c)(3)(B) says `in subparagraph (D) by striking the second period
at the end` in 23 U.S.C. §405(d)(7)(D). The lowerer now admits this exact
source-language family through the typed `us_amend_strike_second_period_at_end`
rule and emits a terminal `TEXT_PATCH` whose selector is the rightmost `..` pair
and whose replacement is one period. The operation remains scoped to the
resolved subparagraph; it does not delete every period in the surrounding
section. A compound tail or incomplete suffix stays the distinct,
strict-rejectable `us_amendatory_strike_second_period_at_end_unrecognized`
residual, and nearby first-period prose does not enter the family. Synthetic
materialization, negative/strict, and archive-backed PL 114-94 witnesses pin the
target, selector, and mutation boundary.

## F50 — title-scoped section insertion and payload action ownership — RESOLVED

PL 114-94 §1105(a) creates 23 U.S.C. §117 with the whole-title chapeau
`Title 23, United States Code ... inserting after section 116 the following`.
The target resolver now carries that title-only scope only into the typed node
anchor parser; the predecessor section and the payload's `§117` catchline must
still prove the concrete `INSERT`.  The new
`us_amend_target_title_scope_insert_node_after` provenance witness keeps this
recovery strict-rejectable and prevents a title-root mutation.

PL 114-94 §1116(a) replaces §167 with a payload that says the Administrator may
`redesignate` the freight system.  Action classification now fences
`to read as follows` to the unquoted amendatory prefix, so payload vocabulary
cannot hijack the typed `amend` family into a redesignation.  Synthetic
positive/negative tests, archive-backed lowering, and the 2014→2016 Title-23
dry-run boundary pin both sections: they are claimed (no `missing_source` rows),
while any remaining text differences stay on the existing oracle-projection
ledger.

## F51 — alphabetical sibling-order tails keep label migrations typed — RESOLVED

PL 114-95 §1009(2) redesignates subsections `(b)` and `(c)` of 20 U.S.C. §6315
as `(c)` and `(b)`, respectively, then says to move those redesignated
subsections so they appear in alphabetical order. The canonical paired-list
parser now strips only this exact, bounded ordering tail while it lowers the
two source-owned `RENUMBER` operations. Because the current
`LegalOperation` waist has no sibling-slot/order carrier, the ordering request
is preserved as the strict-rejectable
`us_amend_redesignate_ordering_held_out` finding and provenance tag; it is not
silently treated as a completed move. A nearby semantic `moving subsection (b)`
shape remains the existing unrecognized redesignation residual. Synthetic
positive/negative and archive-backed PL 114-95 tests pin the target and
destination pairs and the residual accounting.

## F52 — table-of-sections row redesignations stay editorial residuals — RESOLVED

PL 114-94 §11306(b)(2)(A) redesignates the table-of-sections item relating to
49 U.S.C. §24904 as the item relating to §24903. This names an editorial
contents row, not a statutory section or subunit; the current legal-state waist
has no chapter-analysis node on which to authorize a `RENUMBER`.

The action classifier now recognizes this bounded `redesignating the item
relating to section N as relating to section M` family and lowers it to the
typed `us_amendatory_chapter_analysis_redesignate` finding with no operation.
The classifier is fenced from ordinary statutory redesignations, and the
synthetic positive/negative plus archive-backed PL 114-94 witness pin the
residual accounting and strict-mode boundary.

## F53 — `and by moving ... as so redesignated` tails stay presentation-only — RESOLVED

PL 114-27 §§502(1)(A), 506(1), and 506(2) append the non-parenthesized
`and by moving such ... , as so redesignated, 2 ems ...` directive to explicit
cross-kind redesignation ranges. The `by` transport word is an OLRC layout
instruction, not a second semantic move; the existing typed range parser already
proves the source/destination labels.

The bounded layout recognizer now accepts the optional `by` only with a terminal
pronoun-led unit group and the explicit em/margin endpoint, while a specifically
named semantic move remains untouched. Synthetic positive/negative tests and the
archive-backed PL 114-27 witness pin the three lowered ranges and their typed
`RENUMBER` operations.

## F54 — sentence-to-subparagraph redesignations stay typed residuals — RESOLVED

PL 114-113 §527(1) says to redesignate “the three sentences” as subparagraphs
(A), (B), and (C), respectively. The source identifies the subjects only by
ordinal sentence position; it does not supply stable sentence labels or spans
that the current `LegalAddress`/operation waist can use as identity-bearing
RENUMBER targets.

The action classifier now routes this bounded sentence-to-subparagraph family to
`us_amendatory_sentence_redesignate_not_section_representable`, with no
operation. An explicitly labelled paragraph range remains on the canonical
cross-kind parser. Synthetic positive/negative tests, the archive-backed
PL 114-113 witness, and the title-19 evidence pack pin the residual accounting.

## F55 — alpha-to-Roman redesignation ranges lower typed migrations — RESOLVED

PL 114-74 §824(c)(2)(A)(ii) says to redesignate subparagraphs `(A)` through
`(C)` as clauses `(i)` through `(iii)`, respectively. The source-owned equal
span makes the mapping deterministic: `A→i`, `B→ii`, and `C→iii`. The bounded
range parser now admits this cross-kind alpha-to-canonical-Roman family only for
clause/subclause destinations, emits one collision-safe high-end-first
`RENUMBER` per member under `us_amend_redesignate_range_cross_kind`, and keeps
non-equal spans as the existing typed redesignation residual. Synthetic
positive/mismatch tests and the archive-backed PL 114-74 instruction pin the
operation, witness rule, and strict boundary.

## F56 — realigning-margin tails stay presentation-only — RESOLVED

Four instructions expose the same already-understood range family with an
OLRC layout suffix: PL 114-255 §8001(b)(1) and (b)(2) end `and realigning the
margins accordingly`; PL 114-328 §952(c)(4)(B)(ii) says `and realigning the left margin
of such paragraphs, as so redesignated, two ems to the left`; and §1246(d)(1)(B)(i)
says `and realigning the margin of each such subparagraph two ems to the left`.
Neither clause
changes a label or authorizes a move; the named range parser owns only the
explicit redesignations. The bounded layout normalizer now strips these exact
terminal presentation forms (with a strict semantic-unit boundary), allowing
the typed cross-kind `RENUMBER`s to lower while leaving a specifically named
semantic `realigning paragraph (2)` tail untouched. Synthetic positive/negative
and archive-backed PL 114-255/PL 114-328 witnesses pin all three surface
variants across four instructions.

## F57 — destination-connector commas stay typed punctuation residuals — RESOLVED

PL 114-328 §922(c)(2)(A) publishes `subsections (f) through (k) as
subsections (g), through (l), respectively`. The comma between the first
destination label and `through` is a source punctuation pathology, not a new
range endpoint. The canonical range parser now admits this exact bounded comma,
emits the six high-end-first `RENUMBER`s, and attaches
`us_amend_redesignate_range_comma_connector` as both operation witness and
strict-rejectable finding. Ordinary connector punctuation remains on the
unmodified range lane. Synthetic and archive-backed witnesses pin the mapping
and residual accounting.

## F58 — bare Public-Law lineage annotations stay typed — RESOLVED

PL 114-10 §101(b)(2)(B)(ii)(I) says `redesignating paragraph (7) added by
section 10327(a) of Public Law 111–148 as paragraph (8)`. Unlike the ordinary
`as added by` parenthetical, this source form omits the comma before the lineage
annotation. A bounded Public-Law citation recognizer now normalizes only that
exact shape to the canonical `from as to` form, emits the typed `RENUMBER`, and
records `us_amend_redesignate_bare_added_by_lineage` on the operation and
strict-rejectable finding. An unrecognized citation remains the existing
redesignation residual. Synthetic positive/negative and archive-backed PL
114-10 witnesses pin the target and provenance.

## F59 — repeated singular clause pairs stay source-ordered — RESOLVED

PL 114-10 §501(a)(2) repeats the singular noun on the source side: `clause
(x), as added by section 2(a)(1) of the Social Security Number Protection Act of
2010, and clause (xi) as clauses (xi) and (xii), respectively`. The ordinary
paired-list grammar expects one shared plural noun and therefore left this
source-owned two-member mapping residual.

The redesignation pair parser now admits only this exact repeated-`clause`
shape after the bounded lineage annotation is normalized. It validates the
typed four-label core and the structural punctuation/`respectively` tail
separately, then emits the existing source-order `RENUMBER` pair (`x→xi`,
`xi→xii`). A mixed-kind second operand or compound tail remains the existing
strict-rejectable redesignation residual. Synthetic positive/negative and the
archive-backed PL 114-10 witness pin the mapping and mutation boundary.

## F60 — nested parenthetical section lineage stays outside the operand list — RESOLVED

PL 114-22 §105(c)(1)(A) / 31 U.S.C. §9703 publishes `redesignating section
9703 (as added by section 638(b)(1) of the Treasury, Postal Service, and
General Government Appropriations Act, 1993 (Public Law 102–393; 106 Stat.
1779)) as section 9705`. The lineage note contains nested parentheses and is
between the bare source and destination section labels, so the existing
comma-bounded modifier pass could not expose the typed section pair.

The redesignation normalizer now balances only a parenthetical whose contents
start with the bounded `as added/amended/redesignated by` lineage family and
whose close is followed by the explicit `as` destination connector. Nested
citations are removed as provenance, while unrelated parentheticals remain
residual. The existing section-level `RENUMBER` waist then emits
`title:31/section:9703 → title:31/section:9705`. Synthetic positive/negative
and archive-backed PL 114-22 witnesses pin the scope and mutation boundary.

## F61 — shared U.S.C. citations stay outside section operands — RESOLVED

PL 114-201 §401(a)(1) says `redesignating sections 432 and 433 (42 U.S.C.
11387, 11388) as sections 433 and 434, respectively`. The existing section
renumber parser handled one citation per source label, but not one bounded
comma-separated U.S.C. citation shared by the source list.

The citation grammar now admits a complete, bounded comma-separated number list
after the final source section label and removes it as provenance before the
typed bare-label parser zips the source and destination lists. A dangling comma
or arbitrary parenthetical remains residual. Synthetic positive/malformed and
archive-backed PL 114-201 witnesses pin the two source-order `RENUMBER`s and
their title-42 scope.

## F62 — chapter redesignation lists stay bounded and source-ordered — RESOLVED

PL 114-328 §1241(a)(1) says `redesignating chapters 13, 15, 17, and 18 as
chapters 12, 13, 14, and 15, respectively`. The chapter parser previously
handled only one bare chapter label, leaving this explicit non-contiguous list
as a generic redesignation residual.

The chapter lane now admits a bounded list only when the source and destination
cardinalities match, every label is unique, and `respectively` supplies the
pairing proof. It emits four title-scoped `RENUMBER`s in source order and does
not infer a range across the gaps. A mismatched list remains residual.
Synthetic positive/mismatch and archive-backed PL 114-328 witnesses pin the
title-10 scope and migration mapping.

## F63 — relative placement descriptors stay provenance, not new targets — RESOLVED

PL 114-255 §2038(f)(1) says `redesignating subsection (h), relating to
interagency coordination, that follows subsection (j) as subsection (k)`. The
relative clause disambiguates the source in the publication, while the typed
target resolver has already proved `title:42/section:285t/subsection:h`.

The existing operand-descriptor seam now recognizes this exact bounded,
unparenthesized `relating to …, that follows <kind> (label)` form, strips only
the descriptive text, and carries `us_amend_redesignate_operand_descriptor` on
the resulting `RENUMBER` (`h→k`). A nearby `that is before` clause remains the
unrecognized redesignation residual. Synthetic positive/negative and
archive-backed PL 114-255 witnesses pin the address and provenance.

## F64 — large shared-lineage section lists stay bounded — RESOLVED

PL 114-328 §1241(a)(2) says `redesignating sections 261, 311, ...,
and 384 (as added by section 1011 of this Act) as sections 241, ...,
and 284, respectively`. The existing section-list parser capped the
operand list at nine labels, leaving this explicit 23-member mapping residual.

The section lane now accepts at most 32 bounded bare labels, with equal
source/destination cardinality and the existing `respectively` proof. The
balanced lineage normalizer removes only the source's `(as added by …)`
parenthetical; it is not an operand. The canonical witness emits 23
title-10 `RENUMBER`s in source order. Mismatched or unrecognized lineage
remains residual. Synthetic positive/negative and archive-backed PL
114-328 witnesses pin the scope and mapping.

## F65 — ordinal child scope refines `such` redesignation — RESOLVED

PL 114-42 §2(3)(A) says `in the second subparagraph (W)—by redesignating
such subparagraph as subparagraph (X)`. The inherited target previously stopped
at `title:42/section:1395cc/subsection:a/paragraph:1`, so the exact `such
subparagraph` source kind could not be proven and the operation stayed a generic
redesignation residual.

The typed sub-unit anchor grammar now accepts the bounded source ordinal
(`first`–`tenth`) before a labeled child. It refines the target to
`…/subparagraph:W` and lowers the `W→X` `RENUMBER`; because the duplicate-label
position is not representable in this address waist, the existing
`us_amend_redesignate_ordinal_dropped` finding and provenance tag remain on the
candidate. A sentence-ordinal near miss stays residual. Synthetic positive/
negative and archive-backed PL 114-42 witnesses pin the target and uncertainty.

## F66 — typed `amended as follows` subsection replacements stay bounded — RESOLVED

PL 114-329 §315(a) says `Section 7033(a) ... is amended as follows` and carries
one typed `quotedContent` subsection `(a)`. The action classifier previously
recognized only `to read as follows`, so this source remained a generic
`us_amendatory_unrecognized_form` residual even though both the cited target and
the replacement node were explicit.

The lowering seam now admits this distinct source family only when the unit has
the sole typed `amend` action, the unquoted chapeau contains `amended as follows`,
and `quotedContent` exposes exactly one structural child whose kind and label
match the resolved target leaf. It reuses the typed whole-node `REPLACE` path
under the witness `us_amend_as_follows`; a missing, multi-child, or mismatched
payload remains residual rather than widening the target. Synthetic positive /
mismatch-negative and archive-backed PL 114-329 witnesses pin the mutation
boundary and preserve strict rejection for unproved shapes.

## F67 — direct-quote structural inserts retain the sibling label — RESOLVED

PL 114-94 §1411(a)(4) says `inserting after paragraph (8) (as so
redesignated)—“(9) Equal access ...”`; this USLM lane omits the usual `the
following` connector even though the payload is a typed quotedContent paragraph.
The node-insert recognizer therefore missed the anchor and the instruction
fell into `us_amendatory_insert_after_missing_operands`.

The structural anchor grammar now admits the bounded direct-quote spelling. The
node-insert branch still requires the payload's typed leading label for
child-level anchors, then emits an anchored `INSERT` with paragraph (8) as the
predecessor and paragraph (9) as the created target. A direct quote without a
leading structural label remains a typed missing-operands residual; section
catchline inserts retain their existing catchline proof. Synthetic
positive/negative and archive-backed PL 114-94 witnesses pin the placement and
mutation boundary.

## F68 — host-only append payloads retain the new sub-unit owner — RESOLVED

PL 114-10 §516(a) says `inserting at the end the following new subparagraph`;
unlike the explicit-child append family, the chapeau names only the host
paragraph. Its `quotedContent` carries one typed subparagraph `(E)`, which is the
source-owned identity witness for the new child.

The lowerer now recognizes this exact host-only spelling while preserving the
typed `INSERT` action. It admits the operation only when `quotedContent` has
exactly one labelled child whose kind matches the chapeau noun and whose parent
level matches the resolved target; the operation keeps the host as both anchor
and mutation boundary so replay appends beneath that host. A mismatched,
multi-child, or absent payload remains the existing
`us_amendatory_insert_after_missing_operands` residual. Synthetic positive /
negative, materialization, and archive-backed PL 114-10 witnesses pin the child
identity and boundary.

## F69 — source-order before-inserts retain the sibling anchor — RESOLVED

PL 114-255 §6004(c)(3) says `before subsection (b), as redesignated by
paragraph (2), by inserting the following`; the source places the `before`
anchor ahead of the operative `inserting` verb. The ordinary node-insert
recognizer therefore did not see a complete `inserting before ... the following`
shape, leaving the typed subsection payload as a missing-operands residual.

The lowering seam now recognizes only this bounded source-order prefix and then
requires one typed `quotedContent` child whose kind matches the named anchor,
whose parent is the resolved host, and whose leading label is a distinct new
sibling. It emits an `INSERT` with the exact predecessor anchor and payload-owned
target under `us_amend_insert_node_before_prefix`; the dry-run materializer
honors the same BEFORE direction. A missing, mismatched, duplicate, or
wrong-host payload remains the existing typed residual. Synthetic positive /
negative, materialization, and archive-backed PL 114-255 witnesses pin the
source-order normalization and mutation boundary.

## F70 — source-order terminal inserts retain the punctuation boundary — RESOLVED

PL 114-92 §1105(c)(1) says `inserting at the end before the period the
following: “, or any individual covered by section 1599e of title 10”`. The
existing terminal-punctuation family recognizes `inserting before the period …`
but not this source-order inversion, so the typed quoted phrase was left in the
generic insert residual.

The classifier now routes only the bounded unquoted prefix to
`us_amend_insert_end_punctuation_prefix`. Lowering requires exactly one typed
`quotedText` operand and emits a last-occurrence terminal `TEXT_REPLACE` whose
replacement is the phrase followed by the named punctuation. Structural,
multi-quote, or missing operands remain the existing typed terminal residual;
the ordinary terminal family is unchanged. Synthetic positive/negative and the
archive-backed PL 114-92 witness pin the punctuation boundary and source-order
normalization.

## F71 — inherited `such` anchors retain the sibling boundary — RESOLVED

PL 114-42 §2(4) says `inserting after such subparagraph (X) the following new
subparagraph (Y)`. The ordinary structural-anchor recognizer accepts a direct
`after subparagraph (X)` phrase, but not the source-owned `such` qualifier, so
the explicit predecessor and typed payload were left as a generic
`insert_after_missing_operands` residual.

The lowering seam now recognizes this bounded `such` spelling and admits an
`INSERT` only when the resolved host is the exact parent of the named anchor,
`quotedContent` has one same-kind child, and that child’s leading label proves a
distinct sibling target. The operation carries
`us_amend_insert_node_after_such` and the existing explicit-subunit scope
provenance; mismatched or missing payloads remain residual. Synthetic
positive/negative, materialization, and archive-backed PL 114-42 witnesses pin
the inherited anchor and mutation boundary.

## F72 — source-order structural terminal inserts retain the punctuation boundary — RESOLVED

PL 114-113 §706(b)(2) and PL 114-198 §503(b)(2)(B) say `inserting before the
semicolon at the end the following:` and carry nested subparagraph/subclause
blocks in `quotedContent`. The ordinary terminal insert recognizer can capture
an inline `quotedText` operand, but nested smart-quote markers make this source
lane unsafe to treat as a flat phrase; the instructions previously fell into
the generic `insert_after_missing_operands` residual.

The classifier now routes only this bounded source-order prefix to
`us_amend_insert_end_punctuation_structural`. Lowering requires a concrete
section/sub-unit target, a typed CONTENT payload, and at least one labelled
structural child. It emits a last-occurrence terminal `TEXT_REPLACE`, normalizing
only repeated USLM wrapper quotes immediately before typed child markers and
recording that normalization as a finding/provenance. A missing, untyped, or
non-structural payload remains the existing strict-rejectable terminal residual.
Synthetic positive/negative tests and archive-backed PL 114-113 / PL 114-198
witnesses pin the typed payload proof and punctuation mutation boundary.

## F73 — `consisting of` section inserts retain the sibling boundary — RESOLVED

PL 114-328 §§952(c)(1), 1241(k)(1), and 1251(a) say `inserting after section
N a new section M consisting of—`. The ordinary node-insert recognizer owns the
`the following` spelling and therefore left these typed section payloads in the
generic `us_amendatory_insert_after_missing_operands` residual.

The lowerer now recognizes only this bounded `consisting of` chapeau. It admits
an `INSERT` when the resolved target is an explicit chapter/subchapter/part
host, the payload has exactly one typed section child, and both the child label
and catchline prove the source-created section label. The operation carries the
explicit predecessor and new sibling addresses under
`us_amend_insert_node_after_consisting`; a mismatched direction, host, payload,
or label remains the existing strict-rejectable residual. Synthetic
positive/negative and archive-backed PL 114-328 witnesses pin the source-owned
identity and mutation boundary.

## F74 — unquoted statutory-list item inserts retain the phrase boundary — RESOLVED

PL 114-113 §403(a)(1)–(3) / 2 U.S.C. §905(g)(1)(B) says `inserting after the
item relating to … the following:`. The item description is an unquoted
statutory-list anchor while the new item is carried by a typed
`quotedContent` phrase; the generic insert-after recognizer therefore left all
three rows in `us_amendatory_insert_after_missing_operands`.

The lowerer now routes this bounded after-item spelling to a typed phrase patch.
It admits the operation only when the exact source anchor, one childless CONTENT
payload, resolved USC section/sub-unit scope, and source payload text agree; the
operation joins the new item after the anchor and retains any applicability
finding. Editorial table-of-sections/table-of-chapters forms, compound tails,
missing payloads, and mismatches remain typed residuals. Synthetic
positive/negative and archive-backed PL 114-113 witnesses pin the phrase
selector and mutation boundary.

## F75 — quoted inserted text retains its plain quoted anchor — RESOLVED

PL 114-113 §322(b)(2) / 26 U.S.C. §897(h)(4)(A)(ii) says `inserting “NEW” after
“real estate investment trust”`. USLM exposes the inserted phrase as the sole
typed `quotedText` operand while the old anchor remains a plain quoted source
span, so the ordinary two-typed-quote lane could not prove both operands.

The lowerer now recognizes this bounded source order and admits a `TEXT_PATCH`
only when the quoted source capture, sole typed replacement, resolved USC
section/sub-unit scope, and compound suffix agree. The operation carries
`us_amend_insert_after_quoted_anchor`; a missing/mismatched typed operand or
trailing action remains the generic strict-rejectable insert residual. Synthetic
positive/negative and the archive-backed PL 114-113 witness pin the anchor and
payload ownership.

## F76 — sentence-terminal strike inserts retain their positional boundary — RESOLVED (typed residual)

PL 116-136 §16007 / 39 U.S.C. §3210(a)(6)(D) says `striking the period at the
end of the first sentence and inserting the following: “…”`. The period is
described relative to a rendered sentence ordinal, not as a unique body-text
anchor. The lowerer previously left this source-owned shape in the generic
`us_amendatory_strike_insert_missing_operands` bucket even though the typed
replacement was present.

The sentence-strike recognizer now admits the bounded terminal-punctuation
spelling and routes it to the existing
`us_amendatory_sentence_strike_not_section_representable` finding. It emits
no operation: the sentence boundary remains an explicit capability residual,
and the typed replacement text is retained in the finding witness. A synthetic
terminal-period case and the archive-backed PL 116-136 instruction pin the
classification; ordinary `striking the period at the end` forms remain on the
typed terminal-punctuation lowering lane.

## F77 — flush-sentence placements retain their unlabeled source boundary — RESOLVED (typed residual)

PL 116-260 §117(a) / 42 U.S.C. §1395x(iii)(3)(C) says `inserting after
clause (ii) the following flush sentence`, while §204(b)(1)(B) says `striking
the flush sentence after subparagraph (B)`. `flush sentence` is a source-tree
continuation without a typed enumerator or exact text operand. The lowerer now
recognizes the unquoted action-prefix descriptor and emits
`us_amendatory_flush_sentence_not_section_representable` whenever the target
proof exists; it does not widen the clause target, invent a sibling identity, or
delete a neighbor. A phrase payload that merely contains the words `flush
sentence` remains on the ordinary quoted-operand lane. The canonical §117(a)
insert receives this typed residual; the canonical §204(b)(1)(B) strike remains
the more fundamental `us_amendatory_target_unresolved` receipt because its
codified target is absent, while a synthetic resolved-target strike pins the
flush-sentence family. Synthetic positive/negative tests and the archive
witnesses pin the residual accounting and the absence of replay authority.

## F78 — positional word strikes retain their rendered-text boundary — RESOLVED (typed residual)

PL 116-283 §1812(g)(2)(D)(i) says `striking the first three words and
inserting ...`; related heading/table amendments say `striking the third word
and the comma following that word` and `striking the first two words of the
subsection heading`. These forms carry a rendered-text ordinal but no typed old
literal. The lowerer now emits
`us_amendatory_positional_word_strike_not_section_representable` for the
resolved-target forms, with no operation. Quoted text that merely contains
`the first three words` remains an ordinary typed phrase swap because the
classifier is fenced to the action prefix. Synthetic positive/negative tests
and all three canonical PL 116-283 witnesses pin the residual and the absence
of replay authority.

## F79 — flush-matter strikes retain their unlabeled source boundary — RESOLVED (typed residual)

PL 116-92 §517(a)(3) / 32 U.S.C. §105(a) says `striking the flush matter
following paragraph (7)`. `flush matter` names an unlabeled USLM continuation,
not a typed child or exact section-text span. The lowerer now emits
`us_amendatory_flush_matter_not_section_representable` for the action-prefix
form and emits no operation. A contextual phrase such as `in the flush matter
... by striking “OLD” and inserting “NEW”` remains on the ordinary quoted-swap
lane because the classifier requires `striking` immediately before the
descriptor. Synthetic positive/negative tests and the canonical PL 116-92
witness pin the residual accounting and absence of replay authority.

## F80 — pure terminal-punctuation strikes retain their rendered-text boundary — RESOLVED (typed residual)

PL 116-92 §§1665(c)(1)(D)(ii)(I) and 1731(a)(35) say `striking the period at
the end` without an exact old literal or a typed child endpoint. The lowerer
now emits `us_amendatory_terminal_punctuation_strike_not_section_representable`
for pure strike forms and emits no operation. Strike-and-insert terminal
punctuation remains on its existing dedicated lane, while a quoted phrase such
as `“period at the end”` remains an ordinary typed swap because the classifier
is fenced to the action prefix. Synthetic positive/negative tests and both
canonical PL 116-92 witnesses pin the residual accounting and absence of replay
authority.

## F81 — noncanonical sentence-relative inserts retain their rendered boundary — RESOLVED (typed residual)

PL 116-136 §§3213(2)(A)(ii), 3213(4)(A)(i), and 3708(b)(2) place insertion
anchors as `before the period of the first/second sentence` or `in the third
sentence ... after physician`. These are sentence ordinals, not typed
section-text selectors. The existing sentence-anchor recognizer now covers
those source orders (including an unquoted plain-word anchor) and emits
`us_amendatory_sentence_anchor_insert_not_section_representable` with no
operation. A payload that merely contains the same words remains an ordinary
quoted insert because the new suffix scan rejects matches inside quoted text.
Synthetic positive/negative tests and the three canonical PL 116-136 witnesses
pin the residual accounting and absence of replay authority.

## F82 — quoted statutory-list item anchors retain typed phrase ownership — RESOLVED (lowering)

PL 116-12 §1(a)(2) / 38 U.S.C. §7404(b) says `inserting after the item
relating to “Physician and surgeon grade.” the following new item:
“Podiatrist grade.”`. The source carries the old list item in one typed
`quotedText` anchor and the new phrase in a childless `quotedContent` payload.
The lowerer now admits only that exact, resolved USC section/subunit shape under
`us_amend_insert_after_quoted_item_anchor`, and emits one text patch that joins
the typed anchor and replacement. Editorial chapter/table forms, compound
tails, and anchor/payload mismatches remain typed residuals; no raw quoted span
is allowed to authorize a patch. Synthetic lowering/materialization tests, a
mismatch negative, and the archive-backed PL 116-12 witness pin the provenance,
sibling preservation, and absence of silent payload widening.

## F83 — single-letter Roman range endpoints reach the cross-kind parser — RESOLVED (lowering)

PL 116-22 §205(a)(4)(C)(i) redesignates subparagraphs `(A)` through `(E)` as
clauses `(i)` through `(v)`, respectively, and adjusts the margins. The
destination endpoints `(i)` and `(v)` are each one alphabetic character, so
the generic alpha-range recognizer previously claimed the shape, measured an
invalid alphabetic span, and left the complete typed migration on the
`us_amendatory_unrecognized_redesignate_shape` residual. The parser now
defers when both clause/subclause endpoints are canonical Roman numerals, so
the existing source-owned alpha-to-Roman branch emits five high-end-first
`RENUMBER` operations under `us_amend_redesignate_range_cross_kind`. The
formatting tail remains source evidence only. A synthetic production-path
regression and the canonical PL 116-22 witness pin the five mappings; unequal
spans remain the existing strict-rejectable residual.

## F84 — past-tense table-of-sections anchors retain the chapter-analysis residual — RESOLVED (typed residual)

PL 116-30 §2(b) says to insert after `the item related to section 3316` in
the table of sections for chapter 33. `related to` is a source-published
past-tense variant of the existing `relating to` editorial anchor; neither
names a statutory body item. The chapter-analysis classifier now admits both
forms and routes them to `us_amendatory_chapter_analysis_insert`, preserving the
fact that LawVM has no table-of-sections node. Payload prose containing the same
words is fenced out, and the canonical PL 116-30 instruction plus synthetic
positive/negative production-path tests pin the residual accounting and absence
of replay authority.

## F85 — contiguous multi-child structural-end payloads preserve the typed tail — RESOLVED (lowering + dry-run)

PL 116-31 §2(1)(A) strikes subsection (a) through the end of paragraph (1) and
supplies a replacement subsection containing new paragraphs (1) and (2).  The
old paragraph (2) remains in the preserved parent tail until §2(1)(B) changes
its label and penalty text.  The structural-end recognizer now admits only a
source-owned contiguous numeric payload prefix beginning at the named endpoint;
gapped or mixed children remain `us_amendatory_tail_strike_insert_missing_operands`.
The dry-run replaces the parent prefix through the typed endpoint and keeps the
complete parent span authoritative while duplicate paragraph labels are
transient, deferring child indexing until the following typed patch restores
unique labels.  Synthetic positive/negative and composition tests, the
archive-backed PL 116-31 lowering witness, and the Title 18 2018→2020 row pin
the exact byte-equal replay and no sibling deletion.

## F86 — quoted Act titles do not hide amend-to-read chapeaux — RESOLVED (lowering)

PL 116-94 §212(a)(3)(D) places a quoted Act title before the typed phrase
`is amended to read as follows`.  The former action-prefix prefilter stopped at
that first quote and left the instruction as `us_amendatory_unrecognized_form`,
despite an explicit 2 U.S.C. §1802 target and typed `quotedContent` replacement.
The lowerer now reconstructs only the parsed unquoted source boundary (dropping
typed quoted operands and retaining their tails) for this one classifier recovery;
payload prose cannot trigger it.  The operation carries the named
`us_amend_to_read_quoted_target_prefix` provenance, while its pending effective
condition remains owned by the temporal dry-run lane.  Synthetic positive/negative
production-path tests and the canonical PL 116-94 lowering witness pin the
recovery and its replay boundary.

## F87 — each-place punctuation-word replacements — RESOLVED (lowering)

PL 118-159 §1701(a)(23)(A) / 10 U.S.C. §1558 says to strike `“,,”` **each
place it appears** and insert a comma. The existing punctuation-word family
already owned the exact quoted anchor and punctuation replacement, but its
recognizer did not admit the all-occurrence connector and its lowering path
forced a single selector occurrence. The lowerer now admits the bounded
`each/both place(s) it/they/such term appears/occurs` forms and carries the
source-owned all-occurrence selector (`occurrence=-1`, `Auto`) into the typed
patch. A free-form continuation remains the generic missing-operands residual;
the connector cannot silently consume a compound tail. Pinned by
`test_strike_insert_punctuation_word_honors_each_place_scope`, the negative
`test_strike_insert_punctuation_word_rejects_unbounded_each_place_tail`, and the
archive-backed Title 10 §1558 replay witness.

## F88 — fresh-section quote-wrapper projection — RESOLVED (comparison classification)

PL 115-72 §1005(a) adds new positive-law §1232 to title 11. The typed
whole-section INSERT carries the source USLM wrapper quotes and the enacted
curly apostrophe in `debtor’s`; the annual USC surface drops the wrapper and
renders `debtor's`. The source-faithful materialization is therefore not a
replay mismatch. A bounded comparison-only classifier now requires one typed
SECTION child, an empty before edition, a source quote-boundary witness, and
exact equality after deleting only the declared editorial quote characters.
Non-fresh, multi-operation, and changed-word canaries remain `lawvm_wrong`;
replay retains every source quote and `effect_execution_authorization` remains
false. The archive-backed Title 11 2016→2018 regression and synthetic
production-path positives/negatives pin the rule.

## F89 — renamed-subsection catchline expansion — RESOLVED (comparison classification)

PL 117-81 §716(a)(1) renumbers 10 U.S.C. §1110's former subsection (a) as
subsection (b), while §716(a)(2) inserts the new subsection (a). The 2020 source
body carries `(a) Procedures for Medical and Administrative Exemptions.—`; the
2022 annual-edition body carries the renamed `(b)` catchline as `Procedures for
Medical and Administrative Exemptions From Anthrax Vaccine Immunization
Program.—` even though no typed amendatory body operation inserts that phrase.
The source-faithful replay therefore retains the enacted shorter catchline and
the residual is an oracle-side publisher projection, alongside the existing
quote-glyph normalization.

The named comparison-only rule
`us_dry_run_residual_oracle_redesignated_subsection_catchline_projection` admits
only a uniquely resolved typed subsection `RENUMBER`, a source catchline whose
terminal punctuation is preserved, a typed after-section heading carrying the
copied phrase, and complete closure after removing that bounded phrase. A body
change, missing RENUMBER, or unrelated heading remains `lawvm_wrong`; no oracle
phrase can authorize a replay mutation. The exact archive-backed Title 10
§482 chain plus synthetic positive/body-change/no-renumber witnesses pin the
rule and keep the materialized text free of the oracle-only phrase.

## F90 — fresh-section CONTENT payload enters structured state — RESOLVED (structured execution)

PL 115-72 §1005(a)'s new positive-law Title 11 §1232 is lowered as a typed
whole-section `INSERT` whose USLM payload is a `CONTENT` carrier containing one
`SECTION` child. The structured execution seam now admits that exact carrier
for a fresh section, applies it through the universal core/tree-ops path, and
emits the normal subtree receipt. The admission is deliberately narrow: an
occupied destination, a multi-section carrier, or a child with a mismatched
source kind remains a typed `us_structured_state_payload_projection` refusal;
the carrier cannot widen into sibling state. Synthetic positive/multi-child
witnesses and the archive-backed 2016→2018 Title 11 §1232 operation pin the
boundary. This changes only structured-state candidate execution; the dry-run
and replay-authority gates remain unchanged.

## F91 — bounded through-tail selectors stay inside typed target subtrees — RESOLVED (structured execution)

PL 115-72 §1005(b)(1)(A)(i) / 11 U.S.C. §1222(a)(2) strikes the text beginning
`unless—` through the typed `the holder` endpoint in subparagraph (B), then
inserts `unless the holder`. The structured source conversion now attaches
each emitted descendant to its exact source parent path, so `(A)` and `(B)` are
children of paragraph (2) rather than orphan section roots. The structured
selector executor admits the bounded range only under the source-owned
through-tail provenance: it replaces the start node, removes only the typed
descendants through the inclusive end anchor, and carries the proven suffix
after `the holder` back to the start node. An absent/out-of-order endpoint, a
non-terminal endpoint for the terminal-punctuation family, or an endpoint on a
container with unowned descendants remains the named
`us_structured_state_text_selector_unresolved` residual. Synthetic exact-path
and cross-node witnesses plus the archive-backed PL 115-72 operation pin the
mutation boundary and subtree receipt; no sibling paragraph is widened or
deleted, and replay authorization remains false.

## F92 — child text patches synchronize the typed section aggregate — RESOLVED (structured execution)

The annual USC parser carries both a source-owned section `statutory_text` and
typed subsection/paragraph descendants.  A child `TEXT_PATCH`, `REPLACE`,
`INSERT`, `REPEAL`, or `MOVE` therefore must update the section aggregate as a
derived projection; otherwise structured parity compares a stale parent string
even when the targeted descendants are correct.  The structured materializer
now composes the exact normalized descendant surface, replaces it only when the
old surface occurs uniquely in the section text, and declares the section path
through a typed `recovery_path` allowance.  The universal apply seam validates
that allowance against the exact operation and before/candidate trees, so the
parent change is inside the mutation boundary and remains receipt/accounted.

The archive-backed PL 115-72 §1005(b)(1)(A)(i) / 11 U.S.C. §1222(a)(2) witness
now carries `unless the holder` in both the paragraph and its section aggregate,
with a validated `us_structured_state_parent_text_composition` declaration.
Synthetic production-path witnesses cover the positive projection and a
duplicate aggregate that must remain a typed
`us_structured_state_parent_text_composition_unresolved` refusal.  A source
section whose text is only a typed partial witness emits
`us_structured_state_parent_text_composition_partial_source` and does not guess
an ancestor rewrite.  Section-level operations and structurally non-composable
source aggregates remain explicit residuals rather than implicit fallbacks.

## F93 — annual source-footing metadata stays outside structured parity — RESOLVED (comparison projection)

Annual USC editions carry acquisition coordinates (`year`, locator) and changing
source-credit strings on section nodes.  Those fields are source/evidence
footing, not legal-state text; comparing them directly made a replay with exact
child content appear divergent at the body/section path.  The structured parity
projection now excludes only these typed source-footing attributes (alongside
the existing digest/locator fields) while retaining section identity, heading,
repeal state, container coordinates, and all text/children.  A synthetic
different-release-coordinate witness proves the projection is live; the
existing changed-text negative remains divergent.  No oracle text or source
metadata can authorize a replay mutation.

## F94 — inherited ClauseAST scope reaches typed intermediate nodes — RESOLVED (shadow evidence)

The source-owned ClauseAST shadow previously attached a target only when an
intermediate USLM node carried its own citation or the incumbent leaf-unit
iterator yielded that node.  A nested source container could therefore remain
`target_unresolved` even when its exact source parent already carried a proved
USC address.  The shadow parser now projects that parent carrier through the
existing typed sub-unit scope parser, using only the node's shallow source
content and exact parent identity.  Redesignation nodes stay on their
family-local paired-target lane and do not receive generic anchor widening.

The projection emits the existing
`us_clause_ast_source_tree_parent_scope` resolution witness; it never consults
the live tree, text-similarity matches, or sibling/list order, and the source
tree remains structurally replay-blocked.  A synthetic production-path USLM
container proves `title:10/section:123/paragraph:1` inheritance, while the
archive nested-scope fixture retains its unresolved multi-target wrappers.
The checked-in 26-fixture shadow census moves from 57/102 to 65/102 resolved
source nodes; this is evidence only, not the 95% held-out promotion gate.

## F95 — ClauseAST retains typed each-place exception applicability — RESOLVED (shadow evidence)

The U.S. amendatory parser already owns each-place strike exceptions as a
`ScopePredicate`, but the source-tree shadow previously retained only optional
exception keys/addresses and could drop the applicability carrier.  The shadow
now preserves that predicate in the node's temporal frame, including a typed
`unparsed` value when the owning exception parser cannot prove an item.  A
title-only source declaration is also carried as a typed title scope so proven
exception section addresses remain qualified without guessing a section.

Synthetic source-tree witnesses cover a parsed exception and a malformed
exception.  The malformed form remains `us_clause_ast_exception_set_unresolved`
and is never converted into an unconditional mutation scope; source-tree and
ClauseAST objects remain replay-blocked.

## F96 — ClauseAST preserves plural target-list candidates — RESOLVED (shadow evidence)

The incumbent U.S. parser owns bounded plural-section, following-section, and
explicit sub-unit-list grammars, but a source-tree shadow could previously
retain only the first resolved address (or lose the list entirely).  The shadow
now carries every parser-proved candidate in `ClauseASTTarget.candidates` and
marks the node with `us_clause_ast_source_tree_target_list`; the address remains
unresolved until a later typed admission proves one subject.  Malformed or
partial lists still produce no candidate set.  The list parser is reused as the
owning grammar, and no member is selected by XML order, text similarity, or
live-state lookup.

A synthetic production source-tree witness retains `title:35/section:111` and
`title:35/section:112` together and remains replay-blocked.  The new rule is
catalogued and the existing 26-fixture census remains free of accidental list
matches.

## F97 — ClauseAST source-tree accounting rejects broken structure — RESOLVED (shadow integrity)

The source-tree shadow previously checked only duplicate node/source identities
and the replay-authority block.  A malformed carrier could therefore expose a
missing parent or child edge, a dependency endpoint outside the tree, a source
span from another artifact, or non-conserving coverage counts to downstream
evidence.  The typed source-tree waist now validates those edges and requires
target-resolution and source-span counts to conserve the node denominator under
`us_clause_ast_source_tree_invariant`.  Invalid structure fails loudly; no edge
is repaired, dropped, or promoted to replay authority.  Synthetic production-
path witnesses cover missing child/parent edges and non-conserving coverage.

## F98 — ClauseAST retains typed structural range/list members — RESOLVED (shadow evidence)

The incumbent U.S. lowerer already proves bounded structural child sets for
explicit-parent lists, contiguous range strikes, mixed structural lists, and
strike-and-insert ranges/lists.  The source-owned ClauseAST shadow now carries
those exact child addresses in a separate typed `structural_targets` carrier
beside the enclosing clause scope.  The parent target is never overwritten, no
list member is selected, and malformed or unproved ranges remain absent rather
than being enumerated from labels or source order.  Synthetic positive and
negative production-path witnesses plus the archive §8101(4) and §845(a)(3)(B)
fixtures cover the family.  The carrier is residual/shadow evidence only and
cannot authorize replay.

## F99 — ClauseAST preserves exact sibling source order — RESOLVED (shadow evidence)

The source-tree lane now emits a typed predecessor edge for each adjacent pair
of exact siblings under the same source parent, ordered by the source-owned
sequence.  The edge is an evidence dependency under
`us_clause_ast_source_tree_source_order`; it does not impose replay precedence,
choose a target, or replace the operation-level group/atomicity contract.
Duplicate sequence values fail the source-tree invariant instead of allowing
Python sort stability to choose an order.  A synthetic production-path source
tree with two sibling paragraphs covers the edge and remains replay-blocked.

## F100 — ClauseAST retains typed intermediate scope witnesses — RESOLVED (shadow evidence)

The U.S. instruction iterator already returns intermediate chapeau text that
proves how a nested leaf descended from its inherited section target.  The
ClauseAST source tree previously discarded that carrier after using the typed
address.  It now retains the exact witness as `scope_witness_text` under
`us_clause_ast_source_tree_scope_witness`; the text is evidence only, is not
re-scanned, and cannot authorize target selection or replay.  The archive
PLAW-116publ283 §1811(d)(4)(D)(iii)(II) nested-scope fixture covers the positive
leaf and the top-level no-witness negative.

## F101 — terminal strike-insert order and punctuation-word variants lower — RESOLVED (lowering)

The archive-backed lowering census contains terminal edits written as `striking
at the end the period`, `striking the period at the ending`, and `inserting a
semi-colon` (PL 117-263 and PL 115-141 witnesses).  These are the same typed
last-occurrence punctuation boundary as the established `period at the end`
family; the source-order and `semi-colon` spellings previously fell into the
generic `us_amendatory_strike_insert_missing_operands` residual.

The existing terminal-punctuation recognizer now admits only those bounded
lexical variants, maps `semi-colon`/`semi colon` through the shared typed
punctuation table, and emits the existing `us_amend_strike_insert_end_punctuation`
TEXT_PATCH.  The selector remains the target's last typed punctuation occurrence;
no section-wide fallback or raw-text authorization is added.  Synthetic
production-path positives cover both order forms and the hyphenated spelling;
an `em dash` negative remains the generic missing-operands finding.  No corpus
accuracy headline is claimed without a canonical archive rerun.

## F102 — quoted-old strike-inserts with em-dash operands lower — RESOLVED (lowering)

PL 118-159 carries a quoted old phrase followed by the unquoted operand `an em
dash`.  The source has an exact old-literal selector, so this is the existing
typed punctuation-word phrase family rather than the held-out positional
`matter preceding` form.  The lowerer now accepts `a`/`an em dash` and maps it
through the shared punctuation table to `—`, emitting the ordinary
`us_amend_strike_insert_punct_word` text patch.  A quoted replacement that merely
contains the words “em dash” remains the ordinary two-quoted phrase swap, and
the unquoted positional form remains residual.  Synthetic production-path
positive and payload-negative witnesses pin the boundary; no corpus accuracy
headline is claimed without a canonical archive rerun.

## F103 — source-quoted old section-list strike-inserts lower — RESOLVED (lowering)

PL 115-91 §1051(a)(20)(D) quotes the old operand as `striking sections 375 and
376` while carrying the replacement as one typed `quotedText` operand,
`sections 275 and 276`.  The source text therefore provides the exact old
literal selector, but only the typed replacement authorizes the patch.  The
lowerer now admits this bounded section-list grammar through
`us_amend_strike_insert_unquoted_section_list`, requiring both lists to parse,
to have equal cardinality, and to contain no duplicate labels before emitting
the ordinary TEXT_PATCH.  The target remains the proved
`title:10/section:2564/subsection:e` text node; no section-wide fallback or
raw quoted-text authority is introduced.

Synthetic production-path tests cover the accepted two-member list and reject
an unequal-cardinality replacement with
`us_amendatory_strike_insert_unquoted_section_list_unparsed`.  A direct
archive inspection of the PL 115-91 instruction proves the same typed patch;
the archive-backed pytest is skipped when the canonical-root flag is absent.
No corpus accuracy headline is claimed without a canonical archive rerun.

## F104 — terminal strike-insert bare-unit and source-order variants lower — RESOLVED (lowering)

The recent residual scan found terminal punctuation edits whose source wording
was explicit but fell outside the existing bounded recognizer: `at end` without
the article, `of the paragraph` without a parenthesized label, a quoted
replacement whose `at the end of ...` qualifier follows the insertion, and
`each of paragraphs (1) and (2)`.  The recognizer now admits those lexical
variants, plus the witnessed `and by inserting` connector and an article before
a quoted punctuation operand.  It preserves the terminal `Last` selector and
drills only to an explicitly labelled child; the `each of` list emits one
atomic patch per named sibling.

Synthetic production-path tests cover bare-unit/source-order forms and the
explicit paragraph list.  Direct archive witnesses cover PL 115-91
§843(a)(1)(B)(ii), PL 117-167 §10312(f)(2)(D)(ii), PL 118-14 §3(3)(A), PL
118-31 §3514(k)(2)(B)(iii), and PL 118-272 §2211(a)(4)(B); the archive-backed
pytest is skipped without the canonical-root flag.  Ordinary phrase swaps and
unmapped punctuation words remain outside this lane.

## F105 — terminal strike-insert item endpoints lower — RESOLVED (lowering)

Recent residual witnesses PL 117-169 §11201(a)(3)(A)(i)(III) and PL 117-200
§2(b)(2) name the terminal punctuation of an explicit item nested below a
resolved clause/subparagraph target.  The bounded terminal recognizer now
admits `item` as a typed endpoint and accepts the witnessed `as redesignated by
subclause (I)` modifier.  Lowering appends only the named item to the already
proved address and emits the existing last-occurrence terminal TEXT_PATCH; it
does not treat the redesignation citation as a second target or widen to the
parent node.

Synthetic production-path tests cover both a quoted replacement and a word
punctuation replacement, with exact item targets and last-occurrence selectors.
Direct archive checks prove both residual instructions; the archive-backed
pytest is skipped when the canonical-root flag is absent.  The existing
unmapped punctuation negative remains residual.

## F106 — duplicated through-tail endpoint phrase — RESOLVED (historical tolerance)

PL 118-159 §806(b)(3)(B) publishes a bounded through-tail endpoint as
``(2) for the for the engineering and manufacturing development phase, or
production and deployment phase, includes a cost estimate``.  The 2023 Title 10
edition contains the source-intended single ``for the`` phrase, so the literal
typed endpoint otherwise refuses and leaves the preceding sibling patch
over-materialized.  The lowerer now admits exactly one adjacent duplicate of the
fixed phrase ``for the`` in the extracted endpoint, removes only the second
copy, and carries ``us_amend_strike_insert_through_tail_duplicate_for_the`` on
the operation and finding.  The generic through-tail provenance remains on the
operation so replay still uses the existing bounded selector; no source or
oracle text is re-scanned at apply time.

The tolerance is strict-rejectable and refuses to normalize multiple duplicate
matches.  Synthetic positive and clean-endpoint negative production-path tests,
plus the archive-backed Title 10 2023→2024 §3222 regression, pin the rule.  The
real row now reaches exact agreement; the source finding remains in the lowering
ledger.  This rule is a source-tolerance witness, not a general prose repair or
permission to widen a through-tail endpoint.

## Implications for next work (priority order)
0. **THE binding constraint for more agreements is the amendatory LOWERING layer,
   not the dry-run surface.** F9a closed the "no op at all" half of the gap; the
   remaining gap is multiply-amended sections with a still-un-lowered SIBLING op.
   The current PL 116-54 (SBRA) scan leaves one typed residual: a clerical
   table-of-subchapters insertion whose actual §1181–§1194 section block already
   lowers separately. It must remain outside legal state because LawVM has no
   editorial table node. Across the corpus, the next agreement-yielding work is
   still the remaining punctuation `strike_insert` + non-quotedText strike forms
   in `amendatory.py`'s `_classify_action` / strike branch (F87 closes the bounded
   each-place punctuation-word subfamily). The dry-run sub-section materialization
   (F8/F9b) is ready to consume those ops once lowered.
1. **Editorial-faithfulness + sub-section levers (F6/F7/F8) — DONE.** F7 prunes
   govinfo marginal sidenotes + page stamps from the materialized payload
   (faithfulness fix); F6 folds curly/straight quote shapes in the comparison
   projection; F8 materializes sub-section-targeted ops at the right node. Result on
   2018→2020: **1 agreement (§525) unchanged at 1/40**, but `oracle_suspect` rises
   from 1 to 4 (§366 + §1329 + §330 + the §365 sunset) — three residuals correctly
   re-typed from `lawvm_wrong` to oracle editorial pathology, never repaired. The
   four prior structural refusals are now typed sub-section residuals. §1328/§501
   remain typed residuals blocked solely by the F3 footnote digit, deliberately not
   forced. 2023→2024 is unchanged (§507 oracle_suspect, §109/§1182 sunset, 0
   missing_source). No agreement was forced; an honest 1/40 with correctly-typed
   residuals beats a forced number.
2. US temporal/sunset modeling (F2) — DONE at the detection+classification layer:
   the dry-run distinguishes `missing_source` (un-lowered amendment) from
   `sunset_reversion` (expired temporary provision), with §109/§1182 reclassified
   on the 2023→2024 window using the prior editions + sunset notes as witnesses
   (see the "Sunset/temporal (F2 resolution)" section). The remaining lever is
   full temporal-replay materialization — produce the reverted text from a
   temporary-overlay expiry rather than recognize it against the prior edition.
2a. F3 deferred-op accounting — DONE at the aggregate/reporting layer: `deferred_op`
   is an OLRC pre-incorporation/editorial-timing bucket, so
   `coverage_source_present` excludes it with F1 `oracle_suspect` and F2
   `sunset_reversion`. `missing_source` and `lawvm_wrong` stay in the denominator
   because those are still billable lowering/replay gaps.
3. Insert-after editorial spacing (F1) — decide whether to declare a named OLRC
   normalization or keep as `oracle_suspect`.
