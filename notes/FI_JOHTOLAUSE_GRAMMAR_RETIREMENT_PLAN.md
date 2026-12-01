> **Status (2026-12-01):** EXECUTED / historical. Kind: retirement record (the §2.5 plan it discharged). The retirement landed in `a2c778a62` (2026-11-29, "Parse Finnish amendment clauses through the grammar and retain declined wording"): `johtolause/surface_parse.py`, `parser_facade._surface_parse`, the `SURFACE_PARSE` lane, the `legacy_reference_fallback` / `old_parser_forced` arms, the curated shadow gate and the `LAWVM_FI_NEW_PARSER` switch are gone. The plan below is kept as the record of why the retirement was allowed; the promotion criteria and target dates are the pre-retirement plan, not current state. References: AGENTS.md §2.5; `notes/REGEX_TO_GRAMMAR_MIGRATION.md`; `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md`; `notes/CONFORMANCE_CORPUS.md`.

# Finland Johtolause Grammar — Retirement Plan for `johtolause/surface_parse.py`

Status: historical record, executed 2026-11-29 (Outcome below). The §2.5
properties here are what the sanctioned lane had to hold while it existed; they
are not a description of the current parser, which has no shadow lane at all.

1. **No replay authority** — the shadow lane is observation-only until
   promoted. Held then: `src/lawvm/finland/parser_facade.py:ParserLane.GRAMMAR_SHADOW`
   routes the grammar parser only through the diff/curated-gate path; the
   production path (`parse_tokens_production`) consumes the grammar primary's
   typed `SurfaceClause` and only **falls back to `surface_parse.parse`** on
   `OutOfScope`, stamping `parser_lane="legacy_reference_fallback"` (and
   `parser_lane="old_parser_forced"` when the env override forces it). The
   grammar never silently authors replay; an OutOfScope decline carries no
   semantic payload of its own.
2. **Explicit parity criteria** — held then: `parser_facade.run_curated_shadow_gate`
   partitions the CONFORMANCE_CORPUS `CURATED_CASES` set into buckets
   `{zero_delta, declined, witness_span_normalized, delta, skipped}`;
   `tests/test_fi_parser_facade.py:test_curated_shadow_gate_no_structural_delta`
   pins `delta == 0` and `witness_span_normalized == 1` as the structural-parity
   gate the shadow lane must hold before promotion. The structural parity is
   also re-asserted through the downstream pipeline (resolve → lower → derive
   parsed ops) per `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md`
   "Downstream parity".
