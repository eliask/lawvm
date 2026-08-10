# Bilingual Expression Review Surface — Full Plan

> **Status (2026-08-10):** Proposed, non-normative implementation plan.
> This document does not freeze a public schema, authorize replay, certify a
> translation, or decide which language expression controls.
> Remaining schema and
> authority decisions still require owner adjudication before publication.
>
> **Kind:** Descriptive target and ordered work plan for the LawVM Explorer,
> its export projection, and the existing parallel-expression evidence spine.

## 1. Decision summary

The LawVM Explorer bilingual mode should be a **neutral parallel-expression
review surface**, not a word-diff view and not a translation-quality badge.

Its durable value comes from combining four things:

1. independently verified FI and SV expression states at explicit dates;
2. synchronized navigation over typed structural-unit alignments;
3. high-precision, typed cross-expression findings for facts that normally
   survive translation (citations, quantities, dates, identifiers, structure);
4. total accounting and provenance so a clean-looking view never implies more
   than the checks actually established.

The checking semantics must live in the existing Python evidence/surface lane,
principally `lawvm.ingest.parallel_text_witness` and the FI parallel-expression
program. The browser consumes a projection. It must not grow an independent
JavaScript regex linter that can drift from the corpus/API/checker result.

The initial useful product is deliberately modest, and precedes the linter:

```text
paired FI/SV structural unit
  + neutral text in two synchronized panes
  + exact expression/date/source provenance
  + separate state, pairing, and QA status axes
  + explicit one-sided/ambiguous structural observations
  + explicit unpaired/ambiguous/residual states
```

Normal translated prose is expected to differ almost completely and therefore
receives no diff coloring. Only a selected finding may mark its exact witness
span temporarily.

### 1.1 Adjudicated stratum model

The Pro review confirms the user's concern that the proposed “linter” sits on a
different stratum from the ordinary viewer. Keep the following layers separate
in types, UI status, persistence, and maximum claim:

0. **expression-state projection:** independently replayed FI and SV states,
   each verified against its own checkpoint/root;
1. **pairing and commensurability:** the temporal coordinate and governed
   structural reason for placing two units beside one another;
2. **parallel QA:** deterministic structure and invariant-token observations;
   these are evidence-plane review candidates, halfway toward semantics but
   never semantic equivalence or replay authority;
3. **typed surface semantics:** independently parsed references, definitions,
   actor/modality, negation, conditions, exceptions, temporal frames, sanctions,
   and related facts compared as typed observations;
4. **overlay proposals and review:** multilingual similarity, candidate clause
   alignment, explanations, and reviewer dispositions.

No clean or failed result in a later layer changes either expression state.
No missing later-layer result weakens a verified expression-state root; it
instead appears as `not_computed`, `uncheckable`, or another typed residual.

### 1.2 First-demo decision

The first demo implements layers 0–1 and their visible structural account:

- one shared scrolling table with one row per comparable structural coordinate;
- two independently verified expression-state badges;
- a separate temporal/structural pairing status;
- a separate parallel-QA status that honestly says checks are not computed;
- exact-address and one-sided row statuses, summary counts, and issue navigation.

It deliberately does **not** implement a browser-side token checker. The first
checker release begins only after the canonical Python witness/account can emit
typed per-unit projection rows.

## 2. Existing owners that must be reused

This work is not greenfield. The following repository surfaces already own
important parts of the problem.

### 2.1 Viewer expression mode

`viewer/statute-timeline.js` already provides:

- grouped source-expression alternatives instead of separate statute-picker
  duplicates;
- independently loaded and hash-checked expression artifacts;
- a neutral FI/SV side-by-side view;
- structural-address row union and synchronized per-row scrolling;
- language-specific checkpoint selection with the exact selected dates shown;
- source-language switching separate from interface-language switching.

Preserve those properties. The plan extends this mode with governed findings;
it does not merge FI and SV replay state or reintroduce ordinary word diffs.

### 2.2 Invariant-token checker

`src/lawvm/ingest/parallel_text_witness.py` is the canonical current owner for
language-invariant token comparison. It already provides:

- typed `InvariantSpec`, `ParallelTextDisagreement`, and
  `ParallelWitnessResult` carriers;
- jurisdiction-parameterized token classes;
- citation canonicalization, optional decimal/integer comparison, source
  surfaces, deterministic ordering, and candidate-only semantics;
- set comparison, which avoids treating legitimate repetition differences as
  errors;
- classifier regexes routed through `compile_classifier_regex`.

Its current validated default is intentionally narrow: FI/SV statute citations.
Decimal and standalone-integer modes exist but are noisier and opt-in. Expansion
must be corpus-measured and versioned rather than silently changing that default.

`src/lawvm/tools/fi_parallel_witness.py` owns corpus acquisition, pairing, and
reporting for that checker. The viewer exporter should consume the same core
result, not reproduce the driver or scanner.

### 2.3 Structural and historical pairing program

The `fi-parallel-*` tools already inventory source pairs, original and PIT
address alignment, amendment chains, snapshot/event association, collisions,
and qualified Swedish replay. They establish important boundaries:

- one work has multiple language expressions;
- each expression has independent source, state, and checkpoint provenance;
- an observed Swedish keeper snapshot is not replay authority;
- same address is a structural alignment fact, not proof of semantic identity;
- the Finnish expression is not a silent correctness oracle;
- pair residuals remain visible.

