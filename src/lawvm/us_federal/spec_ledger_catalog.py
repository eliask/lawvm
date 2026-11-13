"""U.S. federal believed_spec catalog — the discovered-spec hypotheses, one per rule.

Standalone, import-light sibling of ``spec_ledger.py``'s ``_FI_RULE_SPECS`` and of
``spec_ledger_uk_catalog`` / ``spec_ledger_ee_catalog``. The US adapter
(``lawvm.us_federal.spec_ledger_adapter``) guard-imports ``_US_RULE_SPECS`` from
here; nothing in this module imports the us_federal frontend, so it carries no heavy
deps and stays conflict-free with parallel edits under ``src/lawvm/us_federal/``.

Voice and contract (see ``spec_ledger.py`` and ):
each entry is a one-line, falsifiable hypothesis about the *legal-amendment semantics*
(or the source-import / source-parse / coverage discipline) the witness rule encodes —
the believed spec the compiler is testing against the witness. The US witness is the
published USC after-edition (the dry-run oracle): an AGREES firing corroborates the
hypothesis, a residual contradicts it.

The US rule vocabulary splits into families:

* **amendatory lowering** (``us_amend_*``): the kernel's hypothesis about what a
  classified amendatory instruction does to the target section text. These are the
  rules the dry-run oracle most directly corroborates/contradicts.
* **amendatory findings** (``us_amendatory_*``): an instruction the kernel could not
  lower / could not resolve / does not target the US Code — a coverage frontier, not
  a materialization.
* **dry-run outcome rules** (``us_dry_run_*``): the per-section agreement/residual
  classifier — the AGREES rule is the corroborating witness, each residual rule is a
  named contradiction with a side-of-the-gap disposition.
* **sunset / temporal** (``us_sunset_*``): the F2 reclassification of an otherwise
  missing-source change as a temporary-provision reversion.
* **source import / parse** (``us_plaw_import_*`` / ``us_statute_import_*`` /
  ``us_usc_import_*`` / ``us_usc_*``): import-time and source-tree-parse hygiene findings
  (these fire during
  ingestion / parsing, not during dry-run, but are cataloged so a fired id is never a
  silent blind spot).
* **non-positive-law mapping** (``us_nonpositive_*``): the address-resolution
  hypotheses for amendments that target a non-positive-law title via Statutes-at-Large.
* **effect scan** (``us_effect_scan_*``): the candidate-derivation gate.
* **bench window** (``us_bench_window_*``): typed skips that keep an empty/missing
  window from masquerading as a zero evaluation.

Coverage is anti-drift-guarded by
``tests/test_jurisdiction_starter_us_federal_spec_ledger.py``: every statically
discoverable ``us_…`` witness rule_id literal under ``src/lawvm/us_federal/`` must have
a non-empty entry here, and every key here must map to a real literal (no dead
entries). The ``us_…`` literals that are NOT believed-spec witness rule ids are the
documented exclusions (``US_NON_RULE_LITERALS``):

* ``us_federal`` — the jurisdiction name / a provenance-tag token, not a rule id;
* ``us_federal_plaw_inventory`` — the inventory report ``kind`` tag;
* ``us_amendatory`` — a provenance tag on every lowered op (``provenance_tags``), not a
  witness rule id;
* ``us_dry_run_section_changed_set`` / ``us_dry_run_section_text`` — agreement-surface
  *identity* constants (the ``agreement_surface`` field value), not per-rule firings;
* ``us_dry_run_changed_section_set_matches_oracle`` /
  ``us_dry_run_changed_section_set_diverges_from_oracle`` — the whole-window
  mutation-boundary-proof outcome id (one per window, not a per-section ledger firing);
* ``us_dry_run_title`` — the constant prefix of an f-string ``proof_id`` /
  ``operation_id`` (``f"us_dry_run_title{title}_window"``), not a rule id.
* US apply/order/profile helper names such as ``us_apply_profile`` and
  ``us_ordering_profile`` — exported functions/profile labels, not ledger firings;
  likewise ``us_parse_label`` — the ``__all__`` export naming ``US_LABEL_ALGEBRA``'s
  parse op (#186 LabelAlgebra), not a witness rule id (mirrors EE ``ee_parse_label``).

(The f-string fragments that carry a ``:`` — e.g. ``us_dry_run:title`` — are excluded by
the discovery's ``:``-fragment filter, not enumerated here.)
"""
# witness rule ids (see the module docstring). The coverage test excludes these from the
# denominator and asserts they never appear as catalog keys.
US_NON_RULE_LITERALS: frozenset[str] = frozenset(
    {
        "us_federal",
        "us_federal_plaw_inventory",
        "us_amendatory",
        # Provenance tag for a target whose title was supplied from the Act section's
        # govinfo/OLRC classification refs (including sidenote refs). It is not a
        # separate witness rule id.
        "us_amend_target_title_from_section_classification",
        # Classifier id for the compile_classifier_regex call (AGENTS.md §2.4 telemetry).
        # Not a witness rule id.
        "us_amendatory_each_place",
        "us_amendatory_is_repealed_prose",
        "us_dry_run_section_changed_set",
        "us_dry_run_section_text",
        "us_dry_run_changed_section_set_matches_oracle",
        "us_dry_run_changed_section_set_diverges_from_oracle",
        "us_dry_run_title",
        "us_apply_profile",
        # __all__ function-name export in label_algebra.py (#186 LabelAlgebra) — the
        # public US label parse function (US_LABEL_ALGEBRA's parse op), NOT a witness
        # rule_id. Mirrors EE's ee_parse_label exclusion.
        "us_parse_label",
        # Dynamic atomic-group id PREFIX minted per compound instruction
        # (``f"us_compound_{instruction_id}"`` in amendatory._us_compound_group_id).
        # It is a per-instruction group key, not a witness rule_id. Mirrors EE's
        # ``ee_snap_`` dynamic op-id prefix exclusion.
        "us_compound_",
        "us_char_span_boundary_audit",
        "us_coverage_claim_for_op",
        "us_ordering_profile",
        "us_public_law_authorization_rule_id",
        "us_raw_source_ctx",
        "us_same_moment_effective_date",
        "us_temporal_key",
    }
)

# Confidence tiers (mirror the NZ catalog's): ``certain`` = a direct, exactness-gated
# structural fact; ``heuristic`` = a believed editorial/lowering convention the oracle
# could legitimately render differently.
US_CONFIDENCE_CERTAIN = "certain"
US_CONFIDENCE_HEURISTIC = "heuristic"

# rule_id -> believed_spec prose. Each value is a falsifiable one-line claim.
_US_RULE_SPECS: dict[str, str] = {
    # --- Amendatory lowering: the materialization hypotheses --------------------------
    "us_amend_strike_insert": (
        "A 'strike <old> and insert <new>' instruction replaces the first (or every, "
        "for 'each place it appears') occurrence of the quoted old text with the new "
        "text in the target section; a quoted block payload replaces the whole struck "
        "unit."
    ),
    "us_amend_strike_insert_unquoted_reference": (
        "A strike/insert with one quoted OLD operand and a bare NEW section reference "
        "is admitted only when the extracted quote, bounded citation grammar, and "
        "resolved text target agree; other unquoted replacements remain residuals."
    ),
    "us_amend_strike_insert_unquoted_section_list": (
        "A strike/insert with a source-quoted OLD section list and one typed NEW "
        "section-list operand is admitted only when both lists parse, have equal "
        "cardinality, and the resolved text target is exact; malformed lists remain "
        "residuals."
    ),
    "us_amend_strike_insert_contextual_anchor": (
        "A 'strike <old> after/before <context> and insert <new>' instruction "
        "replaces the quoted old token at the explicitly quoted context boundary; "
        "the context remains in the selector and replacement so a repeated old token "
        "elsewhere in the target cannot be hijacked by a generic first-occurrence "
        "replacement."
    ),
    "us_amend_strike_contextual_anchor": (
        "A pure 'strike <old> before/after <context>' instruction replaces only the "
        "quoted old token at the explicitly quoted context boundary; the selector "
        "carries the adjacent context and the replacement retains that context, so "
        "unrelated occurrences of the old token remain unchanged."
    ),
    "us_amendatory_contextual_strike_unparsed": (
        "A pure contextual strike whose bounded surface operands do not match the "
        "two extraction-owned quoted operands remains a typed strict-rejectable "
        "finding instead of falling through to a generic token strike."
    ),
    "us_amendatory_strike_quoted_at_end_subunit_unparsed": (
        "A quoted terminal strike that names a structural child but whose extracted "
        "operand or resolved parent scope does not prove that child remains a typed "
        "strict-rejectable finding instead of deleting on the enclosing node."
    ),
    "us_amend_reconstituted_target_label": (
        "A structural strike-and-insert payload that omits the repeated label of the "
        "target provision (common in SBRA redesignations) has the target's canonical "
        "token prepended by LawVM during lowering so the replacement is a complete "
        "structural unit."
    ),
    "us_amend_to_read_typed_child_scope": (
        "When an amend-to-read chapeau names Paragraph (N) under a subsection but "
        "its USC reference stops at that subsection, a single matching typed "
        "quotedContent paragraph child refines the operation target to paragraph N; "
        "unmatched surface labels remain unresolved."
    ),
    "us_amend_strike_insert_tail": (
        "An open-ended 'striking <anchor> and all that follows and inserting <text>' "
        "instruction deletes from the anchor through the end of the target node and "
        "inserts the supplied replacement text.  The inverted wording "
        "'striking all that follows <anchor> and inserting <text>' preserves the "
        "source-owned anchor and replaces only its tail."
    ),
    "us_amend_strike_insert_tail_punctuation_word": (
        "An open-ended tail strike whose replacement is a mapped punctuation word "
        "('a period', 'a semicolon', 'a comma', or 'a colon') deletes from the "
        "single extracted quoted anchor through the end of the resolved target "
        "node and inserts that punctuation character; malformed or compound "
        "punctuation clauses remain typed residuals."
    ),
    "us_amend_strike_insert_through_tail": (
        "A bounded 'striking <anchor> and all that follows through <end> [and inserting "
        "<text>]' instruction deletes the inclusive span [<anchor>..<end>] from the "
        "target node (the right-side text after <end> survives) and inserts the supplied "
        "replacement text (empty for the pure-strike form). The end anchor is carried on "
        "TextSelector.end_match_text; the materializer refuses when either anchor is "
        "absent or out of order in the running node text."
    ),
    "us_amend_strike_insert_through_tail_payload": (
        "A bounded through-tail strike whose old/end bounds are two extracted quotedText "
        "operands and whose replacement is a quotedContent block deletes only the "
        "inclusive bounded span and replaces it with that typed payload; missing bounds "
        "remain a residual rather than widening to an open-ended delete."
    ),
    "us_amend_strike_insert_through_tail_end_punctuation": (
        "A bounded tail strike whose source names the terminal period/semicolon/comma/"
        "colon at the end lowers to a typed rightmost punctuation endpoint plus the "
        "single quotedContent replacement; non-terminal or malformed endpoints remain "
        "a residual rather than widening to an open-ended delete."
    ),
    "us_amend_strike_insert_through_structural_end": (
        "A bounded strike-and-insert whose right edge is the typed end of a named "
        "structural child deletes only through that child boundary and carries the "
        "replacement as a typed payload; an absent or ambiguous child remains held out."
    ),
    "us_amend_strike_insert_through_structural_end_multi_child": (
        "A structural-end replacement payload may carry a source-owned contiguous "
        "numeric direct-child prefix beginning at the named endpoint. The dry-run "
        "keeps the parent span authoritative while duplicate labels are transient "
        "and defers child indexing until a following typed operation restores unique "
        "labels; gapped or mixed payload children remain held out."
    ),
    "us_amend_strike_redesignate_compound": (
        "A compound strike-and-redesignate instruction lowers the independently "
        "parsed strike members before the paired redesignations, preserving source "
        "order and retaining a typed finding when either family is not safely lowerable."
    ),
    "us_amend_insert_after_quoted_content": (
        "An insert-after phrase with one extracted quotedText anchor and a quotedContent "
        "replacement lowers to a bounded TEXT_PATCH only when the surface anchor "
        "matches that typed operand; an anchor mismatch remains a residual rather than "
        "granting raw-text capture replay authority."
    ),
    "us_amend_insert_before_quoted_content": (
        "An insert-before phrase with one extracted quotedText anchor and a quotedContent "
        "replacement lowers to a bounded TEXT_PATCH only when the typed anchor is "
        "proven; an absent or mismatched anchor remains a residual."
    ),
    "us_amend_strike_insert_end_punctuation": (
        "A 'striking the period/semicolon/comma at the end and inserting <punct>' "
        "instruction replaces the terminal punctuation of the target node with the "
        "inserted punctuation character rather than doing a first-occurrence string "
        "replace."
    ),
    "us_amend_strike_duplicate_punctuation": (
        "A 'striking the comma that immediately follows another comma' instruction "
        "replaces the explicitly identified repeated punctuation pair (`,,`) with "
        "one punctuation mark inside the resolved target node; unequal punctuation "
        "words and compound tails stay out of this lowering family."
    ),
    "us_amend_strike_second_period_at_end": (
        "A 'striking the second period at the end' instruction replaces the typed "
        "terminal duplicate-period pair (`..`) with one period inside the resolved "
        "target node; compound tails and non-terminal source shapes stay out of "
        "this lowering family."
    ),
    "us_amend_strike_punct_after_dash": (
        "A 'striking the period after the dash' instruction replaces the exact U.S. "
        "Code em-dash/full-stop pair (`—.`) with the em dash (`—`) in the resolved "
        "target node; compound tails stay out of this lowering family."
    ),
    "us_amendatory_strike_duplicate_punctuation_unrecognized": (
        "A duplicate-punctuation strike that reaches lowering without two equal, "
        "mapped punctuation operands is retained as a typed parser residual rather "
        "than emitting a guessed text patch."
    ),
    "us_amendatory_strike_second_period_at_end_unrecognized": (
        "A terminal second-period strike that reaches lowering without a complete "
        "source-owned suffix is retained as a typed parser residual rather than "
        "emitting a guessed duplicate-period patch."
    ),
    "us_amendatory_strike_punct_after_dash_unrecognized": (
        "A period-after-dash strike that reaches lowering without a complete, "
        "source-owned terminal clause is retained as a typed parser residual rather "
        "than emitting a guessed punctuation patch."
    ),
    "us_amend_strike_insert_punctuation_word": (
        "A 'striking <old> and inserting a semicolon/comma/period' instruction maps "
        "the prose punctuation word to its character and replaces the first (or each) "
        "occurrence of the quoted old text with that character in the target node."
    ),
    "us_amend_text_replace_each_place": (
        "A strike-and-insert whose enacted text says 'each place it appears' is an "
        "all-occurrence replacement (TextSelector.occurrence=-1), not a single-occurrence "
        "replace. The phrase is recognized by a named compile_classifier_regex (AGENTS.md "
        "§1.11/§2.4), not a raw substring check."
    ),
    "us_amend_text_replace_explicit_occurrence": (
        "An amendatory clause that names an explicit occurrence (for example, "
        "the second occurrence) carries that ordinal into TextSelector rather than "
        "letting replay choose a Python-order match."
    ),
    "us_amend_relative_plural_section_target": (
        "A plural relative section head is expanded only over its explicitly "
        "enumerated source sections, preserving one typed target and operation per "
        "member instead of broadening to a live-tree container."
    ),
    "us_amend_insert_end_punctuation": (
        "An 'inserting <text> before/after the period/semicolon/comma at the end' "
        "instruction replaces the terminal punctuation of the target node with the "
        "inserted text."
    ),
    "us_amend_insert_end_punctuation_structural": (
        "A source-order 'inserting before the period/semicolon/comma at the end "
        "the following' instruction emits a terminal TEXT_REPLACE only when a "
        "typed quotedContent payload exposes labelled structural children; nested "
        "payload markers are normalized as transport wrappers, while missing or "
        "untyped operands remain a residual."
    ),
    "us_amend_strike": (
        "A 'strike <text>' instruction deletes the first (or every, for 'each place') "
        "occurrence of the quoted text from the target section."
    ),
    "us_amend_strike_quoted_at_end": (
        "A 'striking <text> at the end' instruction deletes the rightmost occurrence "
        "of the quoted text from the target node, rather than the first matching "
        "token in the node body."
    ),
    "us_amend_strike_quoted_at_end_subunit": (
        "A 'striking <text> at the end of <paragraph/subunit> (label)' instruction "
        "requires one extraction-owned quoted operand and an exact typed child "
        "target; it deletes only the rightmost occurrence inside that child, not a "
        "later matching token in the enclosing parent."
    ),
    "us_amend_insert_after_anchor": (
        "An 'insert <new> after <anchor>' instruction places the new text immediately "
        "after the quoted anchor text in the target section."
    ),
    "us_amend_insert_after_unquoted_anchor": (
        "A narrow 'insert after <lexical anchor> the following <quoted text>' "
        "instruction admits one source-captured single-word anchor and one exact "
        "quoted replacement on a resolved USC section/subunit; compound or "
        "mismatched forms remain typed residuals."
    ),
    "us_amend_insert_before_unquoted_item_anchor": (
        "A narrow 'insert before the item relating to <description> the following "
        "new item' instruction admits one bounded source-captured list-item anchor "
        "and one exact quoted replacement on a resolved USC section/subunit; "
        "compound or mismatched forms remain typed residuals."
    ),
    "us_amend_insert_after_unquoted_item_anchor": (
        "A narrow 'insert after the item relating to <description> the following' "
        "instruction admits one bounded source-captured list-item anchor and one "
        "exact typed quotedContent replacement on a resolved USC section/subunit; "
        "compound or mismatched forms remain typed residuals."
    ),
    "us_amend_strike_unquoted_item_anchor": (
        "A pure 'strike the item relating to <description>' instruction admits "
        "one terminal-bounded source-captured list-item anchor on a resolved USC "
        "section/subunit and deletes only that item text plus its punctuation; "
        "compound, quoted, and editorial-table forms remain typed residuals."
    ),
    "us_amend_item_relating_determiner_normalized": (
        "The drafting determiner in 'item relating to the X' is not part of the "
        "codified statutory-list description; unquoted item patches strip only "
        "that leading determiner and carry the normalization as provenance."
    ),
    "us_amend_insert_after_quoted_item_anchor": (
        "A narrow 'insert after the item relating to OLD the following new item' "
        "form admits one exact typed quoted anchor and one childless quotedContent "
        "replacement on a resolved USC section/subunit; editorial table forms, "
        "compound tails, and mismatches remain typed residuals."
    ),
    "us_amend_insert_after_quoted_anchor": (
        "A narrow 'inserting NEW after OLD' form with one typed quotedText NEW "
        "operand and one plain quoted OLD anchor emits an after-phrase patch only "
        "when the captures, typed payload, target scope, and compound suffix agree; "
        "mismatches remain the typed insert residual."
    ),
    "us_amend_strike_insert_structural_unit_list_partial_payload": (
        "A strike-and-insert structural list may carry a typed payload for only "
        "a source-ordered subset of the struck labels; those members become "
        "REPLACEs and the remaining named siblings become REPEALs in one atomic "
        "group, while extra or out-of-order payload labels remain residuals."
    ),
    "us_amend_strike_insert_structural_unit_range_partial_payload": (
        "A strike-and-insert structural range may carry a typed payload for only "
        "a source-ordered subset of the struck labels; those members become "
        "REPLACEs and the remaining named range members become REPEALs in one "
        "atomic group, while extra or out-of-order payload labels remain residuals."
    ),
    "us_amend_strike_insert_tail_subsection_end_payload": (
        "A tail strike whose source endpoint is the end of the exact resolved "
        "subsection admits one quoted OLD anchor plus one typed quotedContent "
        "replacement through the existing tail materializer; child targets and "
        "compound action tails remain residuals."
    ),
    "us_amend_strike_insert_tail_subsection_end_quoted": (
        "A tail strike whose source endpoint is the end of the exact resolved "
        "subsection admits one quoted OLD anchor plus one quoted NEW replacement "
        "through the existing tail materializer; payload-channel mixing, child "
        "targets, and compound action tails remain residuals."
    ),
    "us_amend_insert_before_anchor": (
        "An 'insert <new> before <anchor>' instruction places the new text immediately "
        "before the quoted anchor text in the target section."
    ),
    "us_amend_strike_punct_after_quoted": (
        "A punctuation strike after a quoted anchor removes the exact anchored "
        "punctuation pair, preserving the quoted context instead of deleting the "
        "first matching punctuation mark in the section."
    ),
    "us_amend_strike_insert_structural_unit_list": (
        "A strike-and-insert over an explicit structural-unit list emits one typed "
        "replacement per named child; unlisted siblings and the enclosing parent "
        "remain untouched."
    ),
    "us_amend_redesignate_insert_compound": (
        "A compound redesignation followed by an insert lowers the typed "
        "redesignation prefix while retaining the secondary insert as a named "
        "residual rather than silently dropping or fusing the two actions."
    ),
    "us_amend_insert_redesignate_compound": (
        "An insert-first compound with a bounded sibling redesignation "
        "parenthetical emits one typed INSERT plus high-end-first RENUMBER "
        "members after the payload, anchor, and shared-parent proofs agree."
    ),
    "us_amend_target_title_from_plaw_metadata": (
        "A bare 'Section N(...)' amendatory target whose title was supplied by the "
        "Public Law's own short-title preamble (the dc:title metadata) because the "
        "instruction text and sidenote classification omitted the title. Used only "
        "when the preamble names exactly one USC title and no explicit title was present."
    ),
    "us_amend_target_explicit_subunit_scope": (
        "A singular amendatory chapeau that names a structural child explicitly "
        "(for example, 'Paragraph (5) of subsection (a) is amended' or "
        "'Subsection (b) is amended') refines the inherited section target to that "
        "typed USC sub-unit without overwriting sibling provisions."
    ),
    "us_amend_plaw_metadata_scope_conflict": (
        "A Public Law's short-title preamble named exactly one USC title, but other "
        "amendatory references in the same law explicitly name a different title. "
        "The preamble is therefore an unsafe fallback for bare 'Section N(...)' targets "
        "in that law, so metadata title inference is withheld and those targets stay "
        "unresolved rather than risk cross-title target hijacking."
    ),
    "us_dry_run_recovered_text_anchor_apostrophe_variant": (
        "When a text-patch operand's straight/curly apostrophe spelling differs from "
        "the already-resolved target node, a unique spelling variant may recover the "
        "anchor; multiple candidates remain refused rather than widening the search."
    ),
    "us_dry_run_idempotent_text_insert_already_present": (
        "When a typed bounded insert-after/before operation's unique target anchor is "
        "already immediately followed or preceded by the exact inserted operand, the "
        "materializer preserves the existing text and emits a typed no-op observation "
        "instead of duplicating the source-witnessed phrase; each-place and ambiguous "
        "anchors remain ordinary text patches."
    ),
    "us_apply_content_identical_text_noop": (
        "A typed US text operation whose normalized materialization is content-identical "
        "to the input is recorded as an idempotent no-op, emits no write receipt, and "
        "never counts as a landed mutation."
    ),
    "us_dry_run_insert_after_node_before_unlabeled_tail": (
        "When a lowered structural INSERT_NODE_AFTER names a typed anchor followed by "
        "an unlabeled source-tree flush node, the materializer inserts the new sibling "
        "before that flush tail, carries the exact preserved tail as a typed witness, "
        "and leaves direct calls without the lowerer's witness on the established "
        "full-subtree path."
    ),
    "us_dry_run_refused_append_selector_shape": (
        "A US APPEND text patch whose selector is not the explicit TEXT_END/zero-"
        "occurrence shape is refused with a typed diagnostic rather than silently "
        "turning the append into an empty replacement."
    ),
    "us_amend_add_at_end": (
        "An 'add at the end' instruction appends the quoted payload (a block or a "
        "string) as a new child at the end of the target section."
    ),
    "us_amend_add_at_end_punctuation": (
        "An 'adding/inserting a period/semicolon/comma/colon at the end' instruction "
        "lowers to a typed TEXT_END append on the resolved target node, including a "
        "source-named subsection/paragraph endpoint; unsupported punctuation words "
        "and compound tails remain a missing-payload residual rather than an empty "
        "or guessed append."
    ),
    "us_amend_add_at_end_new_sections": (
        "An 'add at the end the following' instruction whose payload opens with one "
        "or more new section catchlines (§ <num>.) lowers to one INSERT per enacted "
        "section number, targeting the new section directly instead of appending to a "
        "sibling section's body."
    ),
    "us_amend_to_read": (
        "An 'amend ... to read as follows' instruction replaces the whole target "
        "section subtree with the quoted replacement block."
    ),
    "us_amend_to_read_quoted_target_prefix": (
        "When a quoted Act title precedes the typed amend action, the parsed "
        "unquoted chapeau may recover 'amended to read' without scanning payload "
        "text; the existing typed target and quotedContent proof remain required."
    ),
    "us_amend_as_follows": (
        "An 'is amended as follows' instruction replaces one target node only "
        "when typed quotedContent exposes exactly one structural child whose "
        "kind and label match the resolved target; missing or mismatched payloads "
        "remain residual rather than widening scope."
    ),
    "us_amend_to_read_source_catchline_projection": (
        "A typed amend-to-read payload may carry the matching Statutes-at-Large "
        "SEC. catchline before the codified replacement body; when the source "
        "chapeau proves that identity, the catchline is projected off the legal "
        "payload and retained as a strict-rejectable witness."
    ),
    "us_amend_act_section_reference_mapping": (
        "A source chapeau that names an Act-relative section and its codified USC "
        "section emits one typed mapping as comparison evidence; the mapping never "
        "rewrites the payload or grants replay authority."
    ),
    "us_amend_repeal": (
        "A repeal instruction removes the target section (no quoted payload; the "
        "section's content is struck in full)."
    ),
    "us_amend_compound_group_atomic": (
        "Every member op lowered from ONE compound amendatory instruction is an "
        "atomic legal act: the members carry a shared purpose-built group id and are "
        "adjudicated together by the kernel enforce_group_atomicity transform, so if "
        "any member cannot land the WHOLE group is rejected (no half-applied "
        "compound). Fable UNIVERSAL_ALGEBRA §5.5 / §7 delta #7."
    ),
    "us_amend_redesignate": (
        "A 'redesignate <from> as <to>' instruction renumbers the target node from its "
        "source address to the destination address."
    ),
    "us_amend_redesignate_range": (
        "A 'redesignating <X> through <Y> as <X'> through <Y'>' instruction emits one "
        "RENUMBER per member of the range, relabelling only each node's leading enumerator."
    ),
    "us_amend_redesignate_range_through_typo": (
        "A source-published redesignation range using the connector 'though' "
        "instead of 'through' is admitted only through a named historical-tolerance "
        "normalization; each bounded member emits a RENUMBER and the typo remains "
        "a strict-rejectable finding."
    ),
    "us_amend_redesignate_range_comma_connector": (
        "A source-published redesignation range with a comma between the "
        "destination label and its 'through' connector is admitted only through "
        "a bounded punctuation-tolerance lane; each typed member emits a "
        "RENUMBER and the comma remains a strict-rejectable finding."
    ),
    "us_amend_redesignate_bare_added_by_lineage": (
        "A singular redesignation whose source label is followed by the exact "
        "Public Law 'added by section ... as' lineage annotation is normalized "
        "to the typed from/as/to form; the citation remains a provenance tag and "
        "strict-rejectable finding, while an unrecognized citation shape stays "
        "residual."
    ),
    "us_amend_redesignate_pairs": (
        "A 'redesignating <A>, <B>, and <C> as <X>, <Y>, and <Z>, respectively' "
        "instruction maps in source order and emits one RENUMBER per pair, relabelling "
        "only each node's leading enumerator."
    ),
    "us_amend_redesignate_mixed_list": (
        "A 'redesignating <range>, <label>, and <label> as <range>, <label>, and "
        "<label>, respectively' instruction expands only bounded numeric or "
        "single-letter ranges (including repeated same-kind range groups), requires "
        "equal unique cardinality, and emits one source-order RENUMBER per explicit "
        "pair."
    ),
    "us_amend_redesignate_explicit_parent_context": (
        "A redesignation whose operands explicitly name one singular parent "
        "(`of/in <kind> (label)`) extends the resolved enclosing target with that "
        "typed parent before emitting range/pair RENUMBERs; plural and cross-product "
        "parent scopes remain residual."
    ),
    "us_amend_redesignate_operand_descriptor": (
        "A redesignation source list may carry bounded `(relating to ...)` "
        "descriptors after labels; the descriptors are presentation context, so "
        "the typed pair parser lowers the named labels while preserving this "
        "normalization witness."
    ),
    "us_amend_redesignate_compound_chain": (
        "A two-stage redesignation chain first relabels one paired sibling list "
        "and then relabels an equal-sized child list under the first destination "
        "named by a singular `of such <kind> (label)` context; the typed parser "
        "emits one nested RENUMBER per explicit pair and refuses mismatched or "
        "plural parent scopes."
    ),
    "us_amend_redesignate_nested_compound": (
        "A nested redesignation whose first source writes a two-level unit as "
        "`<kind> (outer)(inner)` validates that exact path against the resolved "
        "target, moves it to the named destination, and then relabels the equal-"
        "sized child list under that new destination; an absent or mismatched "
        "target stays a typed residual rather than guessing the inner level."
    ),
    "us_amend_redesignate_paired_parent_context": (
        "A redesignation whose child, parent, and destination lists have equal "
        "cardinality, with an explicit `(as so redesignated)` parent marker, is "
        "paired by source order under each named parent; without that witness or "
        "with mismatched counts the plural parent remains a typed residual."
    ),
    "us_amend_redesignate_each_parent_context": (
        "A redesignation using `each of <parent list>` applies the equal-sized "
        "child/destination pairs independently under every explicitly named "
        "parent, emitting the resulting cross-product; plural parents without "
        "the `each of` construction remain residual."
    ),
    "us_amend_redesignate_range_cross_kind": (
        "A 'redesignating <range> as <range>' instruction whose from/to kinds "
        "differ (e.g. paragraphs (1)-(6) as subparagraphs (A)-(F), or the "
        "reverse subparagraphs (A)-(F) as paragraphs (1)-(6)) enumerates the "
        "cross-kind pairs by mapping digit and single-letter alpha positions and "
        "emits one RENUMBER per pair with differing from/to kinds."
    ),
    "us_amend_redesignate_multi_kind_pairs": (
        "A compound 'redesignating <kind-a> <labels> and <kind-b> <labels> as "
        "<kind-c> <labels> and <kind-d> <labels>, respectively' instruction "
        "(kinds cycle within a single instruction) zips the flattened (kind, "
        "label) tuples in source order and emits one RENUMBER per pair."
    ),
    "us_amend_redesignate_ordinal_dropped": (
        "A 'redesignating the second/third <kind> (X) as <kind> (Y)' instruction "
        "drops the ordinal tiebreaker for matching (LegalAddress cannot encode "
        "duplicate-label instance selection positionally), lowers the RENUMBER "
        "on the labelled address, and emits a typed finding so the dropped "
        "tiebreaker stays auditable; strict-mode rejectable."
    ),
    "us_amend_redesignate_compound_held_out": (
        "A compound 'redesignating X AND <other-action> Y' instruction lowers "
        "only the redesignate prefix; the secondary action clause (insert/"
        "transferring/striking/amending) is held out as a typed residual so the "
        "unsupported lane does not silently disappear (§1.8)."
    ),
    "us_amend_redesignate_ordering_held_out": (
        "A redesignation may append 'moving those/the redesignated <units> so as "
        "to appear in alphabetical order'. The typed label pairs lower as "
        "RENUMBER operations, while the sibling-ordering tail remains a named "
        "strict-rejectable residual because the LegalOperation waist has no "
        "sibling-slot carrier."
    ),
    "us_amend_redesignate_table": (
        "A 'redesignating the sections as described in the table' instruction emits "
        "one RENUMBER per (before, after) section-number row extracted from a sibling "
        "<xhtml:table> in the parent subsection; the enacted text names no labels in "
        "its prose."
    ),
    "us_amend_redesignate_range_roman": (
        "A 'redesignating (i) through (iv) as (ii) through (v)' instruction with "
        "roman-numeral endpoints emits one RENUMBER per member, enumerating the "
        "roman-numeral sequence arithmetically."
    ),
    "us_amend_redesignate_section": (
        "A 'redesignating section N as section M' instruction emits a section-level "
        "RENUMBER (the source and destination are bare section numbers, not sub-units)."
    ),
    "us_amend_redesignate_chapter": (
        "A 'redesignating chapter N as chapter M' instruction emits a chapter-level "
        "RENUMBER."
    ),
    "us_amend_redesignate_subchapter": (
        "A 'redesignating subchapter N as subchapter M' instruction emits a "
        "chapter-scoped RENUMBER; a non-chapter target remains unresolved."
    ),
    "us_amend_redesignate_such": (
        "A 'redesignating such section as section N' instruction emits a RENUMBER "
        "where the source is named by reference ('such') rather than explicit label; "
        "the resolved target must already be that exact source leaf, otherwise the "
        "parent-only scope remains a typed residual rather than manufacturing a child "
        "address."
    ),
    "us_amendatory_chapter_analysis_strike": (
        "A 'striking the item relating to section N' in the chapter table of sections "
        "targets the USC editorial apparatus (TOC), not the statutory text; held out "
        "as a typed finding."
    ),
    "us_amendatory_chapter_analysis_redesignate": (
        "A 'redesignating the item relating to section N as relating to section M' "
        "instruction targets the chapter table-of-sections editorial apparatus, not "
        "a statutory node; held out as a typed finding rather than lowered to a "
        "section/unit RENUMBER."
    ),
    "us_amendatory_sentence_redesignate": (
        "Classifier for a bounded sentence-to-subparagraph redesignation family; "
        "it routes only to the typed sentence-redesignation residual and never "
        "authorizes a positional RENUMBER."
    ),
    "us_amendatory_section_number_strike": (
        "A 'by striking section N' whole-section strike targets the section as a unit; "
        "held out as a typed finding when the section is not in the before edition."
    ),
    "us_amend_repeal_section_number": (
        "A bare 'by striking section N' instruction lowers to a whole-section "
        "REPEAL only when one typed title scope is proven and the resolved target "
        "is exactly section N; unscoped or mismatched forms remain a residual."
    ),
    "us_amend_insert_node_before_unit": (
        "An 'inserting before <unit> the following' instruction splices a new node "
        "positioned before the named anchor unit (mirrors RULE_INSERT_NODE_AFTER)."
    ),
    "us_amend_insert_node_before_prefix": (
        "A source-order 'before <unit>, as ... , by inserting the following' "
        "instruction is normalized to a typed sibling INSERT only when its "
        "quotedContent child proves the anchor kind, parent host, and distinct "
        "new label; unproved forms remain the insert residual."
    ),
    "us_amend_insert_node_after_such": (
        "An 'inserting after such <unit> (label) the following' instruction "
        "retains the inherited typed predecessor and admits a sibling INSERT "
        "only when one same-kind quotedContent child and its exact parent host "
        "prove the new label; unproved forms remain residual."
    ),
    "us_amend_insert_node_after_consisting": (
        "An 'inserting after section N a new section M consisting of' instruction "
        "emits a section-sibling INSERT only when the resolved host is a typed "
        "chapter/subchapter/part and one quotedContent section child has the "
        "source-created label M; missing, mismatched, or non-after forms remain "
        "the typed insert residual."
    ),
    "us_amend_insert_end_punctuation_prefix": (
        "A source-order 'inserting at the end before the period/semicolon/comma "
        "the following' instruction emits a terminal TEXT_REPLACE only with one "
        "typed quotedText operand; structural or missing operands remain residual."
    ),
    "us_amend_insert_at_end_subunit": (
        "An 'inserting at the end of <typed child> the following' instruction "
        "appends its one inline quotedText or typed quotedContent payload to the "
        "explicitly named child node; absent or mismatched child/payload proof "
        "remains a residual."
    ),
    "us_amend_insert_at_end_new_subunit": (
        "An 'inserting at the end the following new <sub-unit>' instruction "
        "appends exactly one typed quotedContent child to the resolved parent "
        "when the payload kind and parent level match the source noun; a missing, "
        "multi-child, or mismatched payload remains a residual."
    ),
    "us_amend_insert_after_section_heading": (
        "An 'inserting after the heading the following new subsection' instruction "
        "prefixes the typed subsection payload to the named section body, preserving "
        "the heading as an outside-text structural anchor."
    ),
    "us_amend_insert_after_container_heading": (
        "An 'inserting after the heading for <container> the following new section' "
        "instruction uses the typed container as placement evidence and the payload's "
        "single section catchline as the created section identity."
    ),
    "us_amendatory_insert_after_heading_missing_proof": (
        "A heading-anchored insert was recognized but lacked a matching typed target "
        "or quotedContent payload proof; it remains a strict-rejectable residual "
        "rather than widening into a section or phrase mutation."
    ),
    "us_amend_normalize_structural_quote_markers": (
        "A typed structural payload whose publisher wrapper quotes are placed "
        "immediately before structural markers has those marker-leading quotes "
        "normalized before replay; this includes proven heading-anchored and "
        "whole-node amend-to-read payloads, while ordinary interior statutory "
        "quote marks remain source text."
    ),
    "us_amendatory_structural_quote_marker_normalized": (
        "A typed structural payload required the named structural-quote normalization "
        "rule; the source witness and normalized text are retained as a finding "
        "rather than silently changing the payload."
    ),
    "us_amend_target_inherited_from_prior_sibling": (
        "A 'Such section' amendatory sibling inherits exactly one unique USC target "
        "from the immediately prior amendatory branch in the same source scope; "
        "conflicting prior targets remain unresolved."
    ),
    "us_dry_run_refused_conflicting_whole_section_inserts_same_target": (
        "When two source-owned whole-section INSERT candidates name the same USC "
        "section catchline but carry incompatible typed payloads, the dry-run "
        "refuses every candidate and preserves the payload witnesses instead of "
        "selecting or concatenating a body by sequence order."
    ),
    "us_amend_insert_punct_word_anchor": (
        "An 'inserting a comma/semicolon/period after/before <quoted>' instruction "
        "inserts a punctuation character at a quoted anchor without striking anything."
    ),
    "us_amend_compound_punctuation_insert": (
        "A parent USLM amendatory clause with multiple direct typed punctuation-insert "
        "children lowers one exact punctuation patch per child in source order and "
        "retains atomic grouping; it never swaps sibling anchors through the generic "
        "two-operand branch."
    ),
    "us_amendatory_compound_punctuation_insert_unresolved": (
        "A possible multi-child punctuation-insert family whose typed children do not "
        "all prove compatible anchors remains a named refusal rather than being "
        "reinterpreted as one phrase swap."
    ),
    "us_amendatory_designation_anchor_insert": (
        "Classifier id for recognizing 'inserting after the designation of <unit>' "
        "or 'after the enumerator' shapes that target the OLRC editorial "
        "designation apparatus."
    ),
    "us_amendatory_designation_anchor_insert_not_section_representable": (
        "An 'inserting after the designation of <unit>' or 'after the enumerator' "
        "instruction targets the OLRC structural designation; not representable "
        "as a section-text patch."
    ),
    "us_amendatory_sentence_anchor_insert_not_section_representable": (
        "An 'inserting after the first/second/last sentence' instruction names a "
        "sentence boundary the section-text surface cannot locate without guessing."
    ),
    "us_amendatory_flush_sentence_not_section_representable": (
        "An insert-after or strike of a 'flush sentence' names an unlabeled USLM "
        "continuation whose exact child boundary is not proven by the current "
        "operation waist; hold it out rather than widening or deleting a sibling."
    ),
    "us_amendatory_flush_matter_not_section_representable": (
        "A strike of 'flush matter' names an unlabeled USLM continuation without "
        "a typed child identity or exact text selector; hold it out rather than "
        "widening the paragraph target or deleting a sibling."
    ),
    "us_amendatory_terminal_punctuation_strike_not_section_representable": (
        "A pure strike of the period/semicolon/comma/colon at the end names a "
        "rendered-text endpoint without an exact old literal or typed child "
        "scope; hold it out rather than guessing the terminal character."
    ),
    "us_amendatory_positional_word_strike_not_section_representable": (
        "A strike of the first/last or numbered words (including a heading/table "
        "qualifier) names a rendered-text offset without a typed old literal; "
        "hold it out rather than guessing a TEXT_PATCH selector."
    ),
    "us_amendatory_strike_following": (
        "Classifier id for recognizing 'striking <quoted> and all that follows' "
        "open-ended tail shapes that cannot be represented at section granularity."
    ),
    "us_amend_strike_structural_unit": (
        "A 'strike subsection/paragraph (X)' instruction repeals the named structural "
        "node from the section body; striking an absent node is a typed no-op refusal, "
        "never an over-broad deletion."
    ),
    "us_amend_strike_structural_unit_ordinal_dropped": (
        "A 'strike the first/second/... paragraph (X)' instruction lowers the named "
        "structural node while retaining a typed finding that LegalAddress cannot "
        "encode the ordinal occurrence among duplicate labels; strict consumers may "
        "reject the candidate rather than silently selecting a sibling."
    ),
    "us_amend_strike_structural_unit_list": (
        "A 'strike subsections (a), (c), and (g)' or nested '(6)(E)' list emits one "
        "REPEAL per source-named child chain; each removes its own located span "
        "(order-independent), and a future-effective/sunset strike is refused "
        "(owned by the temporal layer)."
    ),
    "us_amend_strike_structural_unit_mixed_range_list": (
        "A 'strike subsections (d) through (h) and subsection (j)' instruction expands "
        "the bounded range and repeated-kind sibling list into one REPEAL per unique "
        "source-order child; a kind mismatch or malformed separator remains residual."
    ),
    "us_amend_strike_structural_unit_explicit_parent_context": (
        "A 'strike clauses (i) and (ii) of paragraph (1)(B)' instruction resolves the "
        "singular explicit parent chain before emitting one REPEAL per child; plural "
        "parent lists and conflicting scope remain unlowered rather than being attached "
        "to a guessed container."
    ),
    "us_amend_strike_structural_unit_range": (
        "A 'strike paragraphs (1) through (6)' instruction emits one REPEAL per member "
        "of the contiguous range; numeric and single-letter alpha ranges are enumerable "
        "from arithmetic, multi-char roman-numeral ranges are not and stay unlowered."
    ),
    "us_amend_strike_insert_structural_unit_range": (
        "A 'strike paragraphs (1) through (4) and insert the following new paragraphs' "
        "instruction replaces one typed payload node per named range member, preserving "
        "the enclosing subsection's unmentioned lead-in and siblings."
    ),
    "us_amendatory_strike_insert_structural_unit_range_payload_unresolved": (
        "A structural strike-and-insert range is held out when its quotedContent block "
        "does not expose exactly one typed child payload per named range member; the "
        "lowerer never widens the mutation to the enclosing node."
    ),
    "us_amend_strike_structural_unit_range_through_typo": (
        "A source-published 'paragraphs (2) though (5)' range is admitted only through "
        "a named historical-tolerance normalization to the ordinary contiguous REPEAL "
        "family; every candidate carries a strict-rejectable finding preserving the typo."
    ),
    "us_amend_following_section_list": (
        "A 'following sections of title N ... are amended' instruction with a complete "
        "consecutive (1) Section ... (2) Section ... list emits one explicitly targeted "
        "operation per listed USC section, even when the list follows quoted operands; "
        "an incomplete or non-consecutive list remains target-unresolved."
    ),
    "us_amend_relative_sibling_title_scope": (
        "A relative 'of such title' section head inherits a title only from an "
        "explicit target in the same amendatory sibling group when that group "
        "proves exactly one title; conflicting sibling titles remain unresolved."
    ),
    "us_amend_explicit_subunit_target_list": (
        "An explicit 'in subsections (a)(2) and (c), by ...' chapeau fans a "
        "phrase operation into one typed target per listed sub-unit; incomplete "
        "or malformed lists remain on the ordinary unresolved path."
    ),
    "us_amend_strike_compound_held_out": (
        "A compound 'strike <unit> AND <other-action> Y' instruction lowers only the "
        "strike prefix; the secondary action clause (redesignate/insert/add/renumber/"
        "designate/amend/substitute/transfer) is held out as a typed finding so the "
        "held-out portion stays visible (§1.8)."
    ),
    "us_amendatory_strike_compound_other_action_held_out": (
        "Strike compound other-action held-out finding, parallel to "
        "us_amend_redesignate_compound_held_out but for the strike family: the leading "
        "'striking <unit>' clause lowered to a REPEAL but the trailing secondary-action "
        "clause could not lower on the same op, recorded as a typed residual (§1.8)."
    ),
    "us_amend_insert_node_after_unit": (
        "An 'insert after <anchor> the following: <block>' instruction splices the quoted "
        "payload node immediately after the anchor node in the section body."
    ),
    "us_amend_target_title_scope_insert_node_after": (
        "A whole-title chapeau that names an explicit section predecessor ("
        "'Title N, United States Code ... inserting after section M') supplies "
        "title-only placement scope; the typed node-anchor and payload catchline "
        "must still prove the concrete INSERT target before replay authority is "
        "emitted."
    ),
    "us_amend_insert_node_explicit_subunit_scope": (
        "When an anchored structural insert names a subsection/paragraph/etc. "
        "predecessor and its typed payload opens with the new sibling label, the "
        "operation carries that sibling address separately from the placement "
        "anchor, preventing same-section inserts from collapsing onto the host."
    ),
    "us_amend_insert_after_table_of_sections": (
        "An 'insert after the table of sections the following new section' instruction "
        "retains the chapter/table as an evidence anchor but targets the newly created "
        "section by its single explicit payload catchline; multi-section or catchline-"
        "less payloads remain typed residuals."
    ),
    # --- Amendatory findings: the coverage frontier (no materialization) --------------
    "us_amendatory_unlowered": (
        "A classified amendatory instruction whose shape the lowerer does not yet "
        "support (e.g. a structural-unit strike with no quoted string): left as an "
        "unlowered finding rather than guessed."
    ),
    "us_amendatory_target_unresolved": (
        "A classified amendatory instruction whose target address could not be "
        "resolved to a concrete USC location."
    ),
    "us_amendatory_prior_sibling_target_ambiguous": (
        "A 'Such section' branch had conflicting prior amendatory target witnesses; "
        "the lowerer preserves the ambiguity and emits no guessed target."
    ),
    "us_amend_cross_act_effective_date_resolved": (
        "A cross-Act commencement condition is carried on the typed operation only "
        "after the cited Public Law/title has an explicit, unambiguous title-level "
        "effective-date witness."
    ),
    "us_amendatory_cross_act_effective_date_resolved": (
        "A source instruction's pending cross-Act commencement condition was resolved "
        "from the cited Public Law/title witness; absent or conflicting witnesses keep "
        "the operation pending rather than defaulting to enactment."
    ),
    "us_amend_codification_text_from_underlying_act": (
        "A codification instruction's new section body is joined from the exact cited "
        "underlying Public Law section and inclusive subsection range; the typed source "
        "witness and payload remain attached to the insert operation."
    ),
    "us_amendatory_codification_body_source_unavailable": (
        "A codification instruction names an underlying Public Law subsection range but "
        "the exact source payload is absent or mismatched; the catchline-only insert is "
        "held out as a conserved strict-rejectable residual."
    ),
    "us_amendatory_target_non_us_code": (
        "An amendatory instruction whose target is not a positive-law US Code title "
        "(it amends another law / a non-Code provision): out of the section-replay "
        "frame."
    ),
    "us_amendatory_compound_strike_insert_node": (
        "A strike-and-insert instruction that also splices a whole new structural node "
        "('striking <x> at the end of paragraph (1) … and by inserting after paragraph "
        "(2) the following: <block>') is a positional compound a single 2-operand "
        "text_replace cannot represent; held out as a typed residual rather than "
        "lowered to a corrupt phrase swap."
    ),
    "us_amend_strike_insert_structural_compound": (
        "A narrow source-owned compound with one exact typed child-level strike, an "
        "optional terminal-punctuation replacement or redesignation, and one typed "
        "sibling insertion. Members are emitted in source order and admitted only "
        "as one atomic group; paragraph-level or otherwise unproved variants remain "
        "on the compound residual lane."
    ),
    "us_amendatory_contextual_strike_insert_unparsed": (
        "A contextual strike-and-insert surface shape whose extracted quoted operands "
        "do not form the required three-operand boundary grammar is held out as a "
        "typed residual instead of falling through to the generic two-operand "
        "strike/insert lowering."
    ),
    "us_amendatory_chapter_analysis_insert": (
        "An 'inserting after the item relating to section N' / 'inserting the "
        "following after the item relating to section N' instruction targets the "
        "chapter-analysis table of contents (a USC editorial apparatus LawVM does "
        "not represent); recognized by a named compile_classifier_regex (AGENTS.md "
        "§2.4) and held out as a typed finding rather than lowered."
    ),
    "us_amendatory_chapter_table_insert": (
        "An 'inserting before/after the item relating to chapter N' instruction "
        "against a title/subtitle table of chapters targets the USC editorial "
        "chapter-list apparatus, not a statutory node; held out as a typed residual "
        "because the core IR has no table-of-chapters node."
    ),
    "us_amendatory_structural_container_insert": (
        "Classifier for a whole-container 'inserting after/before subchapter or "
        "subpart N' placement. It only routes the construction to a typed residual; "
        "the surface predicate never authorizes replay."
    ),
    "us_amendatory_subchapter_insert_not_section_representable": (
        "A subchapter placement insert is a whole-container mutation that the US "
        "section/sub-unit splice model cannot represent safely; held out rather "
        "than appending the new subchapter to its enclosing chapter text."
    ),
    "us_amendatory_subpart_insert_not_section_representable": (
        "A subpart placement insert is a whole-container mutation that the US "
        "section/sub-unit splice model cannot represent safely; held out rather "
        "than appending the new subpart to its enclosing part text."
    ),
    "us_amendatory_unanchored_subsection_range_insert": (
        "Classifier for an unanchored 'inserting the following new subsections "
        "(a) through (e)' range. It only routes the child-range placement to a "
        "typed residual and never authorizes a host-section append."
    ),
    "us_amendatory_subsection_range_insert_not_section_representable": (
        "An unanchored insertion of a subsection range cannot be lowered as a safe "
        "section append; held out so the child payload does not silently escalate "
        "to its parent section."
    ),
    "us_amendatory_nested_anchor_section_insert": (
        "Classifier for a nested paragraph/subsection placement anchor followed by "
        "a new-section payload. It routes only to a typed residual because the two "
        "subjects cannot be collapsed into one safe flat splice."
    ),
    "us_amendatory_nested_anchor_section_insert_not_representable": (
        "A nested paragraph/subsection anchor that fails the host-section/catchline "
        "proof remains a typed residual; the lowerer must not widen or hijack the "
        "target when the two mutation subjects cannot be proven to agree."
    ),
    "us_amend_insert_nested_section_after_host": (
        "A nested paragraph/subsection insertion is normalized to an AFTER insert "
        "anchored on the explicitly named host section only when the resolved host, "
        "source section label, direction, and exactly one distinct payload catchline "
        "agree. The accepted candidate retains a strict-rejectable finding for the "
        "source-shape recovery; failed proof stays in the nested-anchor residual."
    ),
    "us_amendatory_insert_after_table_of_sections": (
        "Classifier id for the statutory-section form 'inserting after the table "
        "of sections'; it routes only to the typed catchline-based section INSERT "
        "branch and never authorizes replay by the surface predicate alone."
    ),
    "us_amendatory_new_section_insert": (
        "An 'add at the end the following: <block>' instruction whose block opens with "
        "a new section/chapter/part head ('§ 2328. …', 'CHAPTER 37—…') is a whole-new-"
        "unit create, not an append to the inherited section's body; held out as a "
        "typed residual rather than corrupting the inherited sibling section's text."
    ),
    "us_amendatory_sentence_strike_not_section_representable": (
        "A 'strike the first/second/... sentence' instruction targets a sentence "
        "boundary the section-text surface cannot locate without guessing."
    ),
    "us_amendatory_sentence_redesignate_not_section_representable": (
        "A sentence-to-subparagraph redesignation names ordinal sentence positions "
        "rather than stable legal-address labels; held out until a source-span "
        "identity proof can authorize the structural conversion."
    ),
    "us_amendatory_heading_strike_not_section_representable": (
        "A 'strike the section/subsection/paragraph heading' instruction removes a "
        "node's heading, not its body; structural at sub-section granularity, not a "
        "section-text patch."
    ),
    "us_amendatory_heading_insert_not_section_representable": (
        "A 'the heading of such section is amended by inserting' or compact 'in "
        "the section heading, by inserting' instruction edits the heading surface, "
        "not the statutory body; hold it out rather than applying the heading "
        "operand to a matching body phrase."
    ),
    "us_amendatory_heading_capitalization_not_section_representable": (
        "A 'heading ... is amended by capitalizing' instruction edits the OLRC "
        "heading surface, not the running statutory body; it remains a typed "
        "residual rather than becoming a word-level body patch."
    ),
    "us_amendatory_heading_replace_not_section_representable": (
        "A heading-only amend-to-read instruction is not a replacement of the "
        "section body; it remains a typed residual instead of overwriting the "
        "enclosing statutory node."
    ),
    "us_amendatory_tail_strike_not_section_representable": (
        "A 'strike <anchor> and all that follows' instruction is an open-ended tail "
        "deletion not representable as a bounded text patch."
    ),
    "us_amendatory_formatting_only_not_text_representable": (
        "A 'moving X ems to the left/right' or 'aligning the margin' or 'indenting "
        "appropriately' formatting directive (including the optional 'by' and "
        "parenthesized 'by moving the subclauses X ems' transport forms) changes "
        "the OLRC rendering, "
        "not the statutory text; LawVM's text-level op set has no INDENT."
    ),
    "us_amendatory_through_tail_strike_not_section_representable": (
        "A 'strike <anchor> and all that follows through <end>' instruction deletes a "
        "bounded span, not a simple first-occurrence text replace."
    ),
    "us_amendatory_designation_strike_not_section_representable": (
        "A 'strike the ... designation' instruction removes the node's enumerated "
        "label, not the node's body; structural, not text."
    ),
    "us_amendatory_deferred_amend_to_read": (
        "An 'amend ... to read as follows' instruction whose effective date is in the "
        "future (e.g. a sunset that reads 'On the date that is 1 year after ...') is "
        "owned by the temporal layer; it is not lowered as an immediate REPLACE because "
        "doing so would corrupt the in-force text for any edition before the effective date."
    ),
    "us_amendatory_unrecognized_redesignate_shape": (
        "A 'redesignating ... as ...' instruction that matched the redesignate family "
        "but whose shape the lowerer cannot safely emit RENUMBER ops for: ordinal-"
        "prefixed duplicates ('the second subsection (X) as subsection (X)'), "
        "redesignate-with-indenting-appropriately suffix, or other multi-unit shapes "
        "without a label list, range, or sibling table. Held out as a typed residual."
    ),
    "us_amendatory_unrecognized_form": (
        "An amendatory instruction whose action-verb sequence has no matching family "
        "classifier. The catch-all for the witness_rule_id default when no family branch "
        "produced an op or named finding — never silently dropped."
    ),
    "us_amendatory_named_act_target_unresolved": (
        "A named-Act amendment whose Act-name/Table-III evidence does not prove one "
        "codified USC target remains unresolved; the later Public-Law classification "
        "table cannot hijack that subject."
    ),
    "us_amendatory_nonpositive_code_placement_not_write_target": (
        "A non-positive parenthetical, href, Table III, or classification landing "
        "is retained as Code-placement evidence and is not the legal write address; "
        "the Act coordinate stays the subject and the write is withheld."
    ),
    "us_amendatory_nonpositive_channel_disagreement_withheld": (
        "Non-positive parenthetical, href, and Table III channels disagree, so no "
        "Code address is chosen and the converter href does not become the write target."
    ),
    "us_amendatory_strike_insert_structural_unit_list_payload_unresolved": (
        "A structural strike-and-insert list whose quoted payload cannot be paired "
        "one-for-one with the named units remains a typed residual rather than "
        "replacing the enclosing parent or silently dropping a member."
    ),
    "us_amendatory_strike_punct_after_quoted_unrecognized": (
        "A punctuation-after-quoted strike whose typed recognizer cannot prove both "
        "the quoted anchor and punctuation operand remains a parser residual, not "
        "a guessed text patch."
    ),
    "us_amendatory_insert_action_prose": (
        "Classifier for insert-action prose; it only routes the source clause into "
        "the typed insert recognizer and never authorizes replay by surface text."
    ),
    "us_amendatory_explicit_text_occurrence": (
        "Classifier for an explicit occurrence ordinal; the ordinal is admitted "
        "only through the typed text-selector parser."
    ),
    "us_amendatory_both_places": (
        "Classifier for the source phrase 'both places it appears'; it routes to "
        "the typed all-occurrence selector and is not itself replay authority."
    ),
    "us_amend_local_effective_date_reference": (
        "A local effective-date reference that is recognized but not reduced to a "
        "concrete date is carried as typed pending-condition evidence rather than "
        "defaulting the amendment to enactment."
    ),
    "us_amendatory_applicability_at_enactment": (
        "A sibling Effective Date clause that says the amendments made by this "
        "section or Act shall apply to matters keyed to the date of enactment is "
        "case/applicability metadata, not a later text-effective date; covered "
        "amendatory operations remain commenced at enactment and carry an "
        "auditable observation."
    ),
    "us_amendatory_conditional_no_force_or_effect_scope": (
        "A sibling paragraph note saying this paragraph has no force or effect "
        "until a future confirmation is a typed pending-condition scope for its "
        "amendatory children; the condition is carried as provenance/finding "
        "evidence and never converted into an invented effective date."
    ),
    "us_amendatory_insert_after_missing_operands": (
        "An 'inserting after <anchor>' instruction matched the insert_after family but "
        "the operand extractor could not surface both the inserted text and the anchor "
        "text. Held out rather than guessed."
    ),
    "us_amendatory_dashed_section_insert_missing_proof": (
        "A dashed section-anchor insert was recognized, but the inherited host and "
        "the payload's SEC. catchline do not yet prove one legal placement. It is "
        "held out rather than hijacking the target or inventing a new section."
    ),
    "us_amendatory_insert_after_table_of_sections_missing_catchline": (
        "A table-of-sections anchored insert carried no single explicit section "
        "catchline in a title/chapter/subchapter/part-scoped payload, so the new "
        "statutory destination could not be authorized without guessing."
    ),
    "us_amendatory_strike_no_quoted_anchor": (
        "A 'strike ...' instruction without a quoted anchor or recognizable structural "
        "unit name. The form 'strike X' needs a quoted X or a named unit like 'subsection (a)'."
    ),
    "us_amendatory_strike_insert_missing_operands": (
        "A 'strike-and-insert' instruction missing the two quoted strings or quoted "
        "block payload the form requires. Held out rather than guess the operand assignment."
    ),
    "us_amendatory_strike_insert_unquoted_reference_unparsed": (
        "A quoted-OLD/bare-section-reference strike-and-insert matched the surface "
        "shape but its extracted quote, payload channel, or resolved text target did "
        "not prove the bounded patch; it remains a typed residual."
    ),
    "us_amendatory_strike_insert_unquoted_section_list_unparsed": (
        "A source-quoted OLD section-list strike-and-insert matched the bounded shape "
        "but its typed replacement, list cardinality, or resolved text target did not "
        "prove the phrase patch; it remains a typed residual."
    ),
    "us_amendatory_strike_after_punctuation_tail_not_section_representable": (
        "A strike-and-insert that removes everything after a named punctuation mark is "
        "a punctuation-bounded tail mutation, not an ordinary two-operand text patch; "
        "it remains a strict-rejectable residual until its endpoint is typed."
    ),
    "us_amendatory_add_at_end_missing_payload": (
        "An 'add at the end' instruction with no quoted payload operand. Held out rather "
        "than emit an empty append."
    ),
    "us_amendatory_amend_to_read_missing_payload": (
        "An 'amend ... to read as follows' instruction with no quoted replacement block "
        "operand. Held out rather than emit a no-op REPLACE."
    ),
    "us_amendatory_tail_strike_insert_missing_operands": (
        "An open-ended tail strike-insert ('striking X and all that follows and inserting "
        "Y') missing the matched old/new quoted pair. Held out rather than guess at the "
        "open-ended deletion."
    ),
    "us_amendatory_chapter_analysis_ordinal_strike": (
        "An editorial table-of-sections strike that names an ordinal section (for "
        "example, the second section) is classified as chapter-analysis residue "
        "rather than treated as a body-text strike."
    ),
    "us_amendatory_end_punct_insert_no_quoted_capture": (
        "An end-punctuation insert ('inserting ... before/after the period') whose regex "
        "matched classify but no quoted insertion was captured, OR classify matched but "
        "the regex did not. Held out rather than fabricate an inserted literal."
    ),
    "us_amendatory_end_punct_strike_insert_regex_miss": (
        "An end-punctuation strike-insert ('striking the period at the end and inserting "
        "<X>') whose classify routed to the end_punct family but the regex did not match "
        "concretely. Held out rather than patch over the classifier/regex divergence."
    ),
    "us_amendatory_punct_word_unrecognized": (
        "A punctuation-word strike-insert ('striking <old> and inserting a semicolon/comma/"
        "period') whose ins_word did not map to a known punctuation character. Held out "
        "rather than guess at the character mapping."
    ),
    "us_amend_strike_punct_word_anchor": (
        "A punctuation-word anchor edit ('striking the colon after 'X' and inserting a "
        "period') replaces the exact anchored pair X: with X. (or the corresponding "
        "known punctuation pair), preserving the prose anchor and punctuation semantics."
    ),
    "us_amendatory_strike_punct_word_anchor_compound": (
        "A punctuation-word anchor prefix is followed by another amendment clause; the "
        "single text patch is held out rather than allowing the generic two-quoted swap "
        "to consume only the first clause and silently drop the tail."
    ),
    "us_amendatory_table_redesignate_ambiguous_title": (
        "A 'redesignating the sections as described in the table' instruction whose "
        "resolved target has ambiguous title scope (multi-title or no title segment in "
        "the address). Held out rather than guess which title owns the table's rows."
    ),
    # --- Dry-run outcome rules: the witness classifier --------------------------------
    "us_dry_run_section_materialized_text_matches_oracle": (
        "AGREES witness: the composed section text (before-text with all in-scope ops "
        "applied in source order) matches the oracle after-edition section text — the "
        "lowering hypotheses for that section are corroborated."
    ),
    "us_dry_run_residual_materialized_text_mismatch_with_oracle": (
        "Contradiction: the composed section text disagrees with a genuinely "
        "oracle-changed section (lawvm_wrong), or matches only after an OLRC editorial "
        "projection (quote-stripping / courtesy spacing), in which case the gap is on "
        "the oracle's editorial side (oracle_suspect)."
    ),
    "us_dry_run_residual_claimed_section_unchanged_in_oracle": (
        "Contradiction: the kernel claimed (materialized) a section the oracle did not "
        "change at all — a spurious claim, never an agreement."
    ),
    "us_dry_run_residual_claimed_section_over_materialized_vs_unchanged_oracle_mis_route": (
        "Contradiction (over-materialization mis-route): the kernel claimed a section "
        "the oracle did NOT change AND its materialized text is grossly longer than the "
        "unchanged oracle body (>1.5x) — the op appended a full section block the oracle "
        "never recorded, the signature of a classification-table mis-route onto a section "
        "the Public Law did not amend. A LawVM-side landed replay defect: typed to its "
        "own gate-BILLABLE disposition (projects to replay_bug), NOT laundered into the "
        "benign oracle_suspect family. The before text is preserved; never repaired to "
        "the oracle."
    ),
    "us_dry_run_preserved_run_in_parent_marker": (
        "A source-text run retained in a parent section after a child operation is "
        "materialized is emitted as a typed preservation marker, not silently "
        "discarded or treated as an unrelated sibling mutation."
    ),
    "us_dry_run_renumber_run_in_marker_projection": (
        "A cross-level redesignation whose source-tree span owns a complete run-in "
        "marker path is projected by rebuilding only that typed marker run; the "
        "migration remains explicit and no surrounding prose is reinterpreted."
    ),
    "us_dry_run_renumber_source_parent_path_identity_rekey": (
        "When a typed source_parent_path owns a redesignated node whose leading "
        "marker is absent from the statutory body, RENUMBER preserves the body "
        "surface and carries a typed identity rekey (pending when the destination "
        "is occupied) instead of inventing or globally replacing a marker."
    ),
    "us_dry_run_source_parent_path_body_projection": (
        "When a typed subsection payload repeats a parent marker that the witnessed "
        "source_parent_path span omits, the materializer strips only that root marker "
        "from the section-text projection, retains the typed payload and children, "
        "and emits a projection observation; visible or ambiguous markers are left "
        "unchanged."
    ),
    "us_dry_run_residual_heading_not_section_representable": (
        "A heading-only source mutation is not representable by the section-body "
        "materializer; the dry-run preserves the body and emits a typed residual "
        "instead of applying heading text to a matching body phrase."
    ),
    "us_dry_run_residual_oracle_duplicate_section_label": (
        "Duplicate oracle section labels are retained as competing witnesses and "
        "classified as oracle-suspect; the dry-run never selects a winner by "
        "dictionary or iteration order."
    ),
    "us_dry_run_residual_oracle_changed_section_not_claimed": (
        "Contradiction (missing_source): the oracle changed a section the kernel never "
        "claimed — the honest lowering/coverage gap, no op was emitted for it."
    ),
    "us_dry_run_resdeferred_op_inflated_as_missing_source": (
        "Reclassification: the oracle changed a section, and LawVM DID lower the "
        "amendment that caused the change, but the amendment's statutory effective "
        "date is after the dry-run window's after-edition cutoff so it was deferred. "
        "The OLRC editorially pre-dated the amendment's text into the consolidation "
        "before its effective date. NOT a missing_source gap — classified as "
        "oracle_suspect (OLRC editorial-on-the-oracle)."
    ),
    "us_dry_run_section_partition_overlap": (
        "The dry-run report's independent agreement, residual, sunset, and deferred "
        "evidence lanes are projected through an explicit precedence into a disjoint "
        "oracle-changed-section partition; shadowed lanes remain typed observations "
        "and never inflate coverage or source-present denominators."
    ),
    "us_same_moment_cross_act_incompatible_payload_ambiguous": (
        "Two affecting Public Laws change the same section at the same effective "
        "moment with incompatible whole-target payloads; the ordering seam emits a "
        "blocking ambiguity and the spec ledger records the finding without treating "
        "sequence order as a proved legal precedence."
    ),
    "us_same_moment_cross_act_incompatible_payload_withheld": (
        "A blocking same-moment cross-act ambiguity with no validated precedence "
        "claim conserves every participating operation as a typed refusal before "
        "section replay; no participant is silently selected by sequence order."
    ),
    "us_dry_run_residual_match_text_not_found_in_before_section": (
        "Contradiction: an op's quoted match_text was not found in the before/running "
        "section text — the kernel refuses to fuzzy-match into a guess and surfaces a "
        "typed residual."
    ),
    "us_dry_run_residual_subsection_target_node_not_located_in_before_section": (
        "Contradiction: a sub-section-scoped op named a node (paragraph/clause/...) the "
        "before-section split does not expose, or whose text an earlier op already "
        "mutated — surfaced as a typed residual rather than an unscoped string replace."
    ),
    "us_dry_run_residual_partial_composition_mid_chain_target_unresolved": (
        "Capability gap: a compound amendment chain (insert+replace+renumber+repeal in "
        "source order) carried ONE mid-chain op whose sub-section target could not be "
        "located against the running composition — typically because an earlier "
        "RENUMBER/strike that would have created/relabelled that node was itself refused "
        "as absent from this window's before edition (an un-lowered foundation op). The "
        "shared mid-chain resolver SKIPS that single unresolvable op and CONTINUES "
        "composing the rest of the chain, rather than tanking the whole section to an "
        "empty ``lawvm_wrong``. The surviving composition is preserved; the section is a "
        "missing_source (cnf_unsupported) resolver gap, never a wrong materialization."
    ),
    "us_dry_run_residual_text_target_node_absent_in_before_edition": (
        "Capability gap: a text-patch anchor was explicitly refused because the "
        "source-named text is absent from the initial before edition, while another "
        "sibling operation still composed the changed section. Preserve the landed "
        "source-faithful text and classify the remaining mismatch as missing_source; "
        "the per-op refusal remains a separate visible witness and an anchor consumed "
        "by an earlier sibling stays a replay/order residual."
    ),
    "us_dry_run_recovered_bare_leaf_target_via_unique_suffix_match": (
        "A sub-section-scoped op whose target address has a bare-leaf path (paragraph/"
        "subparagraph/clause without its parent subsection prefix) was recovered by "
        "suffix-matching the leaf segments against all source-tree nodes: exactly one "
        "node ended with the target's segments, so the bare leaf was unambiguously "
        "resolved. When multiple nodes match the suffix, the existing §1.1 refusal "
        "fires (no silent target hijacking)."
    ),
    "us_dry_run_target_recovery_duplicate_observation": (
        "The running-node and running-subtree lookup lanes may observe the same "
        "typed target recovery twice during one composition. Exact duplicate "
        "observations are collapsed at the report boundary while the duplicate "
        "count remains visible under this accounting rule; no legal state or replay "
        "authority is changed."
    ),
    "us_dry_run_recovered_subsection_target_via_case_normalized_label": (
        "A sub-section-scoped op whose typed label differs from the source marker only"
        " by canonical case/label normalization may resolve to that source node when"
        " the complete structural path is unique; duplicate normalized paths remain"
        " unresolved rather than selecting a source node by iteration order."
    ),
    "us_dry_run_recovered_subsection_target_via_intervening_source_container": (
        "A source edition may expose an explicitly cited child under an intervening"
        " run-in container (for example subsection (d), paragraph (1), subparagraph"
        " (A)) while the amendatory citation names subsection (d), subparagraph (A)."
        " Resolve only the unique ordered same-parent source path; duplicate children"
        " remain unresolved rather than widening the citation scope."
    ),
    "us_dry_run_recovered_subsection_target_via_source_parent_path": (
        "A publisher-owned subsection or paragraph heading may be carried only on"
        " typed source_parent_path metadata while its body paragraphs omit the parent"
        " marker. Resolve the requested path only when those metadata-bearing paragraphs"
        " form one unique contiguous source span; otherwise retain the source-footing"
        " residual rather than joining or guessing from prose."
    ),
    "us_dry_run_recovered_paragraph_target_via_source_parent_path": (
        "When a typed subsection parent carries an unmarked paragraph body followed"
        " by numbered child markers, only the uniquely witnessed first paragraph"
        " span may be recovered for a typed paragraph (1) target; adjacent source"
        " units remain untouched."
    ),
    "us_dry_run_recovered_compound_section_child_scope": (
        "When one typed source instruction first deletes a section-level run-in"
        " paragraph (1) marker and immediately strikes a bare paragraph (2),"
        " recover the omitted subsection only when the before-edition typed tree"
        " proves the earliest run-in paragraph and its unique paragraph (2) sibling"
        "; duplicate, non-adjacent, or otherwise unproved groups remain refused."
    ),
    "us_dry_run_recovered_text_anchor_article_variant": (
        "A text op whose exact quoted match_text is absent from the located target node "
        "may recover only the witnessed 'a State'/'the State' article variant when the "
        "replacement text proves the source article form and the before-section node "
        "contains exactly one candidate variant. Ambiguous or absent variants keep the "
        "existing match-text residual/refusal rather than fuzzy-matching."
    ),
    "us_dry_run_residual_target_level_absent_in_source_tree": (
        "Contradiction: the USC annual-edition source tree for the section does not "
        "expose the structural level the amendment names (e.g. only subparagraph markers "
        "are rendered while the amendment targets a paragraph). The node cannot be safely "
        "located, so the residual is classified as a source-footing gap."
    ),
    "us_dry_run_residual_source_tree_parse_ambiguous": (
        "Contradiction: the USC annual-edition source tree for the section exposes the "
        "structural level the amendment names, but its marker parsing is ambiguous "
        "(e.g. prose precedes the first enumerated marker, or a marker is genuinely "
        "ambiguous between levels). A specific target node cannot be safely located, "
        "so the residual is classified as a source-footing gap rather than a lowering bug."
    ),
    "us_dry_run_residual_target_ancestor_absent_in_source_tree": (
        "Contradiction: the USC annual-edition source tree exposes the target's deepest "
        "structural level somewhere in the section, but an ancestor level named in the "
        "address is missing (e.g. an amendment targets paragraph (1) of subsection (b), "
        "but subsection (b) itself is not rendered in the source edition). The specific "
        "anchor cannot be safely located, so the residual is classified as a source-footing "
        "gap rather than a lawvm_wrong lowering bug."
    ),
    "us_dry_run_residual_source_truncated_payload": (
        "Contradiction: a structural redesignation payload the source XML truncated "
        "(e.g., a clause introduced only as '(i) any member') was materialized faithfully, "
        "while the oracle shows the completed clause body.  The gap is on the source/oracle "
        "surface, not in lowering, so the residual is oracle_suspect rather than lawvm_wrong."
    ),
    "us_dry_run_residual_olrc_grammar_cleanup": (
        "Contradiction: source-faithful clause deletion retained a stale verb form in "
        "the before text (e.g. 'issued a certificate correcting such error'), while "
        "the OLRC consolidation silently rendered the grammatical form ('issue a "
        "certificate correcting such error'). The dry-run keeps the enacted "
        "materialization and classifies the residual as oracle_suspect rather than "
        "using the oracle as authority to mutate retained text."
    ),
    "us_dry_run_residual_oracle_repealed_subunit_note": (
        "Contradiction: a typed subsection/paragraph repeal removes the enacted body, "
        "while the annual Code retains only a matching bracketed '[label Repealed. ...]' "
        "editorial stub. The dry-run preserves the source-faithful deletion and classifies "
        "only that exact oracle-side note projection; the note never authorizes replay."
    ),
    "us_dry_run_residual_oracle_retained_title_scope_strike": (
        "Contradiction: a same-window inserted section was touched by a later "
        "title-wide each-place strike, but the oracle retained the struck phrase. "
        "The dry-run keeps the source-authorized strike and classifies the retained "
        "oracle phrase as oracle_suspect rather than suppressing the operation."
    ),
    "us_dry_run_residual_oracle_cross_reference_rekey": (
        "Contradiction: an active source operation explicitly witnesses a USC section "
        "reference rekey (for example, section 2432 to section 4351), while a separate "
        "source-faithful section retains the old reference and the OLRC after-edition "
        "renders the rekey editorially. The dry-run keeps the enacted text and types "
        "the oracle-only cross-reference projection as oracle_suspect."
    ),
    "us_dry_run_residual_oracle_act_section_reference_rekey": (
        "Contradiction: a typed Act-relative-to-USC section mapping proves that the "
        "OLRC after-edition rekeyed a cross-reference while the enacted payload "
        "retains the source label; classify only that complete comparison projection "
        "as oracle_suspect and never mutate replay text."
    ),
    "us_dry_run_residual_oracle_act_section_reference_typo": (
        "Contradiction: a typed Act-relative-to-USC section mapping proves the "
        "expected codified label, while the OLRC after-edition carries one "
        "character of label difference in the projected reference.  Admit only "
        "the complete source-citation replacement that closes the full comparison "
        "as oracle_suspect; preserve the enacted citation in replay."
    ),
    "us_dry_run_residual_oracle_act_section_insert_catchline_rekey": (
        "Contradiction: a typed inserted section carries both its enacted catchline "
        "and an Act-relative reference, while the OLRC after-edition drops the "
        "catchline and rekeys that reference; preserve both source pieces and type "
        "only the complete oracle projection as oracle_suspect."
    ),
    "us_dry_run_residual_oracle_typed_insert_usc_reference_projection": (
        "Contradiction: a typed inserted paragraph carries a named-Act citation "
        "and explicit USC reference, while the OLRC after-edition projects the "
        "same codified section to a section-of-title surface.  Admit only the "
        "complete source-citation projection as oracle_suspect and preserve the "
        "enacted citation in replay."
    ),
    "us_dry_run_residual_oracle_typed_insert_quote_wrapper_projection": (
        "Contradiction: a fresh typed section INSERT carries source wrapper quotes "
        "or quote glyphs that the annual-edition surface drops or re-renders. "
        "Admit only exact equality after deleting those declared quote characters "
        "as oracle_suspect; preserve every quote in source-faithful replay."
    ),
    "us_dry_run_residual_oracle_typed_subsection_catchline_projection": (
        "Contradiction: compound typed subsection replacements carry enacted "
        "subsection and nested paragraph catchlines, while the OLRC section-body "
        "surface omits those catchlines.  Admit only the complete typed-span "
        "projection as oracle_suspect and preserve every catchline in replay."
    ),
    "us_dry_run_residual_oracle_typed_child_codified_reference_projection": (
        "Contradiction: a typed paragraph amend-to-read payload carries enacted "
        "Act-relative section labels and its source catchline, while the annual "
        "USC body projects the same ordinal references to codified labels and "
        "omits that catchline.  Admit only the exact full-text projection as "
        "oracle_suspect; preserve the enacted payload in replay."
    ),
    "us_dry_run_section_catchline_body_projection": (
        "A flattened whole-section payload may carry its enacted section catchline "
        "before the first typed statutory child while the annual-edition comparison "
        "surface begins at that child.  When the target catchline, typed body marker, "
        "and source clause prove the same boundary, record the projection as "
        "source-owned comparison evidence; an unproven parenthetical or body cut "
        "must remain unchanged."
    ),
    "us_dry_run_residual_oracle_citation_suffix_cleanup": (
        "Contradiction: the OLRC after-edition drops only the courtesy 'United States "
        "Code' suffix from a typed source citation; preserve the enacted citation and "
        "classify this exact comparison-only cleanup as oracle_suspect."
    ),
    "us_dry_run_residual_oracle_subsection_heading_projection": (
        "Contradiction: a typed subsection replacement owns its enacted heading while "
        "the section-text oracle starts at the first paragraph; preserve the heading "
        "and classify only the complete heading projection as oracle_suspect."
    ),
    "us_dry_run_residual_oracle_redesignated_subsection_catchline_projection": (
        "Contradiction: a typed subsection RENUMBER preserves the source catchline "
        "while the annual-edition surface copies a phrase from the updated section "
        "heading into the renamed subsection; preserve the source-faithful catchline "
        "and classify only the complete bounded projection as oracle_suspect."
    ),
    "us_dry_run_residual_oracle_retained_source_text_patch": (
        "Contradiction: an explicit source-backed, unique text replacement lands in "
        "the materialized section while the OLRC after-edition retains the exact "
        "before text. The dry-run keeps the source-faithful replacement and types "
        "the oracle retention as oracle_suspect; ambiguous or mis-routed patches "
        "remain lawvm_wrong."
    ),
    "us_dry_run_residual_oracle_punctuation_after_source_patch": (
        "Contradiction: the OLRC after-edition removes exactly one comma immediately "
        "after a source-backed replacement boundary, while the enacted source keeps "
        "that comma. The dry-run preserves source-faithful punctuation and types the "
        "closed one-comma projection as oracle_suspect; any additional text gap stays "
        "lawvm_wrong."
    ),
    "us_dry_run_residual_oracle_boundary_space_after_source_patch": (
        "Contradiction: a source-backed replacement crosses a word boundary without a "
        "leading space (for example, `titleas`), while the OLRC after-edition restores "
        "one courtesy space. The dry-run preserves the enacted materialization and "
        "classifies only this exact one-space oracle projection as oracle_suspect; any "
        "second difference remains lawvm_wrong."
    ),
    "us_dry_run_residual_oracle_enacted_date_expansion_after_source_patch": (
        "Contradiction: a source-backed replacement names a future enactment date, "
        "while the OLRC after-edition renders the exact enacted calendar date. The "
        "dry-run preserves the source-faithful phrase and classifies only the unique "
        "typed date expansion as oracle_suspect; any second difference remains "
        "lawvm_wrong."
    ),
    "us_dry_run_residual_oracle_probable_intent_substitution": (
        "Contradiction: an OLRC amendments note explicitly records that a source "
        "substitution was executed in multiple structural locations to reflect "
        "Congress's probable intent. The dry-run preserves the typed source "
        "operation and classifies this exact comparison gap as oracle_suspect; the "
        "note never broadens replay scope."
    ),
    "us_dry_run_oracle_probable_intent_substitution": (
        "Classifier safety id for the bounded OLRC probable-intent note recognizer; "
        "the recognizer only routes typed note evidence into comparison-side "
        "classification and never grants replay authority."
    ),
    "us_dry_run_oracle_repealed_subunit_note": (
        "Classifier safety id for the bounded annual-Code repealed-subunit note "
        "recognizer; it only routes a label-matched note behind a typed REPEAL into "
        "comparison-side classification and never grants replay authority."
    ),
    "us_dry_run_surface_not_effect_execution_authorization": (
        "Invariant: the dry-run surface never authorizes actual replay — the gate is "
        "always closed (effect_execution_authorization is False)."
    ),
    "us_dry_run_window_source_not_in_archive": (
        "A requested window source (a before/after edition or a PL blob) was absent "
        "from the archive: the window is refused loudly rather than run partially."
    ),
    # --- Dry-run typed refusals: not representable at section granularity --------------
    "us_dry_run_refused_target_outside_proof_title": (
        "Refusal: an op's target lies outside the title under proof — not materialized "
        "in this window."
    ),
    "us_dry_run_refused_target_section_not_present_in_before_edition": (
        "Refusal: the target section is not present in the before edition — the op has "
        "no section text to compose onto."
    ),
    "us_dry_run_refused_structural_op_not_representable_at_section_granularity": (
        "Refusal: a structural op (e.g. a sub-section redesignation) cannot be "
        "represented at the section-text granularity the dry-run materializes."
    ),
    "us_dry_run_refused_insert_destination_occupied": (
        "Refusal: an insert-before payload names a structural sibling already "
        "occupied in the running source tree; the dry-run refuses instead of "
        "silently overwriting that node."
    ),
    "us_dry_run_renumber_occupied_destination_pending_crosswalk": (
        "When a source redesignation maps a node onto an occupied destination, the "
        "displaced source node is retained as a typed pending migration crosswalk "
        "instead of being silently dropped from the live index."
    ),
    "us_dry_run_renumber_pending_destination_crosswalk_activated": (
        "A pending redesignation crosswalk activates only after the incumbent "
        "destination node has itself moved and the source node's running text is "
        "still present; activation emits a typed migration observation."
    ),
    "us_dry_run_section_renumber_vacated_destination": (
        "A source section redesignation whose destination is vacated later in the "
        "same replay wave remains a typed migration observation and is not treated "
        "as an occupied-destination overwrite."
    ),
    "us_dry_run_refused_text_op_missing_text_patch": (
        "Refusal: a text op carries no text patch (no match/replacement) — nothing to "
        "materialize."
    ),
    "us_dry_run_refused_text_or_renumber_target_node_absent_in_before_edition": (
        "Refusal: a text-patch (strike/replace) or redesignation op named a target "
        "node — or, for a whole-section strike, a match anchor — not present in this "
        "window's before/running edition. Editing an absent node is a no-op against "
        "the before text, so it is refused (mirroring the REPEAL absent-node refusal) "
        "rather than composed as a section-tanking divergence that would corrupt a "
        "sibling op's correct materialization of the same section."
    ),
    # --- Dry-run typed refusals: target-hijacking guard (§1.1) -----------------------
    "us_dry_run_refused_insert_payload_catchline_section_mismatch": (
        "Refusal: a whole-section INSERT op's payload opens with a section-level "
        "catchline (USLM ``§ <num>.`` or Statutes-at-Large ``SEC. <num>.``) whose "
        "section number does NOT match the op's target section. The amendatory "
        "lowerer mis-routed the op — most often a Public Law section that creates an "
        "entirely separate USC section was routed onto an existing section's "
        "address. Appending the body to the named target would silently materialize "
        "another section's text under the wrong address (AGENTS.md §1.1: no silent "
        "target hijacking). Refused (never composed) so the section's other ops "
        "keep composing on the unchanged before text — the safe wrong "
        "(over-retention, never over-repeal)."
    ),
    "us_dry_run_refused_each_place_strike_exceptions_unusable": (
        "Refusal: a container-scope (whole-title / whole-chapter) each-place text "
        "patch whose structured exception list is unusable — the lowerer poisoned "
        "it (``unparsed``) or a per-section exception unit could not be located in "
        "the running section text. Applying the strike anyway could delete text the "
        "enacted exceptions protect (AIA sec 20(j)(2) lists whole sections, sub-units, "
        "and first-instance carve-outs), so the op (or its per-section application) "
        "is refused as typed — never a wrong strike (#220)."
    ),
    "us_dry_run_refused_each_place_no_applicable_section": (
        "Refusal: an owned container-scope each-place text patch has no applicable "
        "before-edition section carrying its quoted anchor (or every candidate is "
        "explicitly exempted). The operation remains visible with the considered "
        "and exempted section witness instead of disappearing as an empty fan-out."
    ),
    "us_each_place_strike_exception": (
        "ScopePredicate dimension carried on a whole-title each-place strike op "
        "(#220): the parsed AIA-sec-20(j)(2)-shape exception entries "
        "(``s:<sec>``, ``s:<sec>:<lbl>...``, ``first:``-prefixed first-instance, or "
        "the ``unparsed`` poison). The dry-run fan-out honors whole-section entries "
        "at fan-out time and sub-unit / first-instance entries span-precisely at "
        "materialization; ``unparsed`` refuses the op."
    ),
    "us_title_scope_each_place": (
        "Provenance tag on an op the lowerer re-scoped from an incidentally-"
        "resolved single target onto its enacted WHOLE-TITLE each-place strike "
        "target (the AIA sec 20(j)(1) shape: Title 35, United States Code, is "
        "amended by striking the term each place that term appears; #220). The "
        "dry-run fans the op per before-edition section carrying the anchor."
    ),
    # --- Temporal refusal: source-side effective/expiry places the op outside the window.
    "us_dry_run_deferred_op_not_yet_effective": (
        "Refusal: the instruction carries a source-side effective or expiry date that "
        "places it outside the dry-run window, so it is not composed against the "
        "after-edition snapshot."
    ),
    # --- Sunset / temporal reclassification (F2) --------------------------------------
    "us_sunset_temporary_provision_reverted_to_prior_permanent": (
        "An otherwise missing-source oracle change is explained by the expiry of a "
        "temporary provision reverting the section to its prior permanent form (the "
        "temporal layer owns it; it is not a lowering gap)."
    ),
    "us_sunset_temporal_note_present_but_reversion_unproven": (
        "A temporal/sunset note is present on the section but the reversion to a prior "
        "permanent edition could not be proven — an ambiguous temporal residual, not a "
        "reversion claim."
    ),
    "us_temporal_operation_disposition_account": (
        "Every US legal operation receives exactly one typed temporal disposition and "
        "the account retains blocked rows instead of dropping unsupported timing lanes."
    ),
    "us_temporal_operation_filter_conservation": (
        "Temporal admission retains every operation in an accepted, pending, or "
        "rejected lane and proves filter conservation instead of silently dropping "
        "unsupported timing operations."
    ),
    "us_temporal_source_missing": (
        "An operation without typed source provenance remains unresolved; source absence "
        "never defaults the operation to immediate effect."
    ),
    "us_temporal_effective_date_scheduled": (
        "A proved future effective date is recorded as scheduled at a selected as-of "
        "coordinate rather than applied early."
    ),
    "us_temporal_condition_pending": (
        "A conditional operation without a typed resolution fact remains pending and "
        "cannot acquire replay authority from source prose alone."
    ),
    "us_temporal_applicability_unresolved": (
        "An operation with scoped applicability is held pending until a typed fact proves "
        "the exact scope; a missing or false fact is retained as a residual."
    ),
    "us_temporal_temporary_expired": (
        "An operation with an exclusive expiry cutoff is classified expired at or after "
        "that cutoff unless a typed saved-case fact applies."
    ),
    "us_temporal_saved_case_overlay": (
        "A typed saved-case fact retains a temporary effect beyond expiry only within its "
        "validity horizon."
    ),
    "us_temporal_temporary_overlay_active": (
        "A temporary operation is classified active only between its typed effective and "
        "exclusive expiry coordinates."
    ),
    "us_temporal_immediate_at_enactment": (
        "A commenced operation with no future effective date or expiry is classified "
        "immediate at or after its enacted/effective coordinate."
    ),
    "us_temporal_disposition_totality": (
        "Malformed or incomplete temporal source facts remain a named unresolved record "
        "and never fall through to an unstated default."
    ),
    "us_temporal_temporary_overlay": (
        "A temporary provision is materialized as an overlay over a retained permanent "
        "background, with explicit selection and lineage evidence."
    ),
    "us_temporal_sunset_reversion_materialized": (
        "A proven sunset classification becomes a content-bearing temporary overlay whose "
        "expiry selects the permanent background and emits the lineage event witness."
    ),
    "us_temporal_overlay_content_unresolved": (
        "An overlay with missing content is withheld at materialization; no text is "
        "synthesized from an oracle or raw note."
    ),
    "us_temporal_keeper_coordinate": (
        "A keeper comparison records release-point and legal-time coordinates as separate "
        "typed evidence rather than treating a year label as a complete state."
    ),
    "us_temporal_keeper_legal_commensurability": (
        "Text comparison proceeds only when title, keeper group, legal time, scope, "
        "condition, expiry, and saved-case coordinates are equal."
    ),
    "us_temporal_keeper_incommensurate": (
        "Mismatched keeper roles, titles, or comparison groups are blocked before any "
        "oracle/text comparison is attempted."
    ),
    "us_temporal_keeper_coordinate_missing": (
        "Unknown keeper roles or otherwise incomplete coordinate evidence remain an "
        "unresolved comparison residual."
    ),
    "us_temporal_same_moment_conflict_blocked": (
        "An existing typed same-moment incompatible payload blocks temporal comparison "
        "before text equality can influence adjudication."
    ),
    "us_temporal_coordinate_date_shape": (
        "Temporal coordinate dates are accepted only as exact real YYYY-MM-DD values; "
        "malformed dates remain a named source-shape failure."
    ),
    "us_originating_work_identity": (
        "An originating Act/Public-Law work identity is content-addressed from its "
        "official source artifact and digest, never from a row ordinal or rendered text."
    ),
    "us_underlying_act_coordinate": (
        "A Public-Law effect retains the source-owned originating-work, Act key, and "
        "Act-section coordinate before any codification projection is consulted."
    ),
    "us_underlying_act_effect": (
        "Each source-complete underlying-Act effect carries its typed action and source "
        "witness in the Act coordinate plane without acquiring replay authority here."
    ),
    "us_underlying_act_replay_totality": (
        "Underlying-Act replay accounting preserves one complete or unresolved effect "
        "row for every input operation; a missing coordinate is not silently dropped."
    ),
    "us_codification_relation": (
        "A codification relation is a validity-dated, source-witnessed projection record "
        "separate from the enacted underlying-Act state."
    ),
    "us_codification_relation_unique": (
        "A source relation with one proved codified target is classified unique and keeps "
        "the target address plus its source witness."
    ),
    "us_codification_relation_ambiguous": (
        "Conflicting or one-to-many codification targets remain ambiguous with every "
        "candidate branch preserved rather than selected by iteration order."
    ),
    "us_codification_relation_unmapped": (
        "No codification target is recorded as unmapped; an absent Table III/projection "
        "row never becomes a guessed USC address."
    ),
    "us_codification_relation_uncodified": (
        "An Act section mapped only to a Statutes-at-Large note remains uncodified and "
        "does not mutate a codified USC section."
    ),
    "us_codification_relation_non_code": (
        "A non-code classification such as an appendix/editorial destination is retained "
        "as a distinct terminal relation instead of being forced into a section address."
    ),
    "us_codification_relation_validity": (
        "Codification relations carry explicit validity bounds whose date shape and order "
        "are checked before the relation enters the ledger."
    ),
    "us_codification_relation_branch_preserved": (
        "The relation ledger preserves every one-to-many and many-to-one branch and emits "
        "a complete terminal account for all source effects."
    ),
    "us_codification_usc_projection_not_authority": (
        "A parenthetical, Table III, House compilation, or USC release projection remains "
        "evidence and cannot authorize an underlying-Act mutation."
    ),
    "us_codification_checkpoint_role": (
        "Authoritative source, underlying-Act replay, House compilation aid, and USC "
        "release point are recorded as four distinct projection roles."
    ),
    "us_codification_projection_comparison": (
        "Four role checkpoints are exact only when all four have the same projection "
        "digest; equality never grants replay authority."
    ),
    "us_codification_projection_unresolved": (
        "Missing roles or differing held-out projection digests remain typed unresolved "
        "rather than rewriting underlying law to match an aid or oracle."
    ),
    # --- PL import hygiene ------------------------------------------------------------
    "us_plaw_import_unrecognized_member": (
        "A Public Law USLM member element was not a recognized importable unit — "
        "skipped with a typed finding rather than silently dropped."
    ),
    "us_plaw_import_private_law_filtered": (
        "A private law was filtered out of the public-law import (private laws are not "
        "part of the public-law corpus)."
    ),
    "us_plaw_import_duplicate_logical_locator": (
        "Two imported PL members resolved to the same logical locator — the duplicate "
        "is flagged rather than overwriting."
    ),
    "us_plaw_import_existing_content_skipped": (
        "An imported PL member's content already exists in the archive — skipped as "
        "idempotent rather than re-written."
    ),
    "us_plaw_import_unreadable_zip_member": (
        "A PLAW bulkdata zip member could not be read (truncated, CRC-failed, or "
        "otherwise corrupt) — skipped with a typed finding carrying the entry name "
        "and underlying exception, never dropped silently. The member is absent from "
        "the archive as a visible acquisition gap, not a missing-law hole."
    ),
    "us_plaw_import_archive_member_too_large": (
        "A PLAW bulkdata zip member exceeded the configured safe-read byte cap — "
        "skipped with a typed transport-cleanup receipt carrying declared size, cap, "
        "entry name, and locator rather than read into memory or silently dropped."
    ),
    # --- OLRC classification-table import hygiene ------------------------------------
    "us_classification_source_unreadable": (
        "An OLRC classification-table source document could not be read — recorded as "
        "an acquisition receipt with the source path instead of silently omitting the "
        "table."
    ),
    "us_classification_existing_content_skipped": (
        "An OLRC classification-table document already exists byte-identically in the "
        "archive and --skip-existing was enabled — skipped as idempotent acquisition "
        "cleanup rather than rewritten."
    ),
    "us_classification_unrecognized_table": (
        "An OLRC classification-table HTML filename did not match the expected "
        "usctable{N}.htm shape — skipped with a typed source-pathology receipt rather "
        "than imported under a guessed table key."
    ),
    # --- US apply / execution-authorization seam -------------------------------------
    "us_public_law_authorizes_apply": (
        "A US dry-run operation is execution-authorized only by the originating Public "
        "Law recorded on the op source; a blank source identity mints no authorization "
        "proof and remains an explicit authority gap."
    ),
    # --- Statutes-at-Large import hygiene (older public laws) -------------------------
    "us_statute_import_volume_unreachable": (
        "A Statutes-at-Large volume USLM document could not be fetched from govinfo — "
        "recorded as a typed gap rather than producing a silent missing-law hole."
    ),
    "us_statute_import_volume_unparsable": (
        "A Statutes-at-Large volume USLM document did not parse as XML — refused loudly "
        "rather than importing partial/garbled slices."
    ),
    "us_statute_import_unidentified_plaw": (
        "A volume pLaw unit lacked a parseable congress/law-number identity — skipped "
        "with a typed finding rather than mis-filed."
    ),
    "us_statute_import_private_law_filtered": (
        "A private-law unit was filtered out of the public-law import (private laws are "
        "not part of the public-law corpus)."
    ),
    "us_statute_import_duplicate_logical_locator": (
        "Two pLaw units within one volume resolved to the same logical locator — the "
        "duplicate is flagged rather than overwriting."
    ),
    "us_statute_import_existing_content_skipped": (
        "A sliced public-law unit's content already exists in the archive — skipped as "
        "idempotent rather than re-written."
    ),
    "us_statute_import_congress_meta_mismatch": (
        "A pLaw unit's <congress> meta disagreed with its authoritative <citableAs> "
        "Public-Law citation — the citation is used for the canonical locator and the "
        "discarded meta value is recorded rather than silently mis-filing the law."
    ),
    # --- USC import hygiene -----------------------------------------------------------
    "us_usc_import_unrecognized_member": (
        "A USC edition member element was not a recognized importable section — "
        "skipped with a typed finding."
    ),
    "us_usc_import_member_identity_mismatch": (
        "An imported USC member's identity (title/section) did not match its expected "
        "address — flagged rather than mis-filed."
    ),
    "us_usc_import_existing_content_skipped": (
        "A USC member's content already exists in the archive — skipped as idempotent."
    ),
    "us_usc_import_source_unreadable": (
        "A USC edition source blob could not be read/parsed at import time — refused "
        "loudly rather than imported partially."
    ),
    # --- USC release-point import hygiene (Wayback/OLRC acquisition lane) -------------
    # Acquisition-side typed skips for the release-point lane. None of these
    # authorize replay: each is a receipt over a missing/unreadable/duplicate
    # acquisition unit so the lane never disappears silently (AGENTS.md §1.8).
    "us_release_point_member_not_found": (
        "A release-point zip fetched from OLRC (via Wayback) contained no XML "
        "matching the requested USC title — the available member names are embedded "
        "so triage does not require re-fetching. The title is not silently imported "
        "from a wrong sibling member."
    ),
    "us_release_point_zip_unreadable": (
        "A release-point zip's bytes could not be parsed as a zip (truncated payload, "
        "CRC mismatch, or a Wayback HTML error page served as 200) — refused as a "
        "transport-cleanup skip rather than partially extracted."
    ),
    "us_release_point_existing_content_skipped": (
        "A release-point title's content already exists byte-identically in the "
        "archive — skipped as idempotent when --skip-existing is set; no replay "
        "authority touched."
    ),
    "us_release_point_http_error": (
        "The Wayback Machine fetch for a release-point zip returned an HTTP error "
        "(typically 404 for a PL/title pair OLRC never published or Wayback never "
        "archived). The HTTP status, reason, and URL are embedded; this is a "
        "source-pathology receipt, never silently a successful empty import."
    ),
    "us_release_point_network_error": (
        "The Wayback fetch failed at the network/DNS layer (URLError, timeout, "
        "connection reset). The URL and exception class are embedded so the gap is "
        "inspectable without re-running the fetch."
    ),
    "us_usc_release_unrecognized_member": (
        "A release-point USC XML member filename did not match the expected "
        "usc{NN}[suffix].xml shape — skipped with a typed source-pathology receipt "
        "rather than imported under a guessed title."
    ),
    "us_usc_release_member_identity_mismatch": (
        "A release-point USC XML member's title disagreed with the requested title — "
        "skipped with a typed receipt rather than filing a sibling title as the target."
    ),
    "us_usc_release_source_unreadable": (
        "A release-point USC XML source file could not be read — recorded as a typed "
        "source-pathology receipt instead of silently omitting that title."
    ),
    "us_usc_release_existing_content_skipped": (
        "A release-point USC XML title already exists byte-identically in the archive "
        "and --skip-existing was enabled — skipped as idempotent acquisition cleanup."
    ),
    # --- USC source-tree parse hygiene ------------------------------------------------
    "us_usc_subsection_parse_ambiguous": (
        "A section's sub-structure (leading (a)/(1)/(A)/(i) markers plus indent depth) "
        "did not map unambiguously to the USC address convention — emitted as a typed "
        "ambiguity finding rather than a guessed split."
    ),
    "us_usc_no_sections_found": (
        "A parsed USC title document yielded no sections — flagged (an empty parse is "
        "never silently a valid title)."
    ),
    "us_uslm_section_without_number": (
        "A USLM <section> element had no parseable section number in its <num> "
        "value attribute or text; skipped as a typed finding."
    ),
    "us_uslm_section_not_located_in_blob": (
        "A USLM XML section could not be located in the raw blob for text extraction; "
        "skipped rather than producing an empty-section parse."
    ),
    "us_uslm_node_without_num": (
        "A USLM structural element (subsection/paragraph/etc.) had no <num> child; "
        "its structural level was inferred from nesting depth but the label is unknown."
    ),
    "us_usc_duplicate_section_number": (
        "A parsed USC title carried two sections with the same number — flagged rather "
        "than one silently shadowing the other."
    ),
    "us_usc_source_credit_unparsed_public_law": (
        "A section's source-credit names a Public Law citation the witness extractor "
        "could not parse into a (congress, number) pair — surfaced rather than dropped "
        "from the witness delta."
    ),
    "us_usc_oracle_unavailable": (
        "The USC oracle edition needed to witness a window is unavailable — the check "
        "is refused rather than run against an absent oracle."
    ),
    # --- Non-positive-law title address resolution ------------------------------------
    "us_nonpositive_target_via_paren": (
        "A non-positive-law amendment's target classified-section was resolved via the "
        "parenthetical classification reference in the source credit."
    ),
    "us_nonpositive_target_via_href": (
        "A non-positive-law amendment's target was resolved via the USLM href "
        "classification link."
    ),
    "us_nonpositive_target_paren_href_agree": (
        "Both the parenthetical and the href classification references resolved to the "
        "same target — corroborated resolution."
    ),
    "us_nonpositive_target_paren_href_disagree": (
        "The parenthetical and href classification references disagreed on the target "
        "— a flagged ambiguity, never silently picking one."
    ),
    "us_nonpositive_target_via_table3": (
        "A non-positive-law amendment's act-section target was resolved through OLRC "
        "Table III's Statutes-at-Large-to-USC classification row when href and "
        "parenthetical channels were absent."
    ),
    "us_nonpositive_target_table3_href_agree": (
        "Table III and the structural href resolved the same non-positive-law target "
        "address — corroborated resolution."
    ),
    "us_nonpositive_target_table3_href_disagree": (
        "Table III and the structural href disagreed on the non-positive-law target "
        "address — neither address is chosen, and the converter href does not win."
    ),
    "us_nonpositive_target_via_act_name_table3": (
        "A named-act citation was mapped to an originating act key and then resolved "
        "through Table III to a codified non-positive-law USC section."
    ),
    "us_nonpositive_target_act_name_ambiguous": (
        "A named-act citation matched multiple possible act keys for Table III "
        "resolution — surfaced as an ambiguity instead of choosing by registry order."
    ),
    "us_nonpositive_target_unmapped": (
        "A non-positive-law amendment's target could not be mapped to a USC "
        "classified section by any channel — an unmapped finding."
    ),
    "us_nonpositive_target_note_only": (
        "A non-positive-law amendment maps only to a note (not an operative classified "
        "section) — out of the operative-section frame."
    ),
    "us_table3_loader_loaded": (
        "The optional farchive-backed Table III source was acquired and indexed; "
        "the capability boundary records the source locator and byte footing."
    ),
    "us_table3_loader_disabled": (
        "The default Table III capability was explicitly disabled by configuration; "
        "resolution remains on the safe inherit-or-refuse baseline."
    ),
    "us_table3_loader_unavailable": (
        "The optional Table III source or member was absent; the safe fallback stays "
        "available while the missing capability remains a typed acquisition outcome."
    ),
    "us_table3_loader_failed": (
        "Table III source acquisition failed at the archive boundary; the resolver "
        "falls back without hiding the named exception and source locator."
    ),
    # --- Effect scan ------------------------------------------------------------------
    "us_effect_scan_law_does_not_target_title": (
        "A scanned public law produced no effect candidates against the title under "
        "study (it does not amend that title)."
    ),
    "us_effect_scan_source_unavailable": (
        "The archive enumerated a public-law locator but could not provide its source "
        "bytes; the candidate scan records a typed acquisition residual instead of "
        "silently dropping that law."
    ),
    # --- Bench window typed skips -----------------------------------------------------
    "us_bench_window_edition_not_in_archive": (
        "A bench window marked include=true whose before/after USC editions are absent "
        "from the archive — a typed skip, never a silently-zero evaluation."
    ),
    "us_bench_window_witness_delta_empty": (
        "A bench window whose derived witness delta is empty (the after edition "
        "credits no new public law) — a typed skip, never mistaken for 'ran and found "
        "nothing'."
    ),
    # --- Measurement account ---------------------------------------------------------
    "us_measurement_compact_full_parity": (
        "The compact U.S. measurement projection preserves every full-artifact row "
        "identity, row kind, source-occurrence key, and terminal disposition; any "
        "difference blocks the measurement artifact rather than being corrected by "
        "row order."
    ),
    "us_measurement_duplicate_row_identity": (
        "A duplicate full or compact measurement row identity is a blocked census "
        "condition; dictionary projection must not collapse repeated firings into "
        "one apparently owned terminal row."
    ),
    "us_measurement_source_occurrence_span_unavailable": (
        "A measurement row lacks an explicit canonical source span, so its stable "
        "source-occurrence grouping is retained as an incomplete evidence residual "
        "rather than being assigned a positional or object-identity surrogate."
    ),
    "us_measurement_window_slice": (
        "Measurement tranches persist strict corpus-keyed half-open selections; "
        "invalid bounds or a selection whose keys do not match typed windows are "
        "blocked rather than silently clamped or reassigned."
    ),
    "us_measurement_account_merge": (
        "Measurement-account merges require matching source digests, disjoint "
        "window and row identities, and compact/full parity; a partial union stays "
        "marked incomplete until every corpus key is witnessed."
    ),
    "us_amend_operation_id_collision_witness": (
        "When one source instruction path emits distinct typed operations, each "
        "operation keeps its legal payload and receives a content-addressed witness "
        "suffix; no ordinal identity or silent member drop chooses between them."
    ),
    # --- Release-point state coordinate ----------------------------------------------
    "us_release_point_coordinate_parse": (
        "A U.S. release-point label is parsed into a congress/number pin plus an "
        "explicit Public-Law exclusion set; an invalid label remains a named source "
        "diagnostic rather than becoming a scalar maximum."
    ),
    "us_release_point_source_unavailable": (
        "A requested USLM release-point title is absent from the archive; the exact "
        "locator is retained as an acquisition residual and no after tree is used as "
        "a substitute base."
    ),
    "us_release_point_oracle_cannot_be_replay_base": (
        "A release-point coordinate carrying an oracle/after role cannot be admitted "
        "as a replay base; source role is checked before any structured comparison."
    ),
    "us_release_point_straddle_resolution": (
        "A structured release-point comparison is admitted only for one same-title "
        "base coordinate that excludes every required law and one after coordinate "
        "that incorporates them; zero, multiple, or incommensurate candidates stay "
        "typed blocked outcomes."
    ),
    "us_release_point_exclusion_account": (
        "A release-point incorporation account rejects overlap between included and "
        "excluded Public Laws and preserves exclusions as first-class source evidence."
    ),
    # --- Structured-state vertical seam ---------------------------------------------
    "us_structured_state_ir_conversion": (
        "Typed USC/USLM source nodes convert into the shared immutable IR tree while "
        "preserving source labels, exact parent-child hierarchy, locators, and "
        "conversion findings."
    ),
    "us_structured_state_source_digest_mismatch": (
        "Structured-state admission rejects source bytes whose exact digest differs "
        "from the release-point coordinate instead of substituting another edition."
    ),
    "us_structured_state_source_unavailable": (
        "A missing coordinate locator remains a typed source-unavailable residual and "
        "does not create an empty or oracle-derived structured state."
    ),
    "us_structured_state_target_title_mismatch": (
        "A structured operation must carry an explicit title coordinate matching the "
        "loaded state; a different or absent title is refused with a named finding."
    ),
    "us_structured_state_target_missing": (
        "A structured operation whose exact section or child path is absent is refused "
        "with the unresolved target path preserved rather than broadened."
    ),
    "us_structured_state_action_not_supported": (
        "An operation outside the Stage 2 typed replace/repeal/text-patch pilot stays "
        "a visible refusal and cannot acquire replay authority through a fallback."
    ),
    "us_structured_state_text_selector_unresolved": (
        "A text patch applies only when its typed selector resolves within the named "
        "node; a proved bounded end anchor is replaced inclusively while preserving "
        "the suffix, and absent, ambiguous, or unsupported bounds remain a selector "
        "residual."
    ),
    # --- Partial source/window accounting -------------------------------------------
    "us_source_account_manifestation_unavailable": (
        "Every requested U.S. source locator that cannot be read remains an explicit "
        "unavailable manifestation row with its role and locator."
    ),
    "us_source_account_partial_window": (
        "A window with complete comparison editions but missing optional/source-law "
        "bytes is marked partial and excluded from complete-window claims."
    ),
    "us_source_account_required_source_blocked": (
        "A missing required before/after source blocks comparison instead of allowing "
        "an empty or substituted edition to stand in as the base."
    ),
    "us_source_account_manifestation_relationship_unproved": (
        "A secondary official manifestation without an explicit relationship to its "
        "primary source remains an evidence residual, never an inferred fallback."
    ),
    "us_source_account_manifestation_relationship_target_unresolved": (
        "A declared official-manifestation relationship whose target source identity "
        "was not requested remains an acquisition residual; the account never treats "
        "an unknown relation target as proof of equivalence."
    ),
    # --- ClauseAST shadow migration --------------------------------------------------
    "us_clause_ast_shadow_conversion": (
        "Incumbent typed amendatory instructions are wrapped in one hierarchical "
        "ClauseAST without re-scanning prose or granting the shadow replay authority."
    ),
    "us_clause_ast_source_span_unavailable": (
        "A ClauseAST instruction lacking a typed token or byte span remains an explicit "
        "source-footing residual rather than receiving a positional identity."
    ),
    "us_clause_ast_target_unresolved": (
        "A ClauseAST node without a proved target preserves an unresolved scope and "
        "cannot broaden to a live-tree or text-similarity match."
    ),
    "us_clause_ast_shadow_parity": (
        "ClauseAST shadow target/action comparisons are recorded as exact, residual, "
        "or divergent rows against the incumbent report without rewriting either side."
    ),
    "us_clause_ast_source_order_dependency": (
        "Operations sharing a typed source group retain witnessed predecessor edges "
        "in source order for later dependency admission."
    ),
    "us_clause_ast_replay_authority_blocked": (
        "The ClauseAST shadow and its parity report are structurally prohibited from "
        "authorizing replay before parity and held-out gates are deliberately promoted."
    ),
    "us_clause_ast_source_identity_collision": (
        "Two source occurrences without a unique declared identity that have identical "
        "owned source/typed evidence are rejected as an identity collision; distinct "
        "typed ancestor context may disambiguate reused XML IDs, never a positional "
        "suffix or silent ClauseAST merge."
    ),
    "us_clause_ast_source_tree_parser": (
        "The U.S. source-tree ClauseAST parser carries parent scope, payload, temporal "
        "and source-span evidence in shadow mode without granting replay authority."
    ),
    "us_clause_ast_source_tree_parent_scope": (
        "Inherited U.S. source scope is admitted only from the typed source-tree parent "
        "carrier; live-tree lookup, text similarity, and incidental order are excluded."
    ),
    "us_clause_ast_source_tree_sibling_scope": (
        "A U.S. source 'such section' sibling lane admits one unique typed prior-sibling "
        "target, or preserves every conflicting candidate as an unresolved ClauseAST "
        "residual; source order never selects an ambiguous target."
    ),
    "us_clause_ast_source_tree_target_list": (
        "Plural U.S. source target lists preserve every typed candidate address as an "
        "unresolved ClauseAST residual; no list member is selected by order or promoted "
        "to replay authority."
    ),
    "us_clause_ast_source_tree_parenthetical_targets": (
        "An unquoted U.S. source USC parenthetical is reused through the typed citation "
        "parser: one candidate may resolve the source claim, while multiple candidates "
        "remain an explicit unresolved ClauseAST set and note citations stay residual."
    ),
    "us_clause_ast_source_tree_classification_target": (
        "A U.S. source section head that omits its USC title is admitted only when "
        "the same source section carries one typed classification title for the "
        "named section; missing or conflicting classifications remain unresolved."
    ),
    "us_clause_ast_source_tree_container_scope": (
        "A U.S. source chapter/subchapter/part chapeau carries one canonical typed "
        "container address as placement context; descendants do not inherit that "
        "container as a blanket target, and the shadow lane never grants replay "
        "authority from the scope."
    ),
    "us_clause_ast_source_tree_container_relative_target": (
        "A child section named relative to `such title` is admitted only from the "
        "title coordinate of a proved source container scope; table/editorial "
        "container prose remains unresolved and no container address is widened "
        "into a child mutation target."
    ),
    "us_clause_ast_source_tree_sibling_title": (
        "A child section named relative to `such title` is admitted only from the "
        "canonical prior-sibling title resolver; conflicting or absent titles "
        "remain typed candidate residuals, and table/editorial prose is not "
        "promoted."
    ),
    "us_clause_ast_source_tree_structural_targets": (
        "Bounded U.S. structural range/list recognizers preserve every proved child "
        "target beside the enclosing ClauseAST scope; no member is selected, widened, "
        "or lowered to replay authority in the shadow lane."
    ),
    "us_clause_ast_source_tree_source_order": (
        "Exact U.S. source siblings retain witnessed predecessor edges in source order "
        "for ClauseAST evidence; the edge never becomes replay precedence or a target "
        "selection fallback."
    ),
    "us_clause_ast_source_tree_scope_witness": (
        "Intermediate U.S. source scope text returned by the owning typed instruction "
        "iterator is retained as a witness on the ClauseAST node without re-parsing "
        "or granting target-selection authority."
    ),
    "us_clause_ast_source_tree_node_role": (
        "A U.S. source-tree node is typed as a target claim only when it owns an "
        "amendatory action or explicit target; structural wrappers remain visible "
        "scope containers and are not counted as failed target claims."
    ),
    "us_clause_ast_source_tree_named_act_unresolved": (
        "A source-owned named-Act section citation whose Table III/registry lane "
        "cannot prove a USC destination remains a typed ClauseAST residual; the "
        "amending Public Law classification row cannot hijack that Act target."
    ),
    "us_clause_ast_source_tree_named_act_uncodified": (
        "A source-owned named-Act section citation carrying a typed U.S.C. note "
        "witness remains an uncodified ClauseAST residual; no codified USC target "
        "is minted from the note citation."
    ),
    "us_clause_ast_source_tree_named_act_ambiguous": (
        "A source-owned named-Act citation whose grounded Act-name relation is "
        "ambiguous remains a typed ClauseAST residual with no selected USC "
        "destination."
    ),
    "us_clause_ast_source_tree_named_act_unmapped": (
        "A source-owned named-Act citation whose typed codification channels yield "
        "no mapped USC destination remains an explicit unmapped ClauseAST "
        "residual rather than a guessed target."
    ),
    "us_clause_ast_source_tree_invariant": (
        "The observation-only U.S. source-tree carrier conserves target/span counts "
        "and validates parent, child, dependency, identity, and source-artifact edges; "
        "invalid structure fails with a named residual rather than being repaired."
    ),
    "us_clause_ast_exception_set_unresolved": (
        "An unreadable source exception set remains a typed ClauseAST residual and is "
        "never converted into an unconditional mutation scope."
    ),
    "us_clause_ast_fanout_scope_projection": (
        "A source clause that fans into multiple incumbent operations retains its source "
        "parent and payload evidence without selecting a fanout target by position."
    ),
    "us_clause_ast_shadow_census": (
        "The ClauseAST shadow census conserves source-tree nodes, target-resolution "
        "states, dependencies, residuals, and parity rows without declaring a held-out "
        "threshold or granting replay authority."
    ),
    "us_clause_ast_shadow_duplicate_source_node": (
        "Repeated source-node identities remain an explicit census residual; the shadow "
        "aggregate never deduplicates them into an inflated unique denominator."
    ),
    "us_clause_ast_shadow_held_out_gate": (
        "The ClauseAST held-out gate admits only a unique, conserving source-occurrence "
        "census that reaches the declared integer target-resolution threshold; a pass "
        "is evidence only and cannot authorize replay."
    ),
    "us_clause_ast_shadow_held_out_gate_blocked": (
        "Duplicate, non-conserving, undersized, or below-threshold ClauseAST shadow "
        "accounts remain explicitly blocked rather than being promoted by a ratio or "
        "iteration-order accident."
    ),
    # --- Structured execution/dependency seam ---------------------------------------
    "us_structured_state_occupied_destination": (
        "Structured insert, renumber, or move operations refuse an occupied named "
        "destination rather than overwriting an existing legal node."
    ),
    "us_structured_state_relabel_migration": (
        "A same-parent structured relabel records its source-to-destination identity "
        "migration on the landed write receipt and refuses cross-parent rekeying."
    ),
    "us_structured_state_move_destination": (
        "A structured move removes and inserts one witnessed subtree through core "
        "tree operations, preserving the destination and migration receipt."
    ),
    "us_structured_state_dependency_unresolved": (
        "A structured successor presented before its proved source predecessor is "
        "refused with a dependency finding instead of being reordered by iteration."
    ),
    "us_structured_state_clause_ast_dependency": (
        "A typed ClauseAST operation edge is projected into a non-authorizing "
        "StructuredDependency carrier only when both endpoints are operations."
    ),
    "us_structured_state_clause_ast_dependency_rejected": (
        "Missing, non-operation, duplicate, or otherwise invalid ClauseAST "
        "dependency endpoints remain structured findings instead of disappearing."
    ),
    "us_structured_state_child_append": (
        "A source-witnessed host-only structural insert unwraps exactly one typed "
        "child and appends it through core tree operations with an occupied-path "
        "check and a landed receipt."
    ),
    "us_structured_state_child_append_rejected": (
        "A host-only structural insert whose child payload, parent kind, or source "
        "order is not proved remains a typed refusal instead of widening to the host."
    ),
    "us_structured_state_payload_projection": (
        "A structural quotedContent carrier is projected to exactly one typed child "
        "or SECTION payload for INSERT or REPLACE only when the source kind exactly "
        "matches the named destination kind; multi-child carriers remain refused."
    ),
    "us_structured_state_parent_text_composition": (
        "A child TEXT_PATCH, REPLACE, INSERT, REPEAL, or MOVE may project its exact "
        "normalized descendant surface into the source-owned section aggregate only "
        "through a validated recovery path whose old surface occurs uniquely."
    ),
    "us_structured_state_parent_text_composition_unresolved": (
        "An ambiguous or unwitnessed section aggregate composition remains a typed "
        "structured refusal instead of selecting a first matching parent surface; "
        "an absent aggregate is kept as a visible non-authorizing residual."
    ),
    "us_structured_state_parent_text_composition_partial_source": (
        "A section whose text is only a typed partial or non-composable source witness "
        "emits a visible non-authorizing observation and does not invent an aggregate "
        "projection."
    ),
    "us_structured_state_apply_seam_rejected": (
        "A structured candidate rejected by the universal apply seam remains a "
        "typed refusal with its invariant rejection codes instead of being returned "
        "as a bare state or silently dropped."
    ),
    "us_structured_state_apply_noop": (
        "A content-identical structured materialization is recorded as an explicit "
        "idempotent no-op through the universal apply outcome carrier, without "
        "inventing a landed write or coverage claim."
    ),
    "us_structured_state_parity": (
        "A structured replay root is compared to an independently acquired after "
        "release only after a proved source-digest straddle; exact and divergent "
        "changed paths remain evidence and never rewrite replay."
    ),
    "us_structured_state_parity_blocked": (
        "A structured after comparison is blocked when the release-point straddle "
        "is missing, incommensurate, or digest-mismatched instead of using oracle "
        "state as a replay base or fallback."
    ),
    "us_structured_state_parity_source_footing_projection": (
        "Structured after parity compares legal-state structure after removing only "
        "source locator/digest/year metadata; source-coordinate evidence remains "
        "separately checked and is never treated as legal text."
    ),
    "us_structured_state_release_point_pilot": (
        "A release-point pilot records a typed source-to-state structured parse, apply, "
        "and after-release comparison without authorizing replay or treating the after "
        "release as the base state."
    ),
    "us_structured_state_release_point_pilot_blocked": (
        "A missing, ambiguous, or incommensurate release-point straddle blocks the "
        "structured comparison before an after-release state can be used as a base."
    ),
    "us_structured_state_release_point_pilot_refused": (
        "A refused typed structured operation remains a visible pilot residual and "
        "cannot be hidden by after-release parity or an oracle-derived replacement."
    ),
    # --- Classifier admission and source-manifestation adjudication ---------------
    "us_classifier_admission_matrix": (
        "The U.S. oracle/codification projection inventory is an explicit evidence "
        "matrix containing a proposition, bounded transformation, primary witness, "
        "positive and nearest replay-bug canaries, a falsifier, held-out result, "
        "maximum claim, and forbidden uses; the matrix never authorizes replay."
    ),
    "us_classifier_rule_uninventoried": (
        "A comparison classifier without an admission-matrix row remains an "
        "unexplained residual and cannot be promoted into the oracle-suspect lane."
    ),
    "us_classifier_canary_missing": (
        "A classifier admission row missing a required positive, nearest replay-bug, "
        "or falsifier canary stays held out rather than inheriting authority from a "
        "nearby rule."
    ),
    "us_classifier_canary_expectation_failed": (
        "A classifier canary whose typed rule or expected disposition does not match "
        "its matrix row is rejected as an admission proof."
    ),
    "us_classifier_nearest_replay_bug_canary_not_rejected": (
        "A classifier that accepts its nearest replay-bug canary is measured as a "
        "false accept and held out, even when a positive example closes."
    ),
    "us_classifier_falsifier_canary_not_rejected": (
        "A classifier that accepts its falsifier canary remains held out and cannot "
        "be promoted by aggregate oracle overlap."
    ),
    "us_classifier_projection_complete_residual_not_closed": (
        "A proposed comparison transformation that does not close the complete "
        "residual remains unresolved instead of being typed oracle_suspect."
    ),
    "us_classifier_compact_full_parity_unproved": (
        "Classifier admission is withheld until compact and full measurement "
        "projections preserve exact row identities and dispositions."
    ),
    "us_classifier_replay_authority_blocked": (
        "Classifier and source-manifestation evidence carries an explicit blocked "
        "replay/execution authority and cannot mint or widen a legal operation."
    ),
    "us_source_truncated_payload_source_manifestation": (
        "A source-truncated payload is attributed to the source manifestation only "
        "when a related official manifestation is available and complete."
    ),
    "us_source_truncated_payload_extractor": (
        "A related official manifestation can classify extractor truncation only "
        "when the typed extractor phase, not the source, owns the lost continuation."
    ),
    "us_source_truncated_payload_selector": (
        "A source-truncated payload with a typed selector error remains a selector "
        "residual and cannot be laundered into an editorial oracle classification."
    ),
    "us_source_truncated_payload_compound": (
        "A missing sibling/member in a compound source operation is retained as a "
        "compound omission rather than blamed on an official source manifestation."
    ),
    "us_source_truncated_payload_other_event_oracle_content": (
        "Oracle continuation owned by another typed event is kept separate from "
        "source-manifestation and extractor truncation."
    ),
    "us_source_truncated_payload_unresolved": (
        "A source-truncation comparison without a complete bounded owner remains an "
        "unresolved typed residual."
    ),
    "us_source_truncated_payload_manifestation_relationship_unproved": (
        "An alternate official manifestation without an explicit relationship to "
        "the primary source cannot prove a truncation or replace the replay base."
    ),
    # --- Apply receipt contract (§2.3 / §4 WriteReceipt divergence-naming) -------------
    "us_section_redesignate_relabel": (
        "A US RENUMBER (redesignation) op's per-op WriteReceipt bound_target_path "
        "(source label) vs landed_primary_path (destination label) divergence is the "
        "typed named migration for a section/unit redesignation — stamped on the "
        "section-text-granularity receipt's migration_rule_ids by "
        "us_federal.us_write_receipts.emit_us_op_receipt so the §1.6 unstated-migration "
        "invariant's identity migration has a named owner (mirrors SE's "
        "se_renumber_relabel and NO's no_section_renumber_relabel). Heuristic: US is "
        "the algorithmic frontier and redesignation-as-relabel is a believed editorial "
        "convention the OLRC could render differently."
    ),
    "us_amend_definition_body_anchor_occurrence": (
        "Typed definitions-heading and chapeau evidence selects the definition body "
        "occurrence for a duplicate anchor; ordinary definitions and other headings "
        "retain occurrence zero."
    ),
    "us_amend_flat_section_paragraphs_to_read": (
        "A flat section-level plural paragraph amend-to-read is lowered as one typed "
        "replacement per named paragraph, preserving the unmentioned introduction."
    ),
    "us_amend_paragraph_body_anchor_occurrence": (
        "A typed paragraph-heading sibling proves that an unqualified duplicate insert "
        "belongs to the paragraph body rather than its heading."
    ),
    "us_amend_redesignate_strike_insert_compound": (
        "The ordered redesignation plus 'in that subunit' strike/insert grammar emits "
        "an atomic renumber-then-patch group targeted at the destination node."
    ),
    "us_amend_relative_container_title_scope": (
        "A title-only typed container plus a direct 'of such title' section chapeau "
        "proves the relative section target without broadening richer containers."
    ),
    "us_amend_roman_subunit_explicit_scope_preserved": (
        "A source-owned explicit roman subsection/paragraph path is preserved through "
        "target normalization instead of falling back to section-wide matching."
    ),
    "us_amend_strike_insert_through_tail_duplicate_for_the": (
        "One adjacent duplicated 'for the' in a typed through-tail endpoint is a named "
        "source normalization; repeated or non-adjacent occurrences remain residual."
    ),
    "us_amend_target_sentence_parent_scope": (
        "A typed first-sentence-of-paragraph chapeau owns the paragraph target while "
        "the sentence ordinal remains evidence rather than positional identity."
    ),
    "us_amend_technical_amendment_override": (
        "A typed technical-amendment payload replaces the exact superseded earlier "
        "repeal/renumber pair and never applies both source waves."
    ),
    "us_amendatory_application_beginning_scope": (
        "A typed 'amendments ... shall apply beginning on' sibling supplies the "
        "absolute effective date to its structural descendants only."
    ),
    "us_amendatory_effective_as_of_after_enactment": (
        "The temporal grammar owns relative 'effective as of' commencement and sunset "
        "forms before lowering; replay consumes only the typed date."
    ),
    "us_amendatory_named_act_subunit_scope_unproven": (
        "A named-Act/Table-III root does not authorize an unproved separately stated "
        "codified child; the child remains a strict-rejectable residual."
    ),
    "us_amendatory_sibling_subsection_effective_scope": (
        "A typed 'this subsection' effective-date sibling fans its date only to "
        "amendatory descendants under the same structural parent."
    ),
    "us_amendatory_technical_amendment_override_unresolved": (
        "Malformed or conflicting technical-amendment payloads remain visible as a "
        "strict-rejectable finding and never mint a fallback operation."
    ),
    "us_dry_run_refused_sentence_parent_anchor_ambiguous_after_prior_patch": (
        "A sentence-parent anchor that cannot be uniquely mapped after a prior patch "
        "is refused rather than selected by first-occurrence order."
    ),
    "us_dry_run_refused_technical_amendment_override_unproven": (
        "A dry-run technical-amendment override without the exact prior source pair "
        "stays visible and un-applied as a typed refusal."
    ),
    "us_dry_run_residual_oracle_case_projection_after_source_patch": (
        "A typed source patch whose only annual-Code difference is case is classified "
        "as an oracle projection without case-folding replay text."
    ),
    "us_dry_run_residual_oracle_created_section_dash_projection": (
        "A same-wave inserted section whose only comparison delta is a witnessed dash "
        "rendering remains source-faithful and oracle-suspect."
    ),
    "us_dry_run_section_renumber_same_wave_inserted_section": (
        "A uniquely earlier whole-section INSERT may carry its typed body across a "
        "same-wave vacant section renumber, with migration evidence."
    ),
    "us_dry_run_structural_parent_override_full_subtree": (
        "A typed structural-end parent override preserves the complete transient span "
        "for later same-parent patches without re-splitting stale source children."
    ),
    "us_nonpositive_named_act_citation": (
        "A non-positive-law named-Act citation is retained as a typed citation finding "
        "and cannot authorize a codified target or replay mutation."
    ),
}