3. **Deletion plan for the recognizer it replaces** — THIS document. Closes
   the gap recorded in the iter2 regex review (M3 — "missing retirement plan
   for the recogniser a sanctioned shadow-lane replaces").

## The recognizer being retired

`src/lawvm/finland/johtolause/surface_parse.py::parse(tokens, jolloin_renumber_pairs)`
is the incumbent canonical surface parser. The frozen observable contract it
must reproduce is `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md`. The grammar
parser that supersedes it lives in `src/lawvm/finland/johtolause/grammar/`
(entry point `grammar.parser.parse`).

The shadow lane in `parser_facade.py::ParserFacade(lane=GRAMMAR_SHADOW)` exists
to prove parity of the grammar against the incumbent; promotion is gated by
the curated shadow gate and downstream tests, not by accumulator pressure.

## Outcome (2026-11-29, `a2c778a62`)

The fallback is gone. Before `a2c778a62`, production was grammar-primary by
default (`grammar_primary_enabled()` read `LAWVM_FI_NEW_PARSER`, default `1`),
and an `OutOfScope` decline reached `surface_parse.parse` with only a string
`ProductionParseResult.grammar_decline_reason` (property 1 above). What the code
does now:

* `parser_facade.parse_tokens_production(tokens, *, jolloin_renumber_pairs=None,
  source_text=None, ...)` calls `johtolause/grammar/parser.py::parse` and returns
  `ProductionParseResult(clause, decline)`.
* `ParserLaneId` is `Literal["grammar_owned", "grammar_declined"]`, and
  `parser_lane` is derived from `decline is None`. There is no
  `legacy_reference_fallback` arm, no `old_parser_forced` arm, no
  `ParserLane.SURFACE_PARSE`, no `parser_facade._surface_parse`, no
  `grammar_primary_enabled()` and no `LAWVM_FI_NEW_PARSER` switch.
* A decline carries a typed `GrammarDeclineEvidence`: reason, optional token
  index/category/text, a bounded `source_span` or `annotation_source_span`, and
  the `provisional_groups` recognized before the decline. It is evidence, never
  authority; the caller accounts the clause as a residual.
* `tests/test_fi_parser_facade.py` pins both lanes: a grammar-owned clause has no
  decline, and a declined clause yields an empty clause (`verb_groups == ()`,
  `consumed_count == 0`) plus the source witness.
* The curated shadow gate (`run_curated_shadow_gate` and its
  `witness_span_normalized` bucket) went with the lane, so promotion criterion 1
  below has no subject left. Criterion 2's decline-rate floor is no longer
  measured; declines are accounted per expression through
  `source_expression_denominator.SourceExpressionParserLane`
  (`GRAMMAR_OWNED | GRAMMAR_DECLINED`).
* `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` is now the compatibility
  appendix that step 4 below asked for.

## Promotion criterion (delete the fallback)

`johtolause/surface_parse.py` (and the `legacy_reference_fallback` /
`old_parser_forced` arms in `parser_facade.parse_tokens_production`) is
provisionally deletable when **all** of the following hold:

1. **Curated shadow gate is green** — `run_curated_shadow_gate` reports
   `delta == 0` and `witness_span_normalized` is stable (the existing
   structural-parity gate in `tests/test_fi_parser_facade.py`). The single
   known `witness_span_normalized` bucket represents a known replay-neutral
   class (per `compare_surface_models_structural`); additional entries require
   a classification before promotion.
2. **OutOfScope decline rate is at or below 0.5% on CONFORMANCE_CORPUS for
   two consecutive release lines.** Measured by routing the corpus through
   `parse_tokens_production` and counting `parser_lane ==
   "legacy_reference_fallback"`. Any non-zero rate MUST associate to an
   enumerated `grammar_decline_reason`; an undocumented decline reason blocks
   retirement (raise a typed `SurfaceParsingDiagnostic` on the grammar side
   and either add the production or keep the fallback for that family).
3. **No production-path observability relies on `surface_parse.parse`**: grep
   `src/lawvm/` for direct imports of `johtolause.surface_parse` (NOT through
   `parser_facade._surface_parse`) returns empty, and tests/fixtures that pin
   the incumbent's output are either deleted (after grammar parity lands) or
   explicitly relabeled as legacy-reference fixtures.
4. **No regression in the FI conformance corpus replay-vs-oracle suite** at
   the score that the grammar-primary path holds; the deletion is a
   no-op from the replay side by construction (the incumbent is not a replay
   authority; it is a parse authority), but the FI replay-vs-oracle gate is
   the standing guard that the grammar is producing source-faithful text
   that downstream replay consumes correctly.
5. **`FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` is re-shaped from a
   compatibility contract to a historical-contract appendix** (the
   post-retirement role of that doc — see below).

## Provisional target retirement date / milestone

Provisional: **post-v0.2 release line** (the line after the v0.1 public
release). The exact cut is gated on the promotion criterion above; if the
OutOfScope decline rate does not reach the floor, the retirement is deferred
to v0.3, and the deferred state is recorded here. The retirement is **not**
tied to a calendar date — it is tied to the corpus-measured decline rate.

Actual: retired 2026-11-29 in `a2c778a62`, inside the v0.1 line (`pyproject.toml`
version `0.1.0`), before the provisional window. The retirement did not go
through the gated route above: the module and its fallback arms were removed in
one change, with declines kept as typed evidence.

## Conditions under which `surface_parse.py` is deleted

When the promotion criterion holds, the retirement step is:

1. Remove `parser_facade._surface_parse`, `ParserLane.SURFACE_PARSE`, and the
   `legacy_reference_fallback` / `old_parser_forced` arms of
   `parse_tokens_production`. The production path becomes grammar-primary
   with no fallback; an `OutOfScope` decline becomes a typed
   `SurfaceParsingDiagnostic`/typed residual in line with §1.11/§1.12 (surface
   predicate routing into a typed parser owner; unparsed input is a
   registered typed residual, never a silent drop).
2. Delete `src/lawvm/finland/johtolause/surface_parse.py` AND its sole
   grammar shadow lane consumer plumbing (the `_surface_parse` indirection
   in `parser_facade.py`).
3. The `johtolause/grammar/parser.py` becomes the single canonical johtolause
   surface parser per §2.5 (one parser per family).
4. The `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` is rewritten as a
   "Historical Surface-Parser Contract Appendix" — preserved as the frozen
   observable contract the grammar parser was validated against, but marked
   HISTORICAL with the retirement SHA recorded.
5. `notes/REGEX_TO_GRAMMAR_MIGRATION.md` ranked-targets-8 ("Finland
   normalize.py fallback cluster → fold into `johtolause/surface_parse.py`")
   is also re-pointed: once `surface_parse.py` is deleted, the fold target
   becomes the grammar parser directly, and the migration cluster is
   closed.
6. Tests/fixtures that pinned the incumbent's behaviour are either deleted
   (when the grammar-parity fixture already covers the case) or migrated to
   a grammar-parity fixture. The `CONFORMANCE_CORPUS`'s `lawvm.finland.
   johtolause.test_peg_curated` legacy name (already reconciled to
   `curated_cases.py`) is reviewed for any remaining incumbent-only rites.

Status of these steps: 1-4 were carried out by `a2c778a62` (module, entry
arguments and fallback arms are gone; the contract is the appendix). Step 5's
re-pointing is done: `notes/REGEX_TO_GRAMMAR_MIGRATION.md` ranked targets 2 and 8
now name `johtolause/grammar/parser.py`. Its closing of the migration cluster is
not: the re-pointing moved no code, and
`_extract_root_replace_ops_from_body_fallback` and `parse_ops_title_fallback`
are still in `normalize.py`. Step 6's fixture sweep is not audited here.

## Anti-patterns that block retirement

The retirement MUST NOT proceed if any of the following is true, regardless
of the decline-rate metric:

* The grammar parser produces a `SurfaceClause` that diverges from the
  incumbent's on the **34 witness rule_ids** enumeration
  (`notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` §"The 34 witness
  rule_ids") — divergence here is silent evidence loss, not parity.
* The **150 statutes with a tail rule co-occurring with ≥10 ops** are not all
  green on the grammar-primary path — a rare-rule poisoning on a large clause
  is the worst failure class.
* The **784 0-op johtolauses** (legitimate zero-op shapes — archaic
  `Kumoten…`, `näin kuuluva`, statute-name-by-date targets) are not all
  reproduced as zero ops by the grammar — false compilation is worse than
  non-compilation.
* The grammar accepts an ambiguous shape that the incumbent rejected — silent
  acceptance of new shape is a **silent authority bleed**, not parity
  (AGENTS.md §0).

## Reference pointers

* **AGENTS.md §2.5** — the retirement-plan requirement this doc closes.
* **`notes/REGEX_TO_GRAMMAR_MIGRATION.md`** "Ranked Finland backlog" target 2
  ("`normalize.py` fallback cluster → the canonical johtolause grammar") —
  the cluster this retirement unblocks; the surface_parse.py deletion is the
  parallel track to the FI normalize fallback cluster fold.
* **`notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md`** — the frozen
  observable contract the grammar is validated against; post-retirement
  becomes the historical-contract appendix.
* **`notes/CONFORMANCE_CORPUS.md`** — the corpus the curated shadow gate
  draws from; the corpus the OutOfScope decline rate is measured against.
* **`src/lawvm/finland/parser_facade.py`** — the production path + shadow
  gate plumbing.
* **`tests/test_fi_parser_facade.py`** — the parity gate
  (`delta == 0`, `witness_span_normalized == 1`).