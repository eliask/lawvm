> **Status (2026-08-24):** Current. Kind: U.S.-local normative target plus
> descriptive implementation and corpus evidence. Authority: U.S. federal
> source-law/codification boundary under `AGENTS.md`,
> `notes/LAWVM_SEMANTIC_SPINE.md`, and
> `notes/CROSS_JURISDICTION_ARCHITECTURE.md`. Owner: U.S. federal frontend.
> Review base: `941023cf253ce923e7c1c4f66ef60713af5c8ddd`. Successor: none.

# Non-positive-law titles: underlying law and Code expression

This file answers the open question the jurisdiction profile poses: **can the
act-section → USC-address mapping for the 24 non-positive-law U.S. Code titles
be derived from govinfo-reachable data alone, without the geo-blocked OLRC
classification tables?**

Verdict (short): **Yes, for codified targets — at a near-complete rate.** The
govinfo PLAW USLM XML *already carries the OLRC editorial classification
pre-applied* in two reachable channels (an inline `N U.S.C. M` parenthetical and
a USLM structural `<ref>` href). The residual gap is **not** a missing-mapping
gap; it is amendments to **uncodified** law (appropriations acts, other Public
Laws by Stat. cite, note-only provisions) which have **no USC section** for any
table to map them to.

That verdict establishes evidence reachability, not legal-state identity or
mutation authority. Sections 1–7 describe the current resolver, measured
corpus, and compatibility replay route. Section 8 is the maintained target:
for a non-positive-law title, LawVM owns the underlying Act in source-law
coordinates and treats the source-to-Code association as a separately checked
editorial-expression relation. The current direct USC-target replay route is a
predecessor, not precedent for the target architecture.

---

## 1. The problem