The older `lawvm bilingual` structural census is useful evidence, but it is not
the new viewer rule engine. Any durable structural check should converge on the
typed address/PIT account rather than add another parser or raw XML comparator.

### 2.4 Expression-scoped proof design

`notes/CERTIFICATE_EXPRESSION_SUBJECT_DESIGN_V1.md` correctly separates:

- FI expression certificate;
- SV expression certificate;
- parallel address account;
- parallel effect account;
- parallel residual account.

The viewer may report the available components, but must never collapse them
into one multilingual state root or a generic “bilingual law valid” badge.

## 3. Scope, terminology, and maximum claim

### 3.1 Product scope

The planned surface covers official or otherwise explicitly paired language
expressions of the same work. FI/SV is the first deployment, but the rule
catalog and projection shape must not encode Finnish as the only possible
jurisdiction or two languages as the maximum arity.

The first UI remains two-pane. The data model may represent an expression group
with more than two members so EU or other multilingual corpora do not require an
identity migration later.

### 3.2 Canonical terms

- **expression:** one language expression of a legal work, identified by work
  identity plus language;
- **expression state:** one expression's independently built state at a stated
  checkpoint/as-of coordinate;
- **parallel unit alignment:** a governed relationship between one unit in one
  expression and zero or more candidate units in another;
- **parallel finding:** a typed evidence/projection observation about a pair;
- **review disposition:** an optional human/overlay assessment of a finding;
- **clean for profile:** no blocking residual or disagreement under one named
  check profile—not semantic equivalence and not translation certification.

### 3.3 Maximum public claim

For an aligned row with no finding, the strongest default statement is:

> The selected expressions have an aligned structural unit, and every check
> enabled by profile P produced no disagreement for the declared token/fact
> classes. Semantic equivalence was not computed.

For a finding:

> A deterministic comparison observed a cross-expression difference in the
> named class and exact unit. The observation is a review candidate; LawVM has
> not decided that either language text is wrong or controlling.

### 3.4 Explicitly excluded claims

The surface does not claim:

- that all translated words or meanings agree;
- that matching symbols prove equivalent legal effect;
- that a missing token proves an official translation error;
- that Finnish controls Swedish, or vice versa;
- that a keeper-published consolidated checkpoint is an independently enacted
  manifestation;
- that nearest-date pairing proves synchronized legal-time publication;
- that a structural address shared across languages proves node identity;
- that a reviewer dismissal changes source or replay state.

## 4. Primary user jobs

The design must optimize these concrete review tasks.

1. **Read both authentic/official expressions together.** Keep matching
   structural units aligned despite different text lengths.
2. **Locate likely material transcription or expression divergence.** Jump
   directly to mismatched citations, quantities, dates, identifiers, and
   structural facts.
3. **Understand pairing quality.** See whether the units are exactly address
   aligned, split/merged, absent, ambiguous, or only artifact-level paired.
4. **Separate source, replay, and publication issues.** A finding must show
   which expression state, manifestation, source locator, and rule produced it.
5. **Review efficiently at corpus breadth.** Filter, navigate, export, and
   disposition findings without re-running a full corpus compilation.
6. **Inspect historical change.** Move both expressions through comparable PIT
   states while retaining each side's exact date and independent verification.

### 5.2 Clock discipline

The expression timelines carry more than one kind of date and the viewer must
not collapse them:

- the **legal-state coordinate** (an effective/commencement date at which a
  replayed state is claimed to govern);
- the **source/version coordinate** (the date Finlex or a keeper used for an
  expression-specific manifestation or checkpoint); and
- the **acquisition/provenance coordinate** (when LawVM obtained or hashed the
  bytes).

For the first demo we make one explicit, bounded assumption: all language
expressions carrying the same `(jurisdiction, work_id)` share the act's
commencement/effective-date sequence. The exporter enforces that assumption
and blocks a pair with a mismatched sequence as a typed manifest failure. The
viewer therefore has one work-level legal clock and never surfaces a
publication/acquisition date or a date-skew diagnostic. If an older paired
artifact lacks a checkpoint at the selected work date, it is folded at that
date for inspection but its own checkpoint badge remains unavailable; this is
not treated as a nearest-prior legal state.

Future exports may promote a pair to `accepted_event` only from explicit shared
work/effect and effective-date evidence. Text equality, equal hashes, a
nearest-prior rule, or structural-address equality cannot promote that status.
The UI's independent FI/SV checkpoint badges remain meaningful in every case:
they prove each pane against its own LawVM export, not cross-language legal
state identity.

## 5. Information architecture and interaction design

### 5.1 Persistent pair header

The bilingual mode header should always show:

- canonical work ID and title;
- left and right expression language;
- the selected work-level effective date;
- pairing policy (`accepted_event`, `exact_date`, `work_clock_assumed`,
  `unpaired`);
- no publication/acquisition date or date-skew field;
- independent verification badge/root for each expression;
- source/manifestation locator and digest affordance;
- enabled check profile and its version;
- overall account status: `complete`, `qualified`, or `blocked`.

Do not compress two verification badges into one. A clean FI state and blocked
SV state must remain visibly distinct.

The header exposes four axes, even when one is unavailable:

```text
FI STATE       verified / failed / pending
SV STATE       verified / failed / pending
PAIRING        accepted/exact date, shared work clock, or unpaired
PARALLEL QA    findings + unchecked units, or explicitly not computed
```

“Pairing” never inherits green state-verification styling, and “no findings”
never replaces “not computed.”

### 5.2 Timeline behavior

There is one reader gesture, but two explicit expression coordinates.

- The main date/timeline control selects a work-level pair point.
- Exact event/date pairing is preferred, with the shared work clock as the v1
  fallback for an older artifact missing that checkpoint.
- Publication/acquisition coordinates are never selected or displayed as legal
  counterparts.
- Missing or ambiguous counterpart state is selectable as a residual; it must
  not silently disappear.
- Arrow navigation advances through pair points and never traps the user in a
  dossier/transition-only state.
- Source-expression switching retains the work, selected pair point, structural
  anchor, and review filters where valid.

### 5.3 Pair summary bar

Show compact counts with filters:

```text
0 blocking · 3 warnings · 12 informational · 4 unpaired units
```

Filters:

- severity;
- rule family;
- structural level;
- present-in-left/right;
- unpaired or ambiguous units;
- unresolved vs reviewed overlay disposition;
- selected date/event;
- “findings only” and “all structure”.

Provide previous/next finding buttons and keyboard shortcuts. The summary must
distinguish `0 findings under profile` from `profile did not check this class`.

### 5.4 Structural row presentation

Each row should contain:

- localized structural address and headings for both expressions;
- alignment relation and its basis;
- neutral FI and SV text;
- compact finding badges in a gutter/header;
- an optional collapsed evidence drawer;
- independent source links where available.

Default text remains unhighlighted. Selecting one finding may temporarily mark
only its exact spans and scroll both spans into view. The mark disappears when
the finding is deselected. Do not retain whole-word difference coloring.

Alignment relations shown to users should use neutral vocabulary:

```text
same canonical address
accepted unit correspondence
split/merge relationship
candidate correspondence
ambiguous counterpart
no counterpart established
```

`inserted`, `removed`, `changed`, and tracked `<ins>/<del>` rendering are
reserved for within-expression history or an explicitly accepted, witnessed
cross-expression assertion. Same address alone is insufficient.

The closed projection vocabulary is:

```text
exact_address
accepted_correspondence
effect_bound_correspondence
candidate_correspondence
ambiguous_correspondence
one_sided_fi
one_sided_sv
normalization_collision
not_comparable
```

The demo can emit only `exact_address`, `one_sided_fi`, `one_sided_sv`, and
`not_comparable`; it must not manufacture the stronger statuses from rendered
text, DOM position, or address ancestry.

### 5.5 Shared row geometry and scrolling

The desktop default is one scroll container containing a two-column row grid,
not two independently scrolling documents:

- every paired structural coordinate owns one grid row;
- both expression cells stretch to the height of the taller cell, making their
  next structural starts exactly level without JavaScript height measurement;
- a missing counterpart occupies an explicit placeholder cell in that row;
- the sticky two-column header and body use the same column definition;
- hover, focus, issue navigation, and deep links select the entire pair row;
- rows may stack on narrow viewports while remaining one ordered scroll surface.

This is robust for unequal translations, one-sided units, long tables, zoom,
font loading, and reflow because CSS layout—not cached pixel padding—owns row
height. A later optional independent-pane mode may preserve source-row offsets
and align exact/accepted anchors, but it is a fallback for specialized reading,
not the default. Never use HTML table `rowspan` to encode legal correspondence;
split/merge relations need explicit endpoint groups and typed evidence.

### 5.6 Review workflow

Optional reviewer actions belong to an overlay plane:

```text
unreviewed
acknowledged_expected_difference
source_issue_candidate
pipeline_issue_candidate
needs_legal_review
resolved_by_external_record
```

Each disposition needs reviewer identity, time, comment/reason code, finding
version/root, and optional evidence link. It never mutates source text, replay
state, the original finding, or certificate status automatically.

Useful exports:

- permalink to work/pair point/address/finding;
- copy both texts and metadata;
- JSON/CSV review packet;
- deterministic finding bundle for offline review.

## 6. Check-family catalogue

The catalogue is ordered by reliability. A later class may be useful without
being allowed to inherit the stronger wording of an earlier class.

### 6.1 Tier A: hard deterministic observations

#### A1. Pair and source totality

- expected expression absent;
- source manifestation absent;
- expression state unavailable;
- exact source/checkpoint digest unavailable;
- keeper-date/event pairing skew;
- correction/corrigendum state unresolved.

These are often more important than text differences because they define
whether comparison is commensurate at all.

#### A2. Structural universe

- unit present on only one side;
- kind mismatch at aligned address;
- chapter/section/subsection/item label mismatch after governed normalization;
- child count or order mismatch;
- split/merge/relayout relation;
- ambiguous or uncovered alignment;
- heading presence/absence and numbered-heading mismatch;
- appendix/annex/footnote/table presence and shape.

The checker consumes typed address trees/accounts. It must not infer legal
identity from DOM order or rendered text.

#### A3. Statute and legal-document citations

Examples:

```text
668/2013
(668/2013)
1105/90 ↔ 1105/1990
EU 2016/679 / CELEX identifiers
```