# rule_id -> confidence tier. Amendatory lowering + dry-run text-mismatch are
# heuristic (a believed lowering/editorial convention the OLRC could render
# differently); the structural/refusal/import/skip facts are certain.
_US_RULE_CONFIDENCE: dict[str, str] = {
    "us_amend_strike_insert": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_structural_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_unquoted_reference": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_unquoted_section_list": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_contextual_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_contextual_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_reconstituted_target_label": US_CONFIDENCE_HEURISTIC,
    "us_amend_to_read_typed_child_scope": US_CONFIDENCE_CERTAIN,
    "us_amend_strike_insert_tail": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_tail_punctuation_word": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_tail": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_tail_payload": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_tail_end_punctuation": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_structural_end": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_structural_end_multi_child": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_redesignate_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_quoted_content": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_before_quoted_content": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_quoted_at_end": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_quoted_at_end_subunit": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_second_period_at_end": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_unquoted_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_before_unquoted_item_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_unquoted_item_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_item_relating_determiner_normalized": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_structural_unit_list_partial_payload": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_structural_unit_range_partial_payload": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_tail_subsection_end_payload": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_tail_subsection_end_quoted": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_before_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_punct_after_quoted": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_structural_unit_list": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_insert_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_redesignate_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_text_replace_explicit_occurrence": US_CONFIDENCE_HEURISTIC,
    "us_amend_relative_plural_section_target": US_CONFIDENCE_HEURISTIC,
    "us_amend_target_title_from_plaw_metadata": US_CONFIDENCE_HEURISTIC,
    "us_amend_target_explicit_subunit_scope": US_CONFIDENCE_CERTAIN,
    "us_amend_plaw_metadata_scope_conflict": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_recovered_text_anchor_apostrophe_variant": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_idempotent_text_insert_already_present": US_CONFIDENCE_HEURISTIC,
    "us_apply_content_identical_text_noop": US_CONFIDENCE_CERTAIN,
    "us_dry_run_insert_after_node_before_unlabeled_tail": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_refused_append_selector_shape": US_CONFIDENCE_CERTAIN,
    "us_amend_relative_sibling_title_scope": US_CONFIDENCE_HEURISTIC,
    "us_amend_add_at_end": US_CONFIDENCE_HEURISTIC,
    "us_amend_add_at_end_punctuation": US_CONFIDENCE_HEURISTIC,
    "us_amend_add_at_end_new_sections": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_at_end_new_subunit": US_CONFIDENCE_HEURISTIC,
    "us_amend_to_read": US_CONFIDENCE_HEURISTIC,
    "us_amend_to_read_quoted_target_prefix": US_CONFIDENCE_HEURISTIC,
    "us_amend_as_follows": US_CONFIDENCE_HEURISTIC,
    "us_amend_to_read_source_catchline_projection": US_CONFIDENCE_HEURISTIC,
    "us_amend_act_section_reference_mapping": US_CONFIDENCE_HEURISTIC,
    "us_amend_repeal": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_range": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_range_through_typo": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_range_comma_connector": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_bare_added_by_lineage": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_pairs": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_mixed_list": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_explicit_parent_context": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_operand_descriptor": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_compound_chain": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_nested_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_paired_parent_context": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_each_parent_context": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_table": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_range_roman": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_section": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_chapter": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_subchapter": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_such": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_chapter_analysis_strike": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_chapter_analysis_redesignate": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_sentence_redesignate": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_section_number_strike": US_CONFIDENCE_HEURISTIC,
    "us_amend_repeal_section_number": US_CONFIDENCE_CERTAIN,
    "us_amend_local_effective_date_reference": US_CONFIDENCE_CERTAIN,
    "us_amendatory_applicability_at_enactment": US_CONFIDENCE_CERTAIN,
    "us_amend_insert_node_before_unit": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_node_before_prefix": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_node_after_such": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_node_after_consisting": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_unquoted_item_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_conditional_no_force_or_effect_scope": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_quoted_item_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_after_quoted_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_end_punctuation_prefix": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_end_punctuation_structural": US_CONFIDENCE_HEURISTIC,
    "us_amend_normalize_structural_quote_markers": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_structural_quote_marker_normalized": US_CONFIDENCE_HEURISTIC,
    "us_amend_target_inherited_from_prior_sibling": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_prior_sibling_target_ambiguous": US_CONFIDENCE_CERTAIN,
    "us_amend_cross_act_effective_date_resolved": US_CONFIDENCE_CERTAIN,
    "us_amendatory_cross_act_effective_date_resolved": US_CONFIDENCE_CERTAIN,
    "us_amend_codification_text_from_underlying_act": US_CONFIDENCE_CERTAIN,
    "us_amendatory_codification_body_source_unavailable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_heading_replace_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_named_act_target_unresolved": US_CONFIDENCE_CERTAIN,
    "us_amendatory_strike_insert_structural_unit_list_payload_unresolved": US_CONFIDENCE_CERTAIN,
    "us_amendatory_strike_punct_after_quoted_unrecognized": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_insert_action_prose": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_explicit_text_occurrence": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_both_places": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_refused_conflicting_whole_section_inserts_same_target": US_CONFIDENCE_CERTAIN,
    "us_dry_run_refused_insert_destination_occupied": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_renumber_occupied_destination_pending_crosswalk": US_CONFIDENCE_CERTAIN,
    "us_dry_run_renumber_pending_destination_crosswalk_activated": US_CONFIDENCE_CERTAIN,
    "us_dry_run_section_renumber_vacated_destination": US_CONFIDENCE_CERTAIN,
    "us_dry_run_preserved_run_in_parent_marker": US_CONFIDENCE_CERTAIN,
    "us_dry_run_renumber_run_in_marker_projection": US_CONFIDENCE_CERTAIN,
    "us_dry_run_renumber_source_parent_path_identity_rekey": US_CONFIDENCE_CERTAIN,
    "us_dry_run_source_parent_path_body_projection": US_CONFIDENCE_CERTAIN,
    "us_dry_run_residual_heading_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_duplicate_section_label": US_CONFIDENCE_CERTAIN,
    "us_amend_insert_punct_word_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_compound_punctuation_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_compound_punctuation_insert_unresolved": US_CONFIDENCE_CERTAIN,
    "us_amendatory_designation_anchor_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_designation_anchor_insert_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_sentence_anchor_insert_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_flush_sentence_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_flush_matter_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_terminal_punctuation_strike_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_positional_word_strike_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_sentence_redesignate_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_heading_capitalization_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_following": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_range_cross_kind": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_multi_kind_pairs": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_ordinal_dropped": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_compound_held_out": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_ordering_held_out": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit_ordinal_dropped": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit_list": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit_mixed_range_list": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit_explicit_parent_context": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_structural_unit_range": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_structural_unit_range": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_insert_structural_unit_range_payload_unresolved": US_CONFIDENCE_CERTAIN,
    "us_amend_strike_structural_unit_range_through_typo": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_compound_held_out": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_compound_other_action_held_out": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_node_after_unit": US_CONFIDENCE_HEURISTIC,
    "us_amend_target_title_scope_insert_node_after": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_node_explicit_subunit_scope": US_CONFIDENCE_CERTAIN,
    "us_amend_insert_after_table_of_sections": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_end_punctuation": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_end_punctuation": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_punctuation_word": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_punct_word_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_punct_after_dash": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_materialized_text_mismatch_with_oracle": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_section_partition_overlap": US_CONFIDENCE_CERTAIN,
    "us_dry_run_residual_source_truncated_payload": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_olrc_grammar_cleanup": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_repealed_subunit_note": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_retained_title_scope_strike": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_cross_reference_rekey": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_act_section_reference_rekey": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_act_section_reference_typo": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_act_section_insert_catchline_rekey": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_typed_insert_usc_reference_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_typed_insert_quote_wrapper_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_typed_subsection_catchline_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_typed_child_codified_reference_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_section_catchline_body_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_citation_suffix_cleanup": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_subsection_heading_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_redesignated_subsection_catchline_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_retained_source_text_patch": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_punctuation_after_source_patch": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_probable_intent_substitution": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_oracle_probable_intent_substitution": US_CONFIDENCE_CERTAIN,
    "us_dry_run_oracle_repealed_subunit_note": US_CONFIDENCE_CERTAIN,
    "us_dry_run_recovered_bare_leaf_target_via_unique_suffix_match": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_target_recovery_duplicate_observation": US_CONFIDENCE_CERTAIN,
    "us_dry_run_recovered_subsection_target_via_case_normalized_label": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_recovered_subsection_target_via_intervening_source_container": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_recovered_subsection_target_via_source_parent_path": US_CONFIDENCE_CERTAIN,
    "us_dry_run_recovered_paragraph_target_via_source_parent_path": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_recovered_compound_section_child_scope": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_recovered_text_anchor_article_variant": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_deferred_amend_to_read": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_unrecognized_redesignate_shape": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_unrecognized_form": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_insert_after_missing_operands": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_dashed_section_insert_missing_proof": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_after_punctuation_tail_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_insert_after_table_of_sections_missing_catchline": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_contextual_strike_insert_unparsed": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_quoted_at_end_subunit_unparsed": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_no_quoted_anchor": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_duplicate_punctuation_unrecognized": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_second_period_at_end_unrecognized": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_punct_after_dash_unrecognized": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_insert_missing_operands": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_insert_unquoted_reference_unparsed": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_insert_unquoted_section_list_unparsed": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_add_at_end_missing_payload": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_amend_to_read_missing_payload": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_tail_strike_insert_missing_operands": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_chapter_analysis_ordinal_strike": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_end_punct_insert_no_quoted_capture": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_chapter_analysis_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_chapter_table_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_structural_container_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_subchapter_insert_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_subpart_insert_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_unanchored_subsection_range_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_subsection_range_insert_not_section_representable": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_nested_anchor_section_insert": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_nested_anchor_section_insert_not_representable": US_CONFIDENCE_HEURISTIC,
    "us_amend_insert_nested_section_after_host": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_insert_after_table_of_sections": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_end_punct_strike_insert_regex_miss": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_punct_word_unrecognized": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_strike_punct_word_anchor_compound": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_table_redesignate_ambiguous_title": US_CONFIDENCE_HEURISTIC,
    "us_nonpositive_target_via_paren": US_CONFIDENCE_HEURISTIC,
    "us_nonpositive_target_via_href": US_CONFIDENCE_HEURISTIC,
    "us_sunset_temporary_provision_reverted_to_prior_permanent": US_CONFIDENCE_HEURISTIC,
    "us_temporal_operation_disposition_account": US_CONFIDENCE_CERTAIN,
    "us_temporal_source_missing": US_CONFIDENCE_CERTAIN,
    "us_temporal_effective_date_scheduled": US_CONFIDENCE_CERTAIN,
    "us_temporal_condition_pending": US_CONFIDENCE_HEURISTIC,
    "us_temporal_applicability_unresolved": US_CONFIDENCE_HEURISTIC,
    "us_temporal_temporary_expired": US_CONFIDENCE_CERTAIN,
    "us_temporal_saved_case_overlay": US_CONFIDENCE_HEURISTIC,
    "us_temporal_temporary_overlay_active": US_CONFIDENCE_CERTAIN,
    "us_temporal_immediate_at_enactment": US_CONFIDENCE_CERTAIN,
    "us_temporal_disposition_totality": US_CONFIDENCE_CERTAIN,
    "us_temporal_temporary_overlay": US_CONFIDENCE_CERTAIN,
    "us_temporal_sunset_reversion_materialized": US_CONFIDENCE_HEURISTIC,
    "us_temporal_overlay_content_unresolved": US_CONFIDENCE_CERTAIN,
    "us_temporal_keeper_coordinate": US_CONFIDENCE_CERTAIN,
    "us_temporal_keeper_legal_commensurability": US_CONFIDENCE_CERTAIN,
    "us_temporal_keeper_incommensurate": US_CONFIDENCE_CERTAIN,
    "us_temporal_keeper_coordinate_missing": US_CONFIDENCE_HEURISTIC,
    "us_temporal_same_moment_conflict_blocked": US_CONFIDENCE_CERTAIN,
    "us_temporal_coordinate_date_shape": US_CONFIDENCE_CERTAIN,
    "us_originating_work_identity": US_CONFIDENCE_CERTAIN,
    "us_underlying_act_coordinate": US_CONFIDENCE_CERTAIN,
    "us_underlying_act_effect": US_CONFIDENCE_CERTAIN,
    "us_underlying_act_replay_totality": US_CONFIDENCE_CERTAIN,
    "us_codification_relation": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_unique": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_ambiguous": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_unmapped": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_uncodified": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_non_code": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_validity": US_CONFIDENCE_CERTAIN,
    "us_codification_relation_branch_preserved": US_CONFIDENCE_CERTAIN,
    "us_codification_usc_projection_not_authority": US_CONFIDENCE_CERTAIN,
    "us_codification_checkpoint_role": US_CONFIDENCE_CERTAIN,
    "us_codification_projection_comparison": US_CONFIDENCE_CERTAIN,
    "us_codification_projection_unresolved": US_CONFIDENCE_CERTAIN,
    "us_section_redesignate_relabel": US_CONFIDENCE_HEURISTIC,
    "us_amend_definition_body_anchor_occurrence": US_CONFIDENCE_HEURISTIC,
    "us_amend_flat_section_paragraphs_to_read": US_CONFIDENCE_HEURISTIC,
    "us_amend_paragraph_body_anchor_occurrence": US_CONFIDENCE_HEURISTIC,
    "us_amend_redesignate_strike_insert_compound": US_CONFIDENCE_HEURISTIC,
    "us_amend_relative_container_title_scope": US_CONFIDENCE_HEURISTIC,
    "us_amend_roman_subunit_explicit_scope_preserved": US_CONFIDENCE_HEURISTIC,
    "us_amend_strike_insert_through_tail_duplicate_for_the": US_CONFIDENCE_HEURISTIC,
    "us_amend_target_sentence_parent_scope": US_CONFIDENCE_HEURISTIC,
    "us_amend_technical_amendment_override": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_application_beginning_scope": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_effective_as_of_after_enactment": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_named_act_subunit_scope_unproven": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_sibling_subsection_effective_scope": US_CONFIDENCE_HEURISTIC,
    "us_amendatory_technical_amendment_override_unresolved": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_refused_sentence_parent_anchor_ambiguous_after_prior_patch": US_CONFIDENCE_CERTAIN,
    "us_dry_run_refused_technical_amendment_override_unproven": US_CONFIDENCE_CERTAIN,
    "us_dry_run_residual_oracle_case_projection_after_source_patch": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_residual_oracle_created_section_dash_projection": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_section_renumber_same_wave_inserted_section": US_CONFIDENCE_HEURISTIC,
    "us_dry_run_structural_parent_override_full_subtree": US_CONFIDENCE_HEURISTIC,
    "us_nonpositive_named_act_citation": US_CONFIDENCE_HEURISTIC,
}