27 USC titles are **positive law** (Title 11, 18, 28, 35, 38, 49, …): the title
*is* enacted text, so a Public Law cites the Code directly ("Section 362 of
title 11, United States Code") and the target address is read straight off the
prose/href (handled in `amendatory.py`).

The other 24 titles are **non-positive** (Title 15 Commerce, 26 Internal
Revenue, 42 Public Health, 7 Agriculture, 20 Education, …): the title is an OLRC
**editorial arrangement** of free-standing Acts. An amendment targets the
originating Act — "Section 5 of the Securities Act of 1933 is amended…" — and
the OLRC editorially **classifies** that act-section into a USC section
(`15 U.S.C. 77e`). The current compatibility replay route uses that relation to
land on a USC address. The target architecture instead replays the amendment
against the underlying Act and uses the relation only to build or compare a
Code-expression projection. The official OLRC classification tables are on
geo-blocked `uscode.house.gov`.

## 2. Data-reachability finding

The classification has **already been done** by GPO's USLM converter and is
embedded in the *already-acquired* govinfo PLAW USLM XML. Two channels carry it:

1. **Inline parenthetical.** The drafted target phrase carries the USC cite in
   parentheses: `Section 487(a)(24) of the Higher Education Act of 1965 (20
   U.S.C. 1094(a)(24)) is amended`. The parenthetical resolves the act-section
   directly to a USC address.

2. **USLM structural href.** The converter attaches a structural ref to the
   target citation: `<ref href="/us/usc/t20/s1094/a/24">20 U.S.C.
   1094(a)(24)</ref>`. The href is a USC address.

A **third** form is *not* a structural target: a `... note` ref
(`/us/usc/t7/s2011/note`, prose "7 USC 2011 note") or a `(N U.S.C. M note)`
parenthetical is an editorial cross-reference to an **uncodified** provision (a
Statutes-at-Large note), not a codified section. These are recognized and held
out, never mapped to a guessed section.

So evidence of the OLRC classification mapping for **codified** targets is reachable from
govinfo without the classification tables. The IRC (Title 26) special case:
amendments to "the Internal Revenue Code of 1986" usually carry no inline `(26
U.S.C. …)` paren and no `t26` href — because the act-section number *is* the USC
section number (Title 26 is the IRC verbatim). They still resolve, via the href
the converter emits, at near-100%.

## 3. Current resolver (`src/lawvm/us_federal/nonpositive.py`)

The predecessor `resolve_nonpositive_target(target_phrase, target_href,
raw_text)` →
`NonPositiveTargetWitness`. It consumes the same fields the amendatory lowering
already extracts and applies a no-guess policy:

| Channels present | Status | Rule id |
|---|---|---|
| paren + structural href, agree | `paren_href_agree` | `us_nonpositive_target_paren_href_agree` |
| paren + structural href, disagree | `href` (current compatibility landing; disagreement flagged) | `us_nonpositive_target_paren_href_disagree` |
| structural href only | `href` | `us_nonpositive_target_via_href` |
| inline parenthetical only | `paren` | `us_nonpositive_target_via_paren` |
| only a `note` cross-ref | `note_only` (unmapped) | `us_nonpositive_target_note_only` |
| neither | `unmapped` | `us_nonpositive_target_unmapped` |

The resolved `LegalAddress` uses the pinned USC convention shared with the
amendatory adapter (`("title", N) → ("section", M) → typed sub-segments`). The
single-letter roman-numeral ambiguity (IRC `(l)` is a subsection, not clause
"l") is disambiguated by nesting position. A `note`/`et seq.` cite is **never**
mapped to a codified section — the Prime Directive holds: unresolved targets are
typed findings, not guessed mappings.

`measure_nonpositive_resolve_rate(archive, title, congress_window)` scans the
real PLAW corpus and reports the resolved-vs-unmapped feasibility number.

## 4. Measured resolve-rate (govinfo-only, no classification tables)

Prototype title: **Title 15 (Commerce and Trade)**, with Title 26, 42, 20, 7 for
cross-confirmation. PLAW corpus: 113th–119th Congress (2013–2025), the acquired
govinfo bulkdata. Oracle for address validation: govinfo USCODE annual edition
**2023, Title 15** (`us://usc/2023/title15.htm`), keyless-acquired.

### 4a. Per-title denominator (units carrying a Title-N USC signal)

"Given a unit whose target touches Title N, can we place it on a USC address?"

| Title | Units | Resolved | Unmapped (note-only) | Resolve-rate |
|---|---:|---:|---:|---:|
| 15 Commerce | 534 | 517 | 17 | **96.8 %** |
| 26 Internal Revenue | 928 | 928 | 0 | **100.0 %** |
| 42 Public Health | 2533 | 2338 | 195 | **92.3 %** |
| 20 Education | 536 | 508 | 28 | **94.8 %** |
| 7 Agriculture | 878 | 846 | 32 | **96.4 %** |

Every unmapped unit in this denominator is a `note_only` target (an uncodified
provision), not a missing classification.

### 4b. All-act-named denominator (every "Section X of the <Act>" target)

The honest broad denominator — every act-named amendment unit, including those
that carry no USC signal at all (which 4a's per-title view cannot see):

- **7184** act-named non-positive amendment units (113th–119th)
- **5590 resolved → 77.8 %** govinfo-only
- **1594 unmapped**, broken down as:
  - other Public Law / Stat. cite targets: 64
  - appropriations-act targets: 64
  - note-only (uncodified): 28
  - "other": 1438 — **all** of which are nested sub-units (`"(1) in subsection
    (a)— (A) by striking…"`) whose own phrase names no act and whose **parent
    section's target is itself uncodified** (appropriations / note / cross-act).
    **Zero** are act-named amendments to a codified section that the converter
    failed to classify.

### 4c. Oracle cross-check (correctness, not just resolvability)

Of the resolved Title-15 targets, **485 / 524 (92.6 %)** land on a section that
actually exists in the 2023 Title-15 oracle. The 39 misses are explained, not
errors: en-dash vs normalized section labels (`278g–2`), repealed/renumbered
sections, and sections enacted after the 2023 edition. The resolver produces
**correct, oracle-checkable** USC addresses from govinfo-only data.

## 5. Honest verdict and residual gap

- **Feasibility:** govinfo-only non-positive replay is **feasible for codified
  targets at a near-complete rate** (per-title 92–100 %; 100 % for the IRC). The
  OLRC act→USC classification for codified sections is *already pre-applied* in
  the govinfo PLAW USLM and needs no classification table.

- **The measured residual is not primarily a classification-table gap.** The ~22 % of
  act-named units that do not resolve target **uncodified** law — appropriations
  acts, other Public Laws cited by Stat. page, and provisions that live only as
  Statutes-at-Large notes — or are nested sub-instructions of such uncodified
  parents. These have **no USC section**; the OLRC classification table would
  not map them either, because there is nothing in the Code to map to. They are
  emitted as `us_nonpositive_target_note_only` /
  `us_nonpositive_target_unmapped` typed findings, never guessed. `note_only`
  is affirmative Code-note evidence. `unmapped` alone is not proof that the
  source provision is uncodified; the maintained relation owner must retain it
  as withheld or unavailable unless a complete negative classification proof
  establishes positive uncodified status.

- **Is a one-time classification-table acquisition (via a US network path)
  required?** **No, for the act→USC *target* mapping.** The govinfo PLAW USLM
  converter has done that work. A classification table would still add value as
  an **independent coverage denominator** (the OLRC's own count of how many
  section-level operations each Public Law contained — the witness denominator
  in `SOURCE_STRATEGY.md` §9), to cross-check that the converter's hrefs are
  complete and to catch any silent drop. That remains an optional acquisition,
  not a blocker for replay of codified non-positive amendments.

## 6. Current predecessor integration into lowering and dry-run

The resolver is now **wired into `amendatory._resolve_target`** (it was a
standalone feasibility surface before). When the unit's OWN absolute prose / href
lands on a non-positive title, target resolution is routed through
`resolve_nonpositive_target(target_phrase, target_href)`:

- a codified target (paren+href agree / href / paren) returns the USC address with
  a `nonpositive_<status>` resolution status, and the existing amendatory payload
  lowering + section-level materialization apply unchanged (no forked kernel);
- a **`note`-only / unmapped** non-positive target resolves to `unresolved` — the
  uncodified Statutes-at-Large note is **held out at the lowering boundary**, never
  guessed onto a codified section (Prime Directive). It becomes the honest
  `missing_source` / target-unresolved residual, not a false claim;
- the **IRC single-letter subsection** (`(l)`) is typed by nesting position
  (`subsection`), not as a roman-numeral clause, fixing the sub-section address
  the section-level surface threads.

Two guardrails preserve the Prime Directive:

- **No raw-text paren fallback.** Only the unit's own `target_phrase` and
  `target_href` are consulted. The resolver's `raw_text` parenthetical fallback is
  *not* used here, because a stray `(N U.S.C. M)` cross-citation in the
  instruction BODY (e.g. an instruction about "Chapter 1 of title 23" that
  mentions `(42 U.S.C. 4332)` in passing) would otherwise hijack the target onto
  the wrong section. Measured: the raw-text fallback would "resolve" 30 extra T42
  units in one window — all hijacks onto cross-referenced sections; the
  phrase-only paren adds **zero** legitimate resolutions, so it is excluded.
- **Inherited / relative-prose targets are untouched.** A leaf unit that carries
  no own ref and inherits its parent instruction's already-resolved address keeps
  the positive-law inheritance path; the non-positive route fires only on the
  unit's own direct target.

### 6a. Bench effect (witness-anchored dry-run, no regression)

Measured over the committed corpus (`python -m lawvm.us_federal.bench`),
before → after the integration:

- aggregate agreements **432 → 433** (+1; a new exact, hand-verified non-positive
  agreement at **§42:4016**, two composed `September 30, 2021→2022` / `2022→2023`
  strike-and-inserts from PL 117-103 + PL 117-328);
- `lawvm_wrong` **2623 → 2592** (−31): the note-only holdout demotes ~31 previously
  mis-resolved non-positive claims off the false-claim partition;
- `missing_source` **5814 → 5816** (+2): the held-out uncodified targets surface as
  the honest source-footing gap instead of a wrong claim;
- **every positive-law title window is byte-identical** in the agreement column
  (T10/T18/T28/T31/T35/T38/T49 unchanged) — the route fires only on non-positive
  titles, by construction.

What still **stays an uncodified finding** (correctly, never forced): note-only
targets (`/us/usc/tN/sM/note`), `(N U.S.C. M note)` / `et seq.` parentheticals,
appropriations-act and other-Public-Law-by-Stat.-cite targets, and nested
sub-instructions of such uncodified parents. These have no USC section for any
table to map them to.

This route is retained for measurement and compatibility while the target in
§8 is qualified. Its successful USC mutation does not prove that a
classification relation is enacted target identity. Cutover must route a real
maintained consumer through checked underlying-Act state plus Code-expression
projection and delete that consumer's direct classification-to-mutation path.

## 7. Scope, limits, and what this does NOT claim

- The per-title resolve-rate (§4) is a **reachability** measure over the PLAW
  amendment-instruction surface; it is not a replay-agreement claim. End-state
  replay still depends on a non-positive USC oracle edition and the same
  effective-date / compare-shape hazards the positive-law path faces.
- The 2023 Title-15 oracle edition was acquired keyless from govinfo to validate
  address correctness; a full non-positive replay would acquire a straddling
  edition window per title (still keyless, still reachable).
- Tests use small committed synthetic PLAW fixtures with no network.

## 8. Maintained source-law and Code-expression contract

### 8.1 Permanent distinctions and legal regimes

```text
Public Law source provision
  != underlying-Act legal provision
  != U.S. Code section or note
  != U.S. Code expression at one release

positive-law codification
  != non-positive-law editorial classification
  != Code-note association
  != proved uncodified source law
  != unmapped or unavailable classification

text equality
  != legal identity
  != semantic equivalence
  != codification relation

relation evidence
  != relation value
  != independent check
  != planned use
  != structural mutation authority
```

The U.S. frontend therefore has four explicit regimes:

1. a positive-law Code title whose enacted legal state is owned in Code-title
   coordinates;
2. a non-positive-law title whose enacted legal state is owned in
   underlying-Act coordinates;
3. an editorial Code-expression projection derived from underlying law plus
   checked codification/classification relations; and
4. an unresolved regime that withholds the affected relation or projection
   without inventing either a Code target or uncodified status.

Materialization must name which proposition it requests. A source-law PIT
query may not silently return a Code projection when source-law state is
unavailable.

### 8.2 Owned relation proposition and outcomes

For one exact source-law provision, exact classification checkpoint, and named
relation policy, the U.S. owner computes one complete candidate universe and
one of these nominal outcomes:

```text
positive-law Code expression established
editorial classification established
Code-note association established
positive uncodified status established
not applicable
withheld
unavailable
contradicted
```

Every parenthetical, structural href, Table III row, named-Act join, Code-note
candidate, duplicate, and disagreement in the declared universe reaches one
terminal. No universal source order or “href wins” rule exists. A profile may
select a source only for its exact evidentiary role; disagreement remains in
the account. An empty or `unmapped` candidate set yields withheld or
unavailable unless the declared source population is complete enough to prove
positive uncodified status.

The relation value binds the exact source-law subject, exact Code-expression
subject where present, relation kind, legal interval or honest checkpoint
scope, and its own intrinsic identity/root. It excludes source artifact bytes,
candidate evidence, producer, checker, Code-release payload, and permission
booleans. The complete decision/account root remains distinct from the
established relation root.

### 8.3 Source state, relation history, and projection

For a non-positive-law family the legal path is:

```text
checked Public Law source program
  -> planned and bound underlying-Act operation
  -> checked underlying-Act transition and history
  -> checked active codification-relation population
  -> U.S. Code expression projection
```

The forbidden predecessor interpretation is:

```text
Public Law amendment
  -> infer USC address from editorial classification
  -> mutate USC tree as though the Code coordinate were enacted target identity
```

A pure editorial classification is neither a structural `MOVE` nor a benign
tree no-write. It does not enter the structural transition kernel. Opening,
closing, and reclassification are relation occurrences with their own history
and total contribution disposition; reclassification is not provision
lineage. They may later be indexed by the sole history owner through a distinct
producer family, but never as reminted operations, fake `ProvisionVersion`
writes, or a post-freeze splice.

The Code projection is a separate total computation over exact underlying-law
state, the checked active relation population, and a named projection profile.
It accounts for expressed Code sections, Code notes, positively uncodified
source population, withheld relations, unavailable inputs, contradictions,
and unused eligible relations. A USC rendering or agreement score may check
that projection; it cannot become the source of underlying-law state.

### 8.4 Current carriers and migration disposition

| Current surface | Disposition |
| --- | --- |
| `NonPositiveTargetWitness` | Retain as typed classification evidence; remove selected-family mutation authority. |
| `resolve_nonpositive_target` | Candidate producer/predecessor resolver; no universal relation selector. |
| `USUnderlyingActCoordinate` / `USUnderlyingActReplay` | Retain as the current evidence/account nucleus; qualify against a real underlying-Act state consumer before strengthening. |
| `USCodificationRelation` / ledger | Observation/evidence predecessor; replace one selected consumer with a nominal complete relation computation and independent check. |
| `projection_only` and fixed-false authorization reports | Reporting only; delete selected-family control flow when the checked relation serves its named consumer. |
| `amendatory._resolve_target` direct classification-to-USC route | Compatibility path; delete family by family after underlying-Act replay plus Code projection qualifies. |
| USC annual/release text | Projection input and oracle; never underlying-law mutation authority. |
| Table III, parenthetical, href, and note witnesses | Candidate evidence under an exact policy/checkpoint; never identity by themselves. |

### 8.5 Qualification, checking, and deletion sequence

First, census the current producers, consumers, candidate sources, relation
constructors, target-resolution uses, projection uses, and all branches that
read `projection_only` or fixed-false authorization reports. Select three real
witnesses: one exact one-to-one non-positive-law classification, one Code-note
or proved-uncodified case, and one disagreement, ambiguity, or unavailable
mapping. This census adds no semantic type or serving path.

Then qualify one exact one-to-one editorial family observation-only. Its
candidate-universe checker independently enumerates the declared source
population; its relation checker independently reconstructs subject, kind,
scope, terminals, and roots without invoking the production selector. Input
order and hash seed cannot affect the relation. A second eligible Code target
withholds establishment. An ineligible candidate changes the account but not
the established value. `note_only` cannot become a structural section target,
and `unmapped` cannot become uncodified status.

Only after selecting a real maintained consumer may the family cut over:

1. route the consumer through checked underlying-Act state and checked
   relation;
2. build its Code expression as a one-way projection;
3. preserve a compatibility projection only for another named consumer; and
4. delete the migrated direct relation-selection and USC-mutation branches,
   control booleans, and predecessor-shape-only tests in the same wave.

No public schema, persistence contract, timeline mutation, or Core relation
registry is introduced by this programme.

### 8.6 Cross-frontend falsifier and promotion boundary

The first portability probe is one UK relation between an exact enactment or
legal source subject and an official revised-text expression. A later UK
non-textual modification is a different normative-relation proposition and
must not be forced into the codification type merely because both form graphs.

Promote a shared primitive only if the U.S. and UK implementations prove the
same source/target distinction, candidate and terminal algebra, relation
identity law, checker boundary, and prohibition on projection backflow. Shared
field names or two imports of a U.S. carrier are not evidence of portability.

The decisive falsifier for the source-state/projection split would be a real
maintained non-positive-law family where the operative subject cannot be
represented in underlying-Act coordinates, the Code classification itself is
legally constitutive for that exact proposition, and a source-grounded relation
cannot distinguish it from ordinary editorial classification. That requires a
narrower nominal U.S. regime; it does not justify treating every Code placement
as legal mutation.