Compare canonical citation identity with set semantics by default. Preserve raw
surfaces and order/count as informational evidence. Resolution-set comparison
is a separate stronger check when both expressions have typed references.

#### A4. Numeric quantities

Token families must be distinct:

- integer;
- decimal;
- signed number;
- range;
- ratio/fraction;
- percentage;
- currency amount;
- measured quantity;
- threshold/inequality;
- year, date, and time expression;
- formula variable or numbered identifier.

The user's illustrative `\b(\d+|\d+[,.]\d+)\b` is a useful intuition but not a
safe owner: the integer alternative can consume a decimal prefix, `\b` has
language/runtime boundary surprises, and the same digits may be part of a date,
citation, list marker, or unit. Use one priority-ordered scanner that first owns
citations/dates/ranges/quantities and only then emits residual integers.

#### A5. Symbolic and identifier tokens

- standalone Latin/Greek variables;
- uppercase acronym runs;
- section/list letter enumerators;
- mathematical/comparison operators;
- currency and percentage symbols;
- URLs, email-like addresses, registry IDs, product/type codes;
- quoted literal labels when exact copying is expected.

The illustrative `\b[A-Z]\b` is too narrow and noisy. It misses `Å`, `Ä`, `Ö`,
Greek letters, and Unicode boundaries, while matching ordinary initials. Use
Unicode categories and context classification. A single uppercase letter is a
warning candidate only when typed as a formula variable, enumerator, code, or
other protected symbol; otherwise it is informational or ignored.

#### A6. Delimiter and layout integrity

- unbalanced parentheses, brackets, braces, or quotation marks per expression;
- aligned list-marker topology;
- table row/column and merged-cell shape;
- formula/token order where a formula grammar exists;
- suspicious replacement characters, control characters, or encoding damage;
- empty/non-empty unit asymmetry and exact duplicate unit candidates.

Punctuation parity in ordinary prose is not required. Only typed structural or
balanced-delimiter facts qualify.

### 6.2 Tier B: grammar-derived semantic observations

These require independently parsed source-surface objects in both expressions.
Raw substring/regex pairs must not authorize them.

- resolved reference-target-set parity;
- dates, commencement, expiry, and applicability frames;
- negation polarity;
- modal-force class;
- actor/obligation/permission/prohibition frames;
- condition/exception topology;
- conjunction/disjunction topology;
- definition-site and scope parity;
- enumerated subject-set cardinality;
- sanction/threshold relationship;
- typed unit/currency conversion equivalence.

Initial status is finding/research evidence only. These checks do not mutate
state or decide which expression is correct.

### 6.3 Tier C: proposals and review aids

- terminology consistency across the same work/history;
- dictionary/glossary candidate alignments;
- embedding or machine-translation similarity;
- likely omission/addition spans;
- named-entity correspondence proposals;
- LLM-generated explanation or translation suggestions.

Tier C is an overlay. It must carry provider/model/version provenance, never
affect replay or clean certification, and never replace a Tier A/B residual.
Its UI wording is “proposal” or “review aid,” not “finding proved.”

## 7. Normalization and comparison policy

### 7.1 One tokenization pass

For each structural unit:

```text
source text
  → Unicode-aware lexical scan
  → priority-owned typed tokens
  → per-kind normalizer
  → typed token account
  → cross-expression comparator
  → findings + residuals + coverage
```

A related token family must be one scanner/recognizer, not many overlapping
regex scans with span-dedup races. Simple predicates may use module-scope
`compile_classifier_regex` patterns with required-literal/prefilter discipline.

### 7.2 Required canonicalizations

Candidate canonicalizations, each with a rule ID and raw witness:

- Unicode normalization and NBSP/thin-space grouping;
- decimal comma/dot where the token grammar proves decimal usage;
- digit grouping (`1 500,00`);
- hyphen/en-dash/minus normalization inside ranges;
- two- vs four-digit citation year where jurisdiction policy permits;
- optional citation parentheses;
- equivalent date formats to an ISO fact;
- equivalent unit spellings only through a closed unit registry;
- case normalization only for identifiers whose grammar declares it safe.

Ambiguous `1,000`-style locale cases remain residuals; they are not silently
canonicalized. Number words (`kaksi`/`två`) are outside Tier A unless a governed
language parser produces a typed numeric fact.

### 7.3 Set, multiset, and order

No single comparison policy fits every class.

- citations: set equality is the current safe default; repetition count is
  informational;
- unique identifiers and dates: set plus order/context evidence;
- quantities/formulas: multiset and local order can be material;
- enumerators/structure: ordered sequence and parent context;
- defined/reference facts: typed subject/target sets;
- ordinary integers: context-partitioned, initially warning-only.

Every rule declares its comparison algebra. A profile cannot silently switch a
rule from set to multiset.

### 7.4 Result vocabulary

Per token/fact relationship:

```text
exact
equivalent_after_named_normalization
format_only_difference
present_left_only
present_right_only
count_mismatch
order_mismatch
value_mismatch
ambiguous
not_checked
blocked_by_pairing_or_parse_residual
```

Per unit account:

```text
complete_no_disagreement
complete_with_findings
qualified
blocked
not_applicable
```

`unknown`, an unrecognized rule ID, or an unowned token cannot become
`complete_no_disagreement`.

### 7.5 Widening scopes for translation segmentation

A token absent from one leaf may have moved because the expressions segment
sentences differently. Each applicable rule declares a bounded lookup ladder:

```text
exact paired leaf
paired parent
same subsection
same section
whole work
```

The account distinguishes `exact_local_match`,
`present_elsewhere_in_same_unit`, `segmentation_or_locality_difference`,
`one_sided_in_provision`, and `one_sided_in_work`. Only the latter two
normally become prominent candidates. Widening is evidence lookup only: it
cannot invent unit correspondence or semantic identity.

## 8. Typed model and conservation

The names below are planning names, not a frozen schema. Before implementation,
reconcile them with existing FI parallel carriers and extend the canonical
owner instead of creating duplicates.

### 8.1 Pair coordinate

```python
ParallelExpressionPairPoint(
    pair_point_id,
    work_ref,
    left_expression_ref,
    right_expression_ref,
    left_state_coordinate,
    right_state_coordinate,
    pairing_policy_id,
    pairing_basis,
    date_skew,
    source_roots,
    residual_ids,
)
```

Expression identity is work identity plus language. Grammar profile, exporter
version, source lane, and build profile are provenance, never identity.

### 8.2 Unit alignment

```python
ParallelUnitAlignment(
    alignment_id,
    pair_point_id,
    left_addresses,
    right_addresses,
    relation,
    basis,
    witness_ids,
    residual_ids,
)
```

Endpoint arrays support split/merge. A same-address observation may be a valid
alignment basis under a declared FI/SV structural profile, but it is not a
general cross-work identity rule.

### 8.3 Finding

```python
ParallelExpressionFinding(
    finding_id,
    pair_point_id,
    alignment_id,
    rule_id,
    rule_profile_id,
    category,
    severity,
    projection_status,
    left_witness_spans,
    right_witness_spans,
    raw_values,
    canonical_values,
    comparison_relation,
    normalization_rule_ids,
    source_artifact_ids,
    residual_ids,
    maximum_claim,
    excluded_claims,
)
```

Finding identity derives from exact pair point, alignment, rule/profile, token
subjects, and source roots—not row ordinal or DOM position.

### 8.4 Account

```text
input structural units
  = aligned accepted
  + aligned qualified
  + unpaired left
  + unpaired right
  + ambiguous
  + out of profile
  + blocked

typed candidate tokens/facts
  = exact/equivalent
  + disagreement findings
  + benign ignored by declared rule
  + typed residual
  + unowned violation
```

`unowned violation` must be zero for a complete profile account. The account
records checked classes and not-checked classes so absence of findings cannot
masquerade as comprehensive review.

## 9. Severity and false-positive policy

Severity is rule/profile policy, not a claim about which source is legally
wrong.

- **blocking:** comparison itself is invalid/incomplete (missing source root,
  ambiguous pair, unowned token, broken account), not merely a text mismatch;
- **warning:** potentially material mismatch worth human review (citation,
  date, quantity, resolved-reference set, protected identifier);
- **informational:** noisier or formatting-oriented observation (ordinary
  integer, acronym candidate, punctuation/layout);
- **proposal:** provider/semantic suggestion outside deterministic findings.

Rules for controlling noise:

1. compare within aligned structural units before whole-document comparison;
2. parse specialized tokens before residual integers;
3. use set semantics where repetition legitimately differs;
4. show source/date skew before text findings;
5. downgrade only through a named profile rule with reason;
6. keep dismissed/suppressed findings in the ledger;
7. measure every new class on a frozen corpus slice before enabling it by
   default;
8. publish precision-oriented examples and nearby legitimate negative cases.

## 10. Export and storage architecture

### 10.1 Canonical dossier vs viewer projection

The deterministic checker owns the canonical typed account. The viewer database
contains a re-derivable projection optimized for selected-work queries.

Do not make the browser database the only copy of findings or a source of
authority. Do not make the browser rerun the canonical scanner.

### 10.2 Proposed projection tables

Planning names:

```text
parallel_expression_pairs
parallel_unit_alignments
parallel_rule_profiles
parallel_findings
parallel_finding_spans
parallel_unit_accounts
parallel_pair_accounts
parallel_review_overlay_links     (links only; optional)
```

Each table needs explicit schema/profile version and source roots. Foreign keys
and closed-value validation should be used where SQLite permits. Family-graph
containers namespace expression/segment IDs; no address or content hash is
assumed globally unique across expressions.

### 10.3 Storage volume policy

The browser needs:

- unit alignments;
- findings and exact spans;
- per-unit/pair counts and profile coverage;
- enough raw/canonical token witness to explain a finding;
- source/profile/root provenance.

It does not need every benign ordinary word or a precomputed cross-language word
diff. The canonical dossier can retain/reproduce full token accounts; the viewer
projection stores disagreements plus aggregate checked/equivalent counts. This
keeps corpus-scale exports bounded without sacrificing total accounting.

### 10.4 Versioning

- Add a versioned projection schema or versioned optional table family.
- Do not mutate `transition-graph.v1` semantics.
- Do not modify a hashed certificate schema silently.
- A rule-profile change produces a new profile ID and account root.
- Old findings remain interpretable against their original profile.
- Public-schema freeze requires owner/Pro adjudication after a real corpus
  artifact and viewer contract test exist.

## 11. API and query surface

The first slice may be embedded SQLite only. The eventual HTTP API should expose
the same projection contract, release-pinned:

```text
GET /v1/expression-groups/{work}
GET /v1/expression-groups/{work}/pair-points
GET /v1/expression-groups/{work}/alignments
GET /v1/expression-groups/{work}/findings
GET /v1/expression-groups/{work}/accounts
```

Required filters:

- pair point/date;
- languages;
- address/prefix;
- severity/category/rule;
- projection status;
- bounded pagination.

Responses include release ID, artifact/root IDs, profile ID, maximum claim, and
excluded claims. API discovery must not require downloading every expression DB.

The viewer should use one adapter for SQLite and HTTP result rows. Semantics
must not be duplicated between the transports.

## 12. Performance and lifecycle

### 12.1 Export/checker

- Precompute checks at export time, not on every browser render.
- Use one scanner per unit and cache extraction by expression content hash plus
  check-profile ID.
- Scope caches to one source root/work/task and evict them in `finally` after
  their last use.
- Workers process independent works; each worker closes archive/SQLite/source
  handles and releases parsed trees after every task.
- Preserve deterministic corpus order when merging worker results.
- Bound worker count by measured memory, not CPU count alone.
- Track wall time, peak RSS/cgroup memory, cache size, units/tokens processed,
  and disposition totals.

### 12.2 Browser

- Load findings/accounts lazily for the selected pair point when practical.
- Index findings by address and severity once per loaded artifact.
- Retain only a small fold/blob cache for the secondary expression.
- Virtualize or incrementally render very large row sets if DOM size becomes a
  measured problem.
- Close superseded SQLite handles and abort stale fetches.
- Never recompute whole-corpus token scans in JavaScript.

## 13. Accessibility and localization

- All finding categories and structural labels have FI/EN/SV UI strings.
- Color is never the sole signal; badges include icon/text and accessible name.
- Finding spans use a selected-state outline/underline with sufficient contrast,
  not permanent red/green insertion/deletion colors.
- Keyboard users can move finding-to-finding, pane-to-pane, and re-sync panes.
- Screen readers receive the address, relation, finding category, present/absent
  side, raw values, and maximum claim.
- Sticky headers must not cover the focused structural row.
- On narrow screens, panes may stack while retaining paired-address navigation.

## 14. Banked high-value review modes

These are part of the complete product plan but are intentionally outside the
first demo.

### 14.1 Four-way amendment parity

For one typed legal-effect occurrence, show FI before→after and SV before→after
in a four-cell view. Compare target/action/effective-date, structural delta,
reference delta, quantity delta, and later semantic-frame delta. This removes
ordinary translation difference from the foreground and exposes cases where
only one expression changed, the expressions targeted different units, or a
later correction repaired one side.

### 14.2 Source lineage and divergence cause

Every unit/finding drawer should answer which enactment introduced each wording,
which FI/SV source manifestation supplied it, whether target/payload/temporal
binding was proved, which keeper checkpoint was observed, and which typed cause
class best explains non-commensurability. Cause candidates remain evidence; the
drawer states maximum and excluded claims.

### 14.3 Divergence history

Track first divergence, last clean state, introducing/correcting event,
persistence through checkpoints, and replay/source/keeper locality. Timeline
markers open the exact pair point, unit, and source event without changing the
legal-state axis.

### 14.4 Defined-term concordance

Pair definition sites and governed term uses; support one-to-many variants,
one-sided definitions/uses, historical term changes, a per-work bilingual
glossary, and search from either expression. Definition structure and typed
term-use overlays are primary; machine translation is only a candidate aid.

### 14.5 Typed semantic-frame parity

Compare independently parsed actor, modality, action, object, beneficiary,
condition, exception, temporal qualifier, threshold, delegation, sanction, and
reference-target facts. Results remain `compatible`, `candidate_difference`,
`one_sided_analysis`, `analysis_disagrees`, `not_computed`, or
`out_of_supported_profile`; they never certify translation equivalence.

### 14.6 Candidate clause alignment

Within an already paired structural unit, an optional overlay may propose
one-to-one, one-to-many, or many-to-one sentence/clause alignments using typed
token overlap, references, semantic frames, and multilingual similarity. It is
labelled “candidate clause correspondence—no legal identity claim,” appears on
request/hover, and is unnecessary for deterministic invariant checks.

## 15. Testing strategy

### 15.1 Checker unit tests

For every token/fact family:

- exact match;
- canonical formatting equivalent;
- left-only and right-only;
- count/order behavior;
- ambiguous syntax residual;
- nearby legitimate cross-language negative case;
- Unicode letters/digits/spaces/dashes;
- adversarial long input/performance bound;
- stable finding identity and deterministic serialization.

Specific regressions include:

- citation before integer ownership;
- decimal alternative not split into an integer prefix;
- `1105/90` vs `1105/1990` governed equivalence;
- `A`, `Å`, `Ä`, `Ö`, and Greek standalone symbols classified by context;
- ordinary initials not promoted to high-severity mismatch;
- number words not guessed into numeric equality;
- duplicate citation count difference benign under set profile;
- exact quantity count/order mismatch retained under a multiset profile.

### 15.2 Pair/account tests

- exact address pair;
- missing expression and missing state;
- unpaired left/right units;
- split and merge;
- ambiguous counterpart;
- same address with differing text remains structurally aligned but not
  semantically certified;