class USConfidenceClassificationError(KeyError):
    """A cataloged US rule id has no explicit confidence classification.

    Raised by :func:`us_confidence` when asked about a rule id that IS in the
    believed-spec catalog (``_US_RULE_SPECS``) but is neither registered as
    ``heuristic`` (``_US_RULE_CONFIDENCE``) nor implied-``certain`` by virtue of
    being cataloged-and-not-heuristic. This is structurally impossible while the
    two maps agree, but the named error makes a future drift between them a loud,
    distinct failure rather than a silent optimistic default to ``certain``.
    """


def us_confidence(rule_id: str) -> str:
    """Confidence tier for a cataloged US rule id — fail loud on an uncataloged id.

    The ``certain`` tier is the *complement* of the explicitly-``heuristic`` set
    WITHIN the believed-spec catalog: a cataloged rule that is not registered as
    heuristic is certain by construction. An UNcataloged rule id (one absent from
    ``_US_RULE_SPECS``) is NOT silently treated as ``certain`` — that would let a
    typo or a never-classified new rule masquerade as a maximum-confidence
    structural fact. It raises :class:`USConfidenceClassificationError` so the
    caller (the ledger adapter) routes it through the explicit ``legacy_unknown``
    sentinel for uncataloged rules instead of inheriting the optimistic default.

    Callers that already know a rule is cataloged (the adapter gates on
    ``rule["cataloged"]``) never hit the raise; the raise is the fail-loud guard
    for the optimistic-default-on-miss trap.
    """
    if rule_id in _US_RULE_CONFIDENCE:
        return _US_RULE_CONFIDENCE[rule_id]
    if rule_id in _US_RULE_SPECS:
        # Cataloged and not registered-heuristic => certain by complement.
        return US_CONFIDENCE_CERTAIN
    raise USConfidenceClassificationError(
        f"us_confidence({repr(rule_id)}): rule id is neither in the heuristic confidence "
        f"map nor in the believed-spec catalog (_US_RULE_SPECS) — refusing to default "
        f"to {US_CONFIDENCE_CERTAIN!r}. An uncataloged rule must be routed through the "
        f"explicit 'legacy_unknown' sentinel, not silently assumed most-confident."
    )