- nearest-date pairing exposes skew;
- closed conservation partitions and zero unowned rows;
- clean status blocked when a scoped residual exists.

### 15.3 Export contract tests

- canonical account → projection → SQLite/API rows without loss;
- exact schema/profile/source roots;
- no dynamic status defaults;
- malformed/unknown rule status rejected;
- repeated export byte/determinism check where applicable;
- family/manifest expression sets agree exactly;
- viewer projection never carries replay authorization.

### 15.4 Browser tests

- neutral panes contain no ordinary diff highlight markup;
- one shared scroll surface keeps structural starts exactly aligned for unequal
  cell heights, zoom, and reflow;
- all four state/pairing/QA axes remain independently visible;
- one-sided rows have explicit placeholders and issue navigation;
- selecting a finding marks only its exact spans;
- previous/next finding and filters work;
- unpaired/ambiguous rows remain navigable;
- FI/EN/SV labels and accessibility names render correctly;
- per-expression dates and verification badges remain separate;
- switching language/date restores address and review context;
- API and SQLite adapters render the same fixture;
- no stale fetch/DB can overwrite a newer selection.

Use a tiny hermetic two-expression fixture in normal affected CI where possible;
retain the real-corpus Playwright smoke as an additional canary.

### 15.5 Real-corpus and corpus-scale tests

- Pin at least one known clean citation pair and one seeded/real disagreement
  through the production acquisition → checker → exporter → viewer path.
- Measure new token classes on a frozen, stratified FI/SV sample before default
  enablement.
- Investigate every new default-profile warning class, not only aggregate rate.
- Assert account partitions and structural properties rather than fragile global
  exact counts.
- Run memory-bounded corpus jobs and record peak memory/cache closure.

## 16. Ordered implementation plan

### Phase 0 — owner map and demo contract

Deliver:

- exact map of current FI parallel carriers, result schemas, and viewer/export
  consumers;
- decision on the canonical extension point for per-unit findings;
- frozen small fixture cohort and rule-profile vocabulary;
- incorporate the 2026-08-10 Pro review and record remaining owner decisions;
- freeze the demo's four status axes, closed structural status subset, and
  shared-row accessibility contract.

**Bank trigger:** one written owner map; no duplicate checker proposed.

**Stop trigger:** implementation requires a new general bilingual ontology or
public schema before the existing carriers are reconciled.

### Phase 1 — clean bilingual reader (first demo)

Deliver:

- ordinary translated text remains neutral;
- one shared scrolling grid with equal-height pair rows and explicit placeholders;
- separate left-state, right-state, pairing, and parallel-QA axes;
- exact-address and one-sided structural statuses with total counts;
- previous/next structural-issue controls and keyboard-focusable pair rows;
- clear `parallel QA not computed` wording until canonical checker rows exist;
  generated rows now use the first demo's set-based citation/number/date and
  context-typed symbol profile, with no warning for equal sets or reordered
  surfaces.

**Bank trigger:** a real generated FI/SV sample verifies both sides, keeps every
paired row start aligned under reflow, and navigates one-sided units without
word-diff markup or a false clean claim.

### Phase 2 — per-unit deterministic witness account

Extend the canonical parallel-text checker from whole paired text to exact
structural-unit subjects while retaining the current citation behavior.

Deliver:

- typed pair point, unit alignment reference, finding, residual, and account;
- citation-only default profile;
- total per-unit and pair accounting;
- corpus-measured fixture output;
- JSON/projection serializer with explicit maximum/excluded claims.

**Bank trigger:** a known disagreement and clean pair pass production-path tests;
ordinary prose produces no findings.

**Deletion trigger:** remove any temporary viewer-side or duplicate token parser
once the canonical exporter supplies the rows.

### Phase 3 — conservative checker export and viewer vertical slice

Deliver:

- versioned optional projection tables/sidecar;
- corpus exporter integration for paired expression groups;
- checked/unchecked summary/filter bar, typed finding badges, evidence drawer,
  and finding navigation layered onto the Phase-1 structural controls;
- selected-span-only marking;
- SQLite and production viewer smoke.
- an opt-in high-confidence invariant profile (statute references, decimals,
  integers, ISO/dotted dates, and formula/enumerator-context symbols), rendered
  as an unobtrusive row warning only when the canonical set comparison finds a
  one-sided token; matching sets and order/formatting changes are silent.

**Bank trigger:** one real bilingual sample opens from the generated manifest,
shows exact dates/roots, exposes a seeded/real citation finding, and retains
neutral text plus synchronized structural navigation.

### Phase 4 — calibrated numeric/date/unit expansion

Add one family at a time in this order:

1. ranges/inequalities with explicit boundary semantics;
2. currency and closed-registry units;
3. protected identifiers beyond the first context-typed symbol profile;
4. calibrated precision/false-positive reporting for standalone integers;
5. jurisdiction-specific date/number forms beyond ISO and dotted dates.

Each family needs corpus precision measurement, negative cases, rule/profile
versioning, and a deliberate default-enable decision.

**Stop trigger:** noise cannot be reduced without semantic translation guesses.

### Phase 5 — structural/table/reference enrichment

Consume typed PIT address accounts and surface-reference graphs for:

- structural universe/shape;
- split/merge/ambiguous alignments;
- list/table/annex/footnote shape;
- independently resolved reference-target-set parity.

Do not revive the legacy raw XML census as a second authority.

### Phase 6 — four-way history, lineage, and divergence

Deliver amendment-parity view, introduced-by/source lineage, divergence history,
and timeline warning markers from typed events and finding histories.

### Phase 7 — grammar-derived semantic findings

Only after both expressions have independent typed source-surface objects, add
definition/term concordance, then negation, modal force,
temporal/applicability, actor, and condition/exception comparisons. Candidate
clause alignment stays an optional overlay beneath typed structure and facts.
Keep all results evidence-only until a separate promotion/adjudication boundary
exists.

### Phase 8 — API and review overlays

Deliver release-pinned expression-group/finding/account queries and an optional
append-only reviewer disposition store. The viewer works identically from local
SQLite and HTTP projection sources.

### Phase 9 — multilingual generalization

Generalize pair selection over expression groups while retaining a two-pane
reader. Add jurisdiction-specific `InvariantSpec`/profile definitions for EU or
other corpora without changing the neutral core model.

## 17. What must not be built

- a permanent cross-language word/character diff;
- broad red/green highlighting of ordinary translated prose;
- a browser-only regex checker;
- a Finnish-wins or Swedish-wins resolution rule;
- one merged multilingual replay state or state root;
- address equality presented as semantic identity;
- length-ratio or word-count parity as a correctness rule;
- LLM/translation-model output inside deterministic replay or clean status;
- automatic source correction from a finding;
- a single “bilingual verified” badge hiding component failures;
- hidden suppression of noisy findings;
- a public schema frozen from synthetic fixtures alone.

## 18. Pro review disposition and remaining owner adjudications

The 2026-08-10 Pro review is incorporated as follows:

- adopted the four independent status axes;
- adopted the closed structural correspondence vocabulary;
- adopted candidate-only linter wording and explicit unchecked accounting;
- adopted bounded token lookup scopes for segmentation differences;
- adopted four-way amendment parity, lineage/history, terminology, semantic
  frames, and candidate clause alignment as ordered banked work;
- adopted the canonical-engine-artifact rule: the browser renders findings but
  does not own the checker.

The following public-schema/product forks remain for owner adjudication. The
defaults below are planning defaults, not published contracts.

1. **Public artifact boundary:** separate `parallel-expression-account` artifact
   vs versioned optional table family inside the multilingual viewer DB.
   Provisional default: canonical separate account, embedded viewer projection.
2. **Same-address alignment claim:** whether FI/SV same canonical address under a
   proved paired-work/PIT profile may be called “aligned” without an additional
   mapping witness. Provisional default: structural alignment only, never node
   identity or semantic correspondence.
3. **Token algebra by class:** exact set/multiset/order defaults, especially
   quantities and repeated legal references. Provisional default: citations set;
   quantities typed multiset/order; residual integers informational.
4. **Decimal/date ambiguity:** which locale conversions are safe enough for a
   default profile. Provisional default: ambiguous forms block that token fact.
5. **Uppercase/symbol scope:** whether standalone Unicode uppercase tokens are
   useful outside formula/enumerator/identifier contexts. Provisional default:
   only context-typed tokens warn.
6. **Severity vocabulary:** whether potentially material token mismatches should
   be `warning` or a more neutral `review_required`. Provisional default:
   `warning` with explicit candidate-only wording.
7. **Review overlay persistence:** local browser annotations, server-side store,
   or exported review packets only. Provisional default: exported packet first;
   persistent overlay later.
8. **Pair-point time semantics:** accepted event association vs exact shared
   checkpoint date vs artifact-coordinate fallback. Provisional default:
   preserve distinct policies, disable parallel QA for unresolved clocks, and
   never report a nearby checkpoint as a legal counterpart.
9. **Clean-profile public wording:** exact text of maximum and excluded claims.
   Provisional default: “no disagreement under named checks; semantic equivalence
   not computed.”
10. **Schema-freeze gate:** minimum real-corpus fixture, checker, migration, API,
    and browser evidence required before v1 publication.

11. **Default scrolling alternative:** whether an independent-pane mode is
    valuable after the shared-row grid ships. Planning default: defer until a
    real use case defeats the single-scroll layout.

Changes to a planning default must record rationale, affected phase/schema, and
migration impact.

## 19. Definition of done

The first complete release of this surface is done when:

- expression identities, source roots, dates, and independent verification are
  always visible and accurate;
- every displayed pair row has an explicit alignment/account disposition;
- the default checker is the canonical exported Python result, not JavaScript;
- enabled token/fact classes and unchecked classes are explicit;
- citations and the enabled numeric/date/unit families have measured,
  regression-pinned behavior;
- all findings carry exact spans, raw/canonical values, rule/profile ID,
  provenance, maximum claim, and residual links;
- panes stay neutral and structurally synchronized;
- unpaired, ambiguous, source-skew, and blocked states remain navigable;
- SQLite and API projections agree;
- corpus export is deterministic, parallel, memory-bounded, and cache-clean;
- browser accessibility and keyboard navigation pass;
- no finding or review disposition mutates legal state or silently mints a clean
  certificate;
- Pro/owner schema and claim-shape adjudications are incorporated.

Until those conditions hold, the mode remains a useful qualified review tool,
not a comprehensive bilingual equivalence checker.
