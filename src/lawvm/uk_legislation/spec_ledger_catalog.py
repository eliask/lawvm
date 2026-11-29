"""UK believed_spec catalog — one-line falsifiable hypotheses per witness rule.

This is Stream B's standalone catalog, kept apart from ``spec_ledger.py`` so the
UK rule-spec prose can grow without colliding with the neutral core / FI adapter.
A guarded adapter in ``spec_ledger.py`` imports ``_UK_RULE_SPECS`` and feeds it as
the catalog when building a ``-j uk`` ledger.

Each value is a one-line ``believed_spec`` in the same voice as ``_FI_RULE_SPECS``
(see ``spec_ledger.py``): a concrete, falsifiable statement of what the
transformation *asserts about UK legislative semantics*. The prose is grounded in
the rule's actual emission behavior in ``src/lawvm/uk_legislation/``; where a rule
corresponds to a drafting convention named in
``notes/UK_OFFICIAL_DRAFTING_SOURCE_LEDGER.md`` (OPC Drafting Guidance Part 6
amendment grammar, temporal/commencement Parts 6.8/10.6/10.7, the manual-frontier
ambiguity lane) the hypothesis is phrased to match that convention.

Keys are the *string values* of the ``*_RULE_ID`` constants (the value that lands
in an op's ``witness_rule_id``), not the Python identifier names.

Coverage scope (kept honest; see ``tests/test_spec_ledger_uk_catalog.py``):

* Every module-level ``*_RULE_ID`` *string constant* declared in the
  ``uk_legislation`` package is cataloged here.
* The full ``uk_manual_frontier_*`` family of literal classification ids is
  cataloged here.
* **Not** cataloged (documented, not faked): rule ids that are *dynamically
  constructed* at emission time and so cannot be statically enumerated —
    - ``uk_execution_authorization_{lane}_*`` / ``..._replay_adjudication_{bucket}``
      (``execution_authorization.py``: lane/bucket-parameterized),
    - ``uk_repeal_semantics_*`` phrase/effect-family ids
      (``repeal_semantics_witnesses.py``: ``f"uk_repeal_semantics_{family}"`` etc.),
    - ``<base_RULE_ID>_unresolved`` suffix variants synthesized in
      ``effect_table_lowering.py`` from a cataloged base.
  The static prefixes of these families are recorded in
  ``_UK_DYNAMIC_RULE_ID_PREFIXES`` so the coverage guard can exclude them
  deliberately rather than silently.
"""
# (prefix + runtime suffix). The guard excludes any discovered id matching a
# prefix here from the coverage requirement, and asserts the prefix is real.
_UK_DYNAMIC_RULE_ID_PREFIXES: tuple[str, ...] = (
    "uk_execution_authorization_",
    "uk_repeal_semantics_",
)

# Suffix appended at emission time to a cataloged base rule id when a lowered
# text/structural op could not be resolved against the live tree.
_UK_DYNAMIC_RULE_ID_SUFFIXES: tuple[str, ...] = (
    "_unresolved",
)

_UK_RULE_SPECS: dict[str, str] = {
    "uk_fixed_term_expiry.explicit_date_v1":
        "A UK whole-law clause that names this Act, Order, instrument, or regulation and gives exactly one explicit calendar date after an owned expiry marker emits a proof-carrying statute validity bound; scoped, duration, event-relative, bare-date, invalid, and conflicting forms remain typed residuals.",
    "uk_replay_text_patch_preimage_chain_blocked":
        "A same-target UK text-patch preimage graph with branching or a cycle is conserved as blocking evidence; replay never chooses its result from caller input order.",
    "uk_transition_graph_enactment_date_unavailable":
        "A UK transition-graph bundle without one unique valid enacted XML date records a source-pathology residual and withholds the commencement axis instead of deriving a date from the statute id.",
    "uk_transition_graph_undated_operation_withheld":
        "UK operations without a resolved effective date remain conserved in the transition-graph bundle but are withheld from point-in-time materialization rather than assigned to every date.",
    "uk_pdf_replay_base.provenance_override_rejected":
        "A PDF-derived UK replay base rejects caller metadata that would overwrite its source lane, version label, or source reference, preserving lower-authority provenance instead of disguising the PDF as XML.",
    "uk_dated_acquisition_declared_version_window":
        "A response from the UK dated locator enters the dated archive key only when its own RestrictStartDate/RestrictEndDate declare an end-exclusive window containing the requested date; a missing or unparseable bound, a start after that date, an end at or before it, or a later dcterms:valid start is refused as a dated_version_* error, the declared metadata stays reported as evidence, and neither the dated nor the undated key takes the bytes.",
    "uk_amendment_program.typed_ordering_v1":
        "The UK amendment-program projection retains source order, dependency edges, conflicts, and cycles as typed evidence; it never grants replay precedence by list or dictionary order.",
    "uk_effect_feed_account.immutable_head_v1":
        "A UK effect-feed account head hashes page witnesses, occurrences, canonical records, generation evidence, and residuals into one immutable source-account root without authorizing replay.",
    "uk_effect_feed_account.occurrence_id_missing":
        "An effect-feed occurrence without a stable source effect identity remains conserved but blocks a complete account rather than being matched by row position.",
    "uk_effect_feed_account.occurrence_unparsed":
        "An effect-feed occurrence whose identity has no canonical parsed record remains conserved and blocks account completeness rather than disappearing during semantic deduplication.",
    "uk_effect_feed_account.record_integrity_invalid":
        "A post-publication mutation of a mutable effect record invalidates the account root and blocks completeness instead of silently retaining source-account authority.",
    "uk_effect_feed_account.occurrence_version_v1":
        "Each UK effect occurrence retains a body/record digest and explicit single-source, identical, unresolved, or conflict-blocked version status; no feed order or absent chronology silently chooses supersession.",
    "uk_effect_feed_account.supersession_with_witness_v1":
        "A UK effect occurrence may be marked superseded only when an explicit source-history witness identifies the exact conflicting rows, retained source page digest, chronology witness, and one exact surviving row; feed order and modified timestamps never infer precedence.",
    "uk_effect_feed_account.supersession_witness_invalid":
        "A malformed or source-mismatched UK supersession witness remains a blocking account residual and cannot select a canonical effect record or authorize replay.",
    "uk.second_frontend.typed_effect_owner_audit.v1":
        "The UK second-frontend qualification report remains a read-only blocked-owner audit over typed effect rows; it cannot grant selector, legal-state, identity, occupancy, or public-claim authority.",
    "uk_oracle_suspect_proof_validated":
        "An oracle-suspect claim is reportable only after exact rooted subject, source/account, coordinate, landed receipt, independent write audit, mutation-event proof, and parser-owned keeper annotation/effect-status evidence validate together.",
    "uk_oracle_suspect_proof_rejected":
        "An oracle-suspect claim with any missing or mismatched rooted source, coordinate, receipt, audit, mutation, or keeper annotation/effect-status proof remains explicitly rejected and cannot change replay state.",
    "uk_replay_ordering_cycle_blocked":
        "A cyclic UK amendment dependency graph is conserved as a blocking ordering finding; replay never falls back to input iteration order.",
    "uk_state_coordinate.typed_commensurability_v1":
        "UK replay and keeper states are comparable only when every explicit legal-state dimension and source checkpoint is terminal and equal; unknown or mismatched dimensions remain blocking evidence.",
    "uk_state_coordinate.manifest_v1":
        "A UK coordinate manifest admits only a complete, schema-bound replay/keeper pair for each requested statute; malformed, missing, mismatched, or digest-inconsistent JSON remains a typed boundary error and never receives a default legal state.",
    "uk_state_coordinate.effect_dimension_source_missing":
        "An effect whose application, purpose, or expiry dimension has no typed owner remains source-missing and blocking; the coordinate join never silently turns an absent dimension into not-applicable.",
    "uk_state_coordinate.dimension_mismatch":
        "A UK legal-state comparison records the exact coordinate dimensions that disagree and remains non-commensurate; it never coerces one date, extent, purpose, savings, expiry, or source cutoff into another.",
    "uk_state_coordinate.keeper_outstanding_unapplied_effects":
        "A keeper comparison with unapplied affecting effects remains explicitly outstanding and non-commensurate until those effects have typed execution receipts; it never treats an incomplete fold as equivalent state.",
    "uk_comparison_v2.rooted_collision_total":
        "Rooted UK replay/oracle comparison keys each node by statute and LegalAddress; duplicate rooted addresses remain collision rows, so traversal order never selects a surface or drops a member.",
    "uk_comparison_v2.profile.exact":
        "The exact UK comparison profile compares the typed kind, label, headings, own text, table text, and table-cell structure without normalization; any material mismatch remains visible.",
    "uk_comparison_v2.profile.canonical_text_state":
        "The canonical UK comparison profile normalizes only transport-level Unicode NFC and line endings; punctuation, spacing, labels, topology, and table layout remain comparison-significant.",
    "uk_comparison_v2.profile.presentation_inspection":
        "The UK presentation-inspection profile may normalize punctuation and whitespace for diagnostics, but it is non-authoritative and cannot change a legal-state or replay conclusion.",
    "uk_normative_table_geometry.v1":
        "The bounded UK normative-table geometry schema represents typed row, column, cell, span, and explicit-empty-slot coordinates; an independent ownership check must prove the rectangle and the observation never authorizes replay.",
    "uk_normative_table_geometry.unavailable":
        "An unavailable UK normative-table geometry result carries one or more concrete typed issues for missing, malformed, ambiguous, or resource-bounded structure; it never substitutes an empty geometry or mutates replay state.",
    "uk_normative_table_geometry.span_defaults_v1":
        "UK table span defaults normalize absent or lexical rowspan, morerows, and colspan attributes to bounded positive extents while retaining raw spellings as evidence; lexical spelling alone cannot change semantic geometry.",
    "uk_replay_timeline_normative_table_geometry.v1":
        "The UK timeline probe records an observation-only before/after normative-table geometry transition for one exact table-column operation, retaining roots, completeness issues, and operation identity without authorizing replay.",
    "uk_effect_feed_generation_page_count_missing_rejected":
        "An archived UK effect feed page set without a page-one nonnegative totalPages witness is withheld because completeness cannot be proved.",
    "uk_effect_feed_generation_ambiguous_rejected":
        "An archived UK effect feed page set with ambiguous, duplicate, or unparseable page locators is withheld. For a pinned capture, declared locators outside the selected query family are invalid.",
    "uk_effect_feed_generation_incomplete_rejected":
        "An archived UK effect feed page set is withheld when any required page is absent, unreadable, malformed, or disagrees with the page count. A pinned capture also requires exact locator revisions, a sequential next-link chain within the selected query family, matching result totals, and unique effect IDs.",
    "uk_effect_feed_duplicate_effect_id_deduplicated_recorded":
        "Semantically identical duplicate effect rows retain one deterministic source row and emit a nonblocking dedup receipt before lowering.",
    "uk_effect_feed_duplicate_effect_id_conflict_rejected":
        "Competing rows sharing one effect id are withheld with a blocking ambiguity receipt until an explicit source precedence rule exists.",
    "uk_effect_feed_duplicate_effect_id_applied_refresh_recorded":
        "A duplicate effect row with identical source/action/target identity and a proved false-to-true Applied refresh retains the later applied variant and records the superseded source row.",
    "uk_effect_crossheading_structural_insert_before_target":
        "An explicit 'immediately before section/article X insert — Y' instruction creates one typed cross-heading sibling immediately before the uniquely resolved named target; the target's identity and subtree remain unchanged, and the source anchor is retained as evidence.",
    "uk_replay_crossheading_structural_wrapper_parent_recovered":
        "When the named section is nested under transparent UK p1group/crossheading wrappers, structural cross-heading insertion climbs only to the nearest legal ancestor and inserts before that wrapper, preserving the target identity and recording the placement witness.",
    "uk_replay_crossheading_structural_heading_sibling_recovered":
        "When a source-owned cross-heading rewrite targets the heading facet of a section nested under a structurally inserted cross-heading, replay follows the exact inserted sibling under the resolved parent and records the heading-sibling recovery instead of mutating the section heading.",
    "uk_effect_child_qualified_final_word_omission_target_refined":
        "A child-qualified final-word omission narrows the mutation target to the explicitly named child occurrence rather than allowing a parent-level omission to consume adjacent children.",
    "uk_effect_adjacent_letter_roman_target_classified":
        "A compact UK letter/Roman reference records its sibling or nested reading. Quoted numbered payloads can resolve competing structural readings, and conflicting evidence withholds the affected targets.",
    "uk_effect_unbound_fifth_level_payload_rejected":
        "An insertion or replacement with unbound P5 evidence is rejected at the structural lowering boundary. A typed word edit may still lower when the source supports it.",
    "uk_effect_source_parent_definition_child_at_end_text_insertion_patch":
        "When a source row explicitly inserts words at the end of a named definition child, lowering scopes the append to that definition term and child label and refines replay to the containing section.",
    "uk_effect_source_parent_definition_range_to_end_text_patch":
        "When a source parent supplies a definition term for a child range-to-end substitution, lowering carries that parent witness into one bounded text patch rather than dropping the child context.",
    "uk_effect_schedule_entry_child_paragraph_omission_text_patch":
        "A schedule-entry child-paragraph omission lowers to a text patch scoped to the named child paragraph, preserving sibling schedule entries.",
    "uk_effect_prospective_affecting_provision_start_date_missing":
        "When an affecting provision is prospective but its source chain supplies no authoritative commencement date, the compiler records a typed missing-date residual and does not invent a timeline boundary.",
    "uk_effect_prospective_affecting_provision_inherited_start_date_observed":
        "When a prospective affecting provision has no leaf-level RestrictStartDate but its nearest versioned UK source container exposes one unique date, the compiler records that inherited source witness without promoting it to replay authority.",
    "uk_effect_prospective_affecting_provision_source_unavailable":
        "When a prospective affecting provision's dated source artifact cannot be acquired, the compiler records the unavailable source witness and keeps the resulting temporal effect unresolved rather than guessing its start date.",
    "uk_effect_table_note_after_final_paragraph_insert":
        "An explicit table note insertion after the final paragraph is lowered against the table's verified final-row/paragraph anchor, preserving row geometry and refusing to fall back to an unscoped table replacement.",
    "uk_effect_table_entries_relating_cells_text_patch":
        "A source sentence naming a table column and multiple relating entries replaces only the uniquely resolved target-column cells, after replay verifies every live cell preimage; it never invents replacement rows or mutates other columns.",
    # -- Repeal payload hygiene -------------------------------------------------
    "uk_effect_repeal_payload_dropped":
        "A UK REPEAL/TEXT_REPEAL effect arriving at the generic single-target mint boundary with a synthesised non-None payload has that payload coerced to None (a repeal removes its target, so a content payload is contradictory); the drop is recorded as a non-blocking observation, never silently applied.",
    # -- Foreign-payload whole-provision clobber block (D1, #211/#219) ----------
    "uk_effect_untyped_foreign_payload_whole_provision_replace_rejected":
        "An untyped (Type=\"\") feed row that inferred a whole section/subsection replace but whose structural-payload extraction found no source node matching the target is refused, since the fallback would reuse the entire affecting-schedule text as the provision body and clobber every real descendant eId; the source carries no payload FOR this target, so the replacement is definitionally a clobber.",
    # -- Whole-Act / occurrence-scope substitution (OPC §6 occurrence scope) ----
    "uk_effect_simple_whole_act_all_occurrences_substitution_text_patch":
        "'In this Act, for X substitute Y' rewrites every occurrence of X across the whole Act.",
    "uk_effect_unquoted_all_occurrences_substitution_text_patch":
        "An unquoted all-occurrences substitution rewrites X to Y wherever X appears in the target scope.",
    "uk_effect_wherever_appearing_substitution_text_patch":
        "'wherever appearing, for X substitute Y' rewrites X to Y at every occurrence in scope.",
    "uk_effect_wherever_they_occur_substitution_text_patch":
        "'wherever they occur, for X substitute Y' rewrites X to Y at every occurrence in scope.",
    "uk_effect_multi_wherever_occurring_substitution_text_patch":
        "A multi-pair 'wherever occurring' instruction applies each X->Y rewrite at every occurrence.",
    "uk_effect_respectively_all_occurrences_substitution_text_patch":
        "A 'respectively' list pairs each source word with its replacement and rewrites every occurrence.",
    "uk_effect_both_subsequent_occurrences_substitution_text_patch":
        "'in both places' / both subsequent occurrences substitutes X->Y at the two later occurrences only.",
    "uk_effect_quoted_word_ordinal_places_substitution_text_patch":
        "A quoted word at the named ordinal place(s) is substituted there, not at other occurrences.",
    "uk_effect_quoted_word_where_ordinal_occurrences_substitution_text_patch":
        "A quoted word is substituted only at the ordinal occurrences the instruction names.",
    "uk_effect_range_where_ordinal_substitution_text_patch":
        "A word-range substitution is scoped to the ordinal occurrence named ('where ... occurs').",
    "uk_effect_sibling_first_then_each_other_place_substitution_text_patch":
        "First-occurrence and each-other-place are substituted with distinct payloads in one instruction.",
    "uk_effect_sibling_first_then_second_place_deictic_substitution_text_patch":
        "First-then-second-place deictic substitution rewrites the two occurrences with their named payloads.",
    "uk_effect_sibling_first_then_subsequent_occurrence_substitution_text_patch":
        "First-then-subsequent-occurrence substitution rewrites the first then the later occurrence(s).",
    "uk_effect_negative_left_context_excluded_children_substitution_text_patch":
        "An occurrence-scoped substitution excludes child contexts matching a negative left-context guard.",

    # -- Bare / anchored quoted substitution (OPC §6.2 substitution) ------------
    "uk_effect_bare_quoted_substitution_text_patch":
        "'for \"X\" substitute \"Y\"' replaces the quoted text X with Y at the target.",
    "uk_effect_passive_quoted_substitution_text_patch":
        "'\"X\" is substituted by \"Y\"' (passive voice) replaces quoted X with Y at the target.",
    "uk_effect_is_replaced_with_substitution_text_patch":
        "A generic 'the words X are replaced with Y' instruction rewrites X to Y at the target.",
    "uk_effect_reversed_order_substitution_text_patch":
        "A reversed-order 'substitute X for Y' instruction replaces quoted Y with X at the target.",
    "uk_effect_unquoted_anchor_quoted_substitution_text_patch":
        "A substitution anchored on an unquoted phrase replaces the quoted payload at that anchor.",
    "uk_effect_words_before_quoted_anchor_substitution_text_patch":
        "Words before a quoted anchor are substituted while the anchor is preserved as position.",
    "uk_effect_alternate_preimage_substitution_text_patch":
        "A substitution offering an alternate preimage matches whichever preimage variant is live.",
    "uk_effect_amendment_inserted_text_substitution_text_patch":
        "Text previously inserted by an amendment is the preimage substituted by this later effect.",
    "uk_effect_amount_specified_substitution_text_patch":
        "A 'for the amount specified substitute' instruction replaces the monetary/numeric amount in place.",
    "uk_effect_referent_qualified_substitution_text_patch":
        "A substitution qualified by a referent ('the X in Y') is scoped to that referent's text.",
    "uk_effect_reference_to_substitution_text_patch":
        "'for the reference to X substitute a reference to Y' rewrites the cross-reference text.",
    "uk_effect_imperative_replace_reference_substitution_text_patch":
        "An imperative 'replace the reference to X' rewrites that cross-reference to the new target.",
    "uk_effect_imperative_replace_with_substitution_text_patch":
        "An imperative 'replace X with Y' rewrites X to Y at the target.",
    "uk_effect_varied_by_substituting_text_patch":
        "'is varied by substituting X for Y' (SI variation voice) rewrites Y to X at the target.",
    "uk_effect_missing_space_there_is_substituted_text_patch":
        "A 'there is substituted' form missing a separating space still substitutes the quoted payload.",
    "uk_effect_dangling_active_substitution_quote_text_patch":
        "An active substitution with a dangling/unbalanced quote recovers the intended quoted payload.",
    "uk_effect_dangling_passive_substitution_quote_text_patch":
        "A passive substitution with a dangling/unbalanced quote recovers the intended quoted payload.",
    "uk_effect_quoted_substitute_dash_quoted_payload_text_patch":
        "A 'substitute \"X\"—\"Y\"' dash-joined form substitutes the dashed quoted payload.",
    "uk_effect_quoted_substitution_scope_note_text_patch":
        "A quoted substitution carrying a scope note applies the rewrite within that stated scope.",
    "uk_effect_except_child_substitution_text_patch":
        "An 'except in X' substitution rewrites the target everywhere except within the excluded child.",
    "uk_effect_except_phrase_substitution_text_patch":
        "An 'except where the phrase ...' substitution rewrites the target except at the excluded phrase.",

    # -- Range / 'from ... to' substitution -------------------------------------
    "uk_effect_range_substitution_text_patch":
        "A 'from X to Y' word-range substitution replaces the inclusive span X..Y with the payload.",
    "uk_effect_range_unquoted_substitution_text_patch":
        "An unquoted word-range substitution replaces the spanned text with the payload.",
    "uk_effect_range_to_end_there_is_substituted_text_patch":
        "A range-to-end 'there is substituted' replaces from the anchor to the provision end.",
    "uk_effect_range_to_end_bare_quoted_substitution_text_patch":
        "A bare-quoted range-to-end substitution replaces from the quoted anchor to the end.",
    "uk_effect_range_to_end_missing_the_substitution_text_patch":
        "A range-to-end substitution with an elided 'the' still replaces from anchor to end.",
    "uk_effect_range_to_end_ordinal_block_substitution_text_patch":
        "A range-to-end substitution at an ordinal block replaces from that ordinal to the end.",
    "uk_effect_range_to_end_quoted_dash_substitution_text_patch":
        "A quoted-dash range-to-end substitution replaces from the dashed quoted anchor to the end.",
    "uk_effect_anchor_to_end_block_substitution_text_patch":
        "An anchor-to-end block substitution replaces the block from the anchor to the provision end.",
    "uk_effect_quoted_words_anchor_to_end_substitution_text_patch":
        "Quoted words from an anchor to the end are substituted with the payload.",
    "uk_effect_after_anchor_to_end_unquoted_substitution_text_patch":
        "An unquoted after-anchor-to-end substitution replaces text from after the anchor to the end.",
    "uk_effect_after_anchor_before_final_word_substitution_text_patch":
        "A substitution after an anchor but before the final word rewrites the bounded inner span.",
    "uk_effect_after_anchor_substitute_tail_substitution_text_patch":
        "An after-anchor substitution rewrites the tail following the anchor.",
    "uk_effect_labeled_end_range_substitution_text_patch":
        "A labelled end-range substitution replaces the span ending at the named label.",
    "uk_effect_child_qualified_range_substitution_text_patch":
        "A child-qualified range substitution scopes the range rewrite to the named child.",
    "uk_effect_ordinal_paragraph_range_substitution_text_patch":
        "An ordinal-paragraph range substitution rewrites the span across the named ordinal paragraphs.",

    # -- Definition-targeted text rewrites (OPC §6 definitions) -----------------
    "uk_effect_definition_anchor_final_punctuation_substitution_text_patch":
        "A definition's final punctuation is substituted (e.g. full stop to semicolon) at the entry end.",
    "uk_effect_definition_anchor_tail_insert_text_patch":
        "Text is inserted at the tail of a definition entry anchored on its defined term.",
    "uk_effect_definition_child_and_tail_substitution_text_patch":
        "A definition's child and its trailing tail are substituted together as one rewrite.",
    "uk_effect_definition_child_range_substitution_text_patch":
        "A range within a definition's children is substituted with the payload.",
    "uk_effect_definition_child_range_substitution_payload_shape_rejected":
        "A definition child range substitution with a malformed carrier or fragment sequence/field is retained as a blocking residual rather than coercing a text patch.",
    "uk_effect_definition_child_tail_after_anchor_to_end_text_patch":
        "A definition child's tail after a quoted anchor is rewritten to the entry end.",
    "uk_effect_unquoted_definition_range_to_end_substitution_text_patch":
        "An unquoted definition range-to-end substitution rewrites from the anchor to the entry end.",
    "uk_effect_in_definition_after_anchor_add_text_patch":
        "'in the definition of X, after \"A\" add \"B\"' inserts B after anchor A inside that definition.",
    "uk_effect_in_definition_after_anchor_insert_text_patch":
        "'in the definition of X, after \"A\" insert \"B\"' inserts B after anchor A inside that definition.",
    "uk_effect_in_definition_after_paragraphs_insert_text_patch":
        "An in-definition insert after the named paragraphs adds the payload at that position.",
    "uk_effect_in_definition_at_end_target_context_insert_text_patch":
        "An in-definition 'at the end' insert appends the payload at the end of the definition entry.",
    "uk_effect_in_definition_child_before_anchor_insert_text_patch":
        "An in-definition insert before a child anchor places the payload ahead of that anchor.",
    "uk_effect_metadata_carried_definition_entry_repeal_text_patch":
        "A metadata-carried definition-entry repeal omits the whole definition entry as text.",
    "uk_effect_metadata_carried_definition_quoted_word_repeal_text_patch":
        "A metadata-carried repeal removes the quoted word(s) inside a definition entry.",
    "uk_effect_interpretation_entries_relating_repeal_text_patch":
        "A repeal of interpretation entries 'relating to' a subject omits those matching entries.",
    "uk_effect_source_carried_deictic_definition_entry_insert_text_patch":
        "A deictic ('that definition') source-carried insert adds a definition entry at the referenced point.",
    "uk_effect_source_range_definition_entry_insert_text_patch":
        "A source-carried range defines a new definition entry inserted as text at the range position.",
    "uk_effect_source_range_definition_entry_list_end_schedule_entry_insert":
        "A source-range definition entry is inserted at the end of a schedule's definition list.",
    "uk_effect_direct_definition_entry_list_end_schedule_entry_insert":
        "A directly-supplied definition entry is appended at the end of a schedule definition list.",
    "uk_effect_source_range_definition_entry_at_end_insert_rejected":
        "An at-end definition-entry insert lacking a resolvable list anchor is rejected, not guessed.",

    # -- 'after'/'before'/'at end' insertion (OPC §6.3 insertion) ---------------
    "uk_effect_after_child_text_insertion_patch":
        "'after \"X\" insert \"Y\"' inserts Y immediately after child text X.",
    "uk_effect_after_ordinal_paragraph_text_insertion_patch":
        "An insert after the named ordinal paragraph places the payload after that paragraph.",
    "uk_effect_after_quoted_anchor_closing_quote_insert_text_patch":
        "An after-quoted-anchor insert recovers a missing closing quote and inserts after the anchor.",
    "uk_effect_after_quoted_anchor_dangling_insert_quote_text_patch":
        "An after-quoted-anchor insert with a dangling quote recovers the payload and inserts after the anchor.",
    "uk_effect_after_quoted_anchor_each_other_place_insert_text_patch":
        "An after-quoted-anchor insert applies at each other place the anchor occurs.",
    "uk_effect_after_quoted_anchor_except_child_insert_text_patch":
        "An after-quoted-anchor insert applies except within the excluded child.",
    "uk_effect_after_quoted_anchor_include_text_patch":
        "An after-quoted-anchor 'include' insert adds the listed payload after the anchor.",
    "uk_effect_after_quoted_anchor_ordinal_block_insert_text_patch":
        "An after-quoted-anchor insert at the named ordinal block places the payload there.",
    "uk_effect_after_quoted_anchor_ordinal_places_insert_text_patch":
        "An after-quoted-anchor insert applies at the named ordinal places of the anchor.",
    "uk_effect_after_quoted_anchor_space_before_comma_insert_text_patch":
        "An after-quoted-anchor insert normalizes the space-before-comma when placing the payload.",
    "uk_effect_after_reference_section_insert_text_patch":
        "An insert after a referenced section places the payload after that cross-reference.",
    "uk_effect_after_words_in_brackets_insert_text_patch":
        "An insert after parenthesised words places the payload after that bracketed phrase.",
    "uk_effect_before_child_text_substitution_patch":
        "'before \"X\" substitute' rewrites the text positioned before child anchor X.",
    "uk_effect_before_child_block_text_substitution_patch":
        "A before-child block substitution rewrites the block positioned before the child anchor.",
    "uk_effect_before_dangling_nested_quoted_anchor_insert_text_patch":
        "A before-anchor insert recovers a dangling nested quote and inserts before that anchor.",
    "uk_effect_before_nested_quoted_anchor_insert_text_patch":
        "An insert before a nested quoted anchor places the payload ahead of that nested anchor.",
    "uk_effect_before_quoted_anchor_all_occurrences_insert_text_patch":
        "A before-quoted-anchor insert applies before every occurrence of the anchor.",
    "uk_effect_before_quoted_anchor_nested_payload_insert_text_patch":
        "A before-quoted-anchor insert places a nested payload before the anchor.",
    "uk_effect_passive_before_quoted_anchor_insert_text_patch":
        "A passive-voice insert before a quoted anchor places the payload before that anchor.",
    "uk_effect_at_end_carried_parent_context_text_insertion_patch":
        "An 'at the end' insert using carried parent context appends the payload at the provision end.",
    "uk_effect_at_end_dangling_insert_quote_text_patch":
        "An 'at the end' insert with a dangling quote recovers the payload and appends it at the end.",
    "uk_effect_at_end_not_as_part_text_insertion_patch":
        "An 'at the end (but not as part of ...)' insert appends the payload outside the named sub-part.",
    "uk_effect_at_end_quoted_dash_text_insertion_patch":
        "An 'at the end' insert of a dash-joined quoted payload appends it at the provision end.",
    "uk_effect_at_end_step_insert_text_patch":
        "An 'at the end' step insert appends a new numbered step/item at the provision end.",
    "uk_effect_at_end_stray_full_stop_insert_text_patch":
        "An 'at the end' insert normalizes a stray full stop when appending the payload.",
    "uk_effect_at_end_unquoted_text_insertion_patch":
        "An 'at the end' insert of unquoted text appends that text at the provision end.",
    "uk_effect_at_end_words_in_parentheses_insert_text_patch":
        "An 'at the end' insert appends the parenthesised words at the provision end.",
    "uk_effect_before_step_insert_text_patch":
        "A 'before' step insert places a new numbered step/item before the named step.",
    "uk_effect_beginning_carried_parent_context_text_insertion_patch":
        "A 'at the beginning' insert using carried parent context prepends the payload to the provision.",

    # -- Omission / repeal text patches (OPC §6.1 repeal/omit) ------------------
    "uk_effect_after_anchor_to_end_omission_text_patch":
        "An after-anchor-to-end omission deletes text from after the anchor to the provision end.",
    "uk_effect_from_beginning_omission_text_patch":
        "A from-beginning omission deletes text from the provision start to the named anchor.",
    "uk_effect_opening_words_omission_text_patch":
        "An omission of opening words deletes the leading words of the provision.",
    "uk_effect_contextual_adjacent_word_omit_text_patch":
        "A contextual omission deletes a word together with its adjacent connective, preserving grammar.",
    "uk_effect_all_occurrences_word_repeal_text_patch":
        "An all-occurrences word repeal omits the word at every occurrence in scope.",
    "uk_effect_multi_quoted_word_repeal_text_patches":
        "A multi-quoted-word repeal omits each listed quoted word as a separate text patch.",
    "uk_effect_ordinal_word_repeal_text_patch":
        "An ordinal-word repeal omits the word at the named ordinal occurrence only.",
    "uk_effect_ordinal_sentence_repeal_text_patch":
        "An ordinal-sentence repeal omits the sentence at the named ordinal position.",
    "uk_effect_ordinal_paragraph_repeal_text_patch":
        "An ordinal-paragraph repeal omits the paragraph at the named ordinal position.",
    "uk_effect_range_repeal_text_patch":
        "A 'from X to Y' word-range repeal omits the inclusive span X..Y.",
    "uk_effect_range_repeal_pre_predicate_comma_text_patch":
        "A range repeal normalizes a pre-predicate comma when deleting the spanned text.",
    "uk_effect_listed_word_and_range_to_end_repeal_text_patch":
        "A repeal of a listed word plus a range-to-end omits both the word and the trailing span.",
    "uk_effect_section_reference_repeal_text_patch":
        "A repeal of a section cross-reference omits that reference text in place.",
    "uk_effect_unquoted_type_label_repeal_text_patch":
        "An unquoted type-label repeal omits the named structural label phrase as text.",
    "uk_effect_metadata_carried_omitting_words_repeal_text_patch":
        "A metadata-carried 'omitting the words' repeal deletes the named words as text.",
    "uk_effect_metadata_carried_quoted_words_repeal_text_patch":
        "A metadata-carried repeal deletes the quoted words at the carried target.",
    "uk_effect_cease_effect_quoted_word_repeal_text_patch":
        "A 'shall cease to have effect' applied to quoted words omits those words.",
    "uk_effect_cease_effect_range_to_end_repeal_text_patch":
        "A 'shall cease to have effect' over a range-to-end omits from the anchor to the provision end.",
    "uk_effect_range_independent_end_occurrence_repeal_text_patch":
        "A range repeal with an independent end occurrence omits the span bounded by that occurrence.",
    "uk_effect_range_independent_end_occurrence_substitution_text_patch":
        "A range substitution with an independent end occurrence rewrites the span bounded by that occurrence.",
    "uk_effect_range_independent_end_occurrence_text_patch":
        "A range text patch keys its end on an independently-located occurrence anchor.",

    # -- Source-carried child/tail/parent rewrites ------------------------------
    "uk_effect_source_carried_between_paragraphs_substitution_text_patch":
        "Source-carried text between two named paragraphs is substituted with the payload.",
    "uk_effect_source_carried_child_list_tail_repeal_text_patch":
        "A source-carried child-list tail repeal omits the trailing list items of the child.",
    "uk_effect_source_carried_child_tail_repeal_text_patch":
        "A source-carried child-tail repeal omits the trailing text of the named child.",
    "uk_effect_source_carried_child_tail_substitution_text_patch":
        "A source-carried child-tail substitution rewrites the trailing text of the named child.",
    "uk_effect_source_carried_deictic_child_tail_repeal_text_patch":
        "A deictic source-carried child-tail repeal omits the trailing text of the referenced child.",
    "uk_effect_source_carried_following_words_repeal_text_patch":
        "A source-carried 'and the following words' repeal omits the trailing words after the anchor.",
    "uk_effect_source_carried_multi_subunit_repeal_text_patch":
        "A source-carried multi-subunit repeal omits text across several named subunits.",
    "uk_effect_source_carried_multi_subunit_substitution_text_patch":
        "A source-carried multi-subunit substitution rewrites text across several named subunits.",
    "uk_effect_source_carried_subparagraph_tail_repeal_text_patch":
        "A source-carried subparagraph-tail repeal omits the trailing text of the named subparagraph.",
    "uk_effect_source_carried_table_entry_paragraph_substitution_text_patch":
        "A source-carried substitution rewrites the paragraph text of a table entry.",
    "uk_effect_source_carried_inserted_subsection_child_range_substitution_lowered":
        "A source-carried range within a freshly-inserted subsection's children is lowered to a substitution.",
    "uk_effect_source_carried_inserted_subsection_child_range_substitution_payload_shape_rejected":
        "A source-carried inserted-subsection child-range substitution with a malformed carrier, replacement payload, or trailing repeal target is retained as a blocking residual rather than coercing the range.",
    "uk_effect_source_carried_parent_quoted_child_substitution_lowered":
        "A parent-carried quoted child substitution is lowered to rewrite that child's text.",
    "uk_effect_source_carried_parent_quoted_child_substitution_payload_shape_rejected":
        "A source-carried parent quoted-child substitution with a malformed carrier, target, replacement, or anchor is retained as a blocking residual rather than coercing a text patch.",
    "uk_effect_source_carried_structured_tail_substitution_lowered":
        "A source-carried structured tail substitution is lowered to rewrite the parent's structured tail.",
    "uk_effect_source_parent_after_anchor_to_end_substitution_text_patch":
        "A parent-scoped after-anchor-to-end substitution rewrites from the anchor to the parent's end.",
    "uk_effect_source_parent_at_end_added_payload_lowered":
        "A parent-scoped 'at the end add' payload is lowered to append at the end of the parent.",
    "uk_effect_source_parent_at_end_quoted_list_text_insertion_patch":
        "A parent-scoped at-end insert appends the quoted list payload at the parent's end.",
    "uk_effect_source_parent_at_end_text_insertion_patch":
        "A parent-scoped at-end insert appends the text payload at the parent's end.",
    "uk_effect_source_parent_carried_after_word_ordinal_insert_text_patch":
        "A parent-carried insert after the ordinal occurrence of a word places the payload there.",
    "uk_effect_source_parent_substitution_range_payload_lowered":
        "A parent-scoped substitution range payload is lowered to rewrite the spanned parent text.",
    "uk_effect_source_parent_word_range_substitution_text_patch":
        "A parent-scoped word-range substitution rewrites the spanned text within the parent.",
    "uk_effect_nested_renumber_split_lowered":
        "An explicit UK subsection-creation renumber is lowered to a typed split of named text anchors into lettered paragraphs.",
    "uk_effect_source_sibling_except_occurrence_substitution_text_patch":
        "A sibling-scoped substitution rewrites every occurrence except the named excluded one.",
    "uk_effect_target_scoped_each_child_after_word_insert_text_patch":
        "A target-scoped insert adds the payload after the named word in each child of the target.",

    # -- Structural insert / sibling / amendment-program lowering ---------------
    "uk_effect_after_anchor_insert_promoted":
        "An after-anchor insertion is promoted to a structural insert when its payload is a whole provision.",
    "uk_effect_block_substitution_tail_promoted_to_insert_after":
        "A block substitution's extra tail payload is promoted to an insert-after of a new sibling.",
    "uk_effect_substituted_series_new_sibling_insert_lowered":
        "A substituted series whose payload exceeds the preimage lowers the surplus to new-sibling inserts.",
    "uk_effect_substituted_series_pre_anchor_sibling_insert_lowered":
        "A substituted series lowers a pre-anchor surplus payload to a sibling insert before the anchor.",
    "uk_effect_substituted_range_extra_payload_sibling_insert_lowered":
        "A substituted range with extra payload lowers the surplus to a new-sibling insert.",
    "uk_effect_amendment_program_inserted_anchor_structural_insert_lowered":
        "An amendment program's inserted-anchor instruction is lowered to a structural insert at that anchor.",
    "uk_effect_amendment_program_inserted_parent_child_insert_text_patch":
        "An amendment program inserts a child into a freshly-inserted parent as a carried text patch.",
    "uk_effect_after_paragraph_insert_block_amendment_lowered":
        "An after-paragraph block amendment is lowered to insert the block after the named paragraph.",
    "uk_effect_after_paragraph_insert_connector_sibling_lowered":
        "An after-paragraph insert carrying a connector is lowered to a connector-joined sibling insert.",
    "uk_effect_after_paragraph_insert_labelled_series_lowered":
        "An after-paragraph insert of a labelled series is lowered to inserts of each labelled sibling.",
    "uk_effect_after_paragraph_insert_single_label_lowered":
        "An after-paragraph insert of a single labelled provision is lowered to one sibling insert.",
    "uk_effect_after_section_subsection_range_insert_block_amendment_lowered":
        "An after-section/subsection range block amendment is lowered to insert the block over the range.",
    "uk_effect_at_end_section_subsection_insert_block_amendment_lowered":
        "An at-end section/subsection block amendment is lowered to append the block at the provision end.",
    "uk_effect_definition_child_structural_insert_before_tail_connector_lowered":
        "A definition child structural insert is placed before the tail connector of the definition.",
    "uk_effect_definition_child_structural_sibling_insert_lowered":
        "A definition child structural insert is lowered to a sibling insert within the definition.",
    "uk_effect_definition_child_structural_sibling_insert_payload_shape_rejected":
        "A definition child structural sibling insert with a malformed carrier, payload sequence, or payload field is retained as a blocking residual rather than coercing a definition item.",
    "uk_effect_definition_child_structural_substitution_lowered":
        "A definition child structural substitution is lowered to replace that child node.",
    "uk_effect_definition_child_structural_substitution_payload_shape_rejected":
        "A definition child structural substitution with a malformed carrier, child payload, or nested child is retained as a blocking residual rather than coercing a replacement node.",
    "uk_effect_flat_p1para_schedule_paragraph_insert_payload_lowered":
        "A flat P1para schedule paragraph payload is lowered to a structural schedule-paragraph insert.",
    "uk_effect_quoted_structural_payload_label_normalized":
        "A bounded quotation mark on a structural payload label is stripped only when the normalized label equals the explicit effect target, preserving the source spelling as evidence.",
    "uk_effect_nonaddressable_schedule_part_insert_target_normalized":
        "A non-addressable schedule Part insert target is normalized to an addressable insert anchor.",
    "uk_effect_source_parent_whole_schedule_insert_inferred":
        "A parent-scoped instruction whose payload is a whole schedule is inferred as a whole-schedule insert.",
    "uk_effect_non_schedule_list_entry_insert":
        "A non-schedule list entry instruction inserts the entry into the addressed body list.",
    "uk_effect_non_schedule_table_payload_deferred_to_table_row_lowering":
        "A non-schedule list-shaped instruction carrying an owned table payload is deferred to the canonical table-row lowerer instead of being replayed as a list entry.",

    # -- Schedule list-entry insert/repeal/replace ------------------------------
    "uk_effect_schedule_list_entry_insert":
        "A schedule list-entry insert adds the entry into the addressed schedule list at its anchor.",
    "uk_effect_schedule_list_entry_selector_shape_rejected":
        "A malformed schedule-list selector mapping, required placement field, or direction is retained as a blocking residual before any schedule sibling operation is emitted.",
    "uk_effect_schedule_list_entry_repeal":
        "A schedule list-entry repeal removes the addressed entry from the schedule list.",
    "uk_effect_schedule_list_entry_replace":
        "A schedule list-entry replace substitutes the addressed schedule list entry with the payload.",
    "uk_effect_schedule_list_entry_table_rows_lowered":
        "A schedule list-entry whose payload is table rows is lowered to a table-row insert.",
    "uk_effect_schedule_table_end_rows_lowered":
        "A schedule table-end rows instruction is lowered to append the rows at the table end.",
    "uk_effect_schedule_part_paragraph_p1group_wrapper_lowered":
        "A schedule-part insert/replace payload carrying paragraph-level children directly "
        "under the part wraps each contiguous run in a synthetic p1group to match canonical "
        "schedule nesting.",
    "uk_effect_schedule_subparagraph_definition_entries_lowered":
        "Schedule definition-list items lowered as schedule_entry children of a subparagraph "
        "are promoted to paragraph siblings under the enclosing paragraph to match canonical "
        "nesting.",
    "uk_effect_schedule_direct_p_entry_promoted_to_paragraph":
        "A whole-schedule payload whose source-owned direct P prose was lowered as a schedule_entry "
        "promotes that entry to an unlabelled paragraph, while leaving non-P list entries untouched "
        "so the schedule root satisfies canonical nesting.",

    # -- Repeal-table feeds (Schedule of repeals; OPC §6.1) ---------------------
    "uk_effect_repeal_table_structural_repeal":
        "A repeal-table row whose extent column names a whole provision repeals that provision structurally.",
    "uk_effect_repeal_table_quoted_words_text_repeal":
        "A repeal-table row naming quoted words omits those words as a text repeal at the target.",
    "uk_effect_repeal_table_source_group_scoped":
        "A repeal-table lookup is scoped to the one source-named schedule part and numbered table group when that reference uniquely selects one XML table.",
    "uk_effect_repeal_table_comment_row_disambiguated":
        "When one repeal-table group contains repeated target rows, an exact quoted feed-comment witness may select the unique extent row containing that quote.",
    "uk_effect_repeal_table_source_ancestor_target_recovered":
        "When a repeal-table extent clause names an exact containing provision/table but feed extraction exposes a synthetic descendant, lowering targets that immediate source-proven parent only when the clause does not narrow descendants.",
    "uk_effect_repeal_table_multiple_quoted_words_selector":
        "A repeal-table clause that explicitly joins two quoted word sets with 'and' lowers both exact source strings as separate text deletes; ranges, definition/entry lists, and occurrence-qualified clauses remain with their owning selectors.",
    "uk_effect_repeal_table_sentence_text_repeal":
        "A repeal-table row naming a sentence omits that sentence as a text repeal.",
    "uk_effect_repeal_table_reference_text_repeal":
        "A repeal-table row naming a cross-reference omits that reference as a text repeal.",
    "uk_effect_repeal_table_column_entry_text_repeal":
        "A repeal-table column entry is lowered to a text repeal of the named words.",
    "uk_effect_repeal_table_grouped_column_entry_text_repeal":
        "A source-witnessed repeal-table column clause naming multiple exact entries is lowered to one bounded text repeal per entry only after the source-named column and every quoted entry are uniquely proved.",
    "uk_effect_repeal_table_source_entry_text_repeal":
        "An affecting Act's exact child entry under an omit-entries instruction is lowered to a source-owned table-cell text repeal after replay proves one unique cell.",
    "uk_effect_repeal_table_source_entry_instruction":
        "A source-owned repeal-table entry instruction carries the exact source entry identity used to authorize a bounded cell-text deletion.",
    "uk_effect_repeal_table_definition_entry_text_repeal":
        "A repeal-table row naming a definition entry omits that whole definition entry.",
    "uk_effect_repeal_table_definition_child_text_repeal":
        "A repeal-table row naming a definition child omits that child within the definition entry.",
    "uk_effect_repeal_table_parent_child_text_repeal_split":
        "A repeal-table parent/child row is split into a text repeal scoped to the named child.",
    "uk_effect_flat_repeal_schedule_quoted_words_text_repeal":
        "A flat repeal-schedule entry naming quoted words omits those words as a text repeal.",
    "uk_effect_flat_repeal_schedule_structural_repeal":
        "A flat repeal-schedule entry naming a provision repeals that provision structurally.",

    # -- Table-cell / table-entry text patches and inserts ----------------------
    "uk_effect_table_cell_child_list_insert":
        "A table-cell child-list insert adds the list item into the addressed table cell.",
    "uk_effect_table_cell_child_list_insert_payload_shape_rejected":
        "A recognized table-cell child-list insertion with a missing, malformed, or unsupported ordered-list payload is retained as a blocking residual instead of falling through to a generic table/text lane.",
    "uk_effect_table_column_entry_omission_text_patch":
        "A table-column entry omission deletes the text of the addressed column entry.",
    "uk_effect_table_column_entry_text_patch":
        "A table-column entry text patch rewrites the text of the addressed column entry.",
    "uk_effect_table_column_heading_text_patch":
        "A table-column heading text patch rewrites the heading of the addressed column.",
    "uk_effect_table_column_insert":
        "A table-column insert adds a new column into the addressed table.",
    "uk_effect_table_column_parent_at_end_insert_blocks_generic_text_append":
        "A table-column at-end parent insert blocks the generic text-append fallback (it owns the position).",
    "uk_effect_table_column_text_patch":
        "A table-column text patch rewrites the text within the addressed column.",
    "uk_effect_table_entry_deictic_label_column_text_patch":
        "A deictic-label table-entry patch rewrites the column text of the referenced labelled entry.",
    "uk_effect_table_entry_for_column_text_patch":
        "A 'for column X' table-entry patch rewrites that named column's text in the entry.",
    "uk_effect_table_entry_inline_text_insertion":
        "A table-entry inline insertion adds text inline within the addressed table entry.",
    "uk_effect_table_entry_instruction_rejected":
        "A table-entry instruction that cannot be resolved against the table is rejected, not guessed.",
    "uk_frontier_table_carrier_witness_projected":
        "An anchor-free table frontier projects the unique containing table carrier and bounded row witness for review, while preserving the unresolved ordering slot and withholding replay authority.",
    "uk_effect_table_entry_label_column_text_patch":
        "A table-entry label-column patch rewrites the label column text of the addressed entry.",
    "uk_effect_table_entry_label_text_patch":
        "A table-entry label patch rewrites the label text of the addressed entry.",
    "uk_effect_table_entry_labels_column_text_patch":
        "A table-entry labels-column patch rewrites the (plural) labels column text of the entry.",
    "uk_effect_table_entry_relating_column_text_patch":
        "A table-entry 'relating to' column patch rewrites that column's text in the entry.",
    "uk_effect_table_entry_relating_text_patch":
        "A table-entry 'relating to' patch rewrites the relating text of the addressed entry.",
    "uk_effect_table_entry_row_insert":
        "A table-entry row insert adds a new row into the addressed table.",
    "uk_effect_table_deictic_this_subsection_insert_lowered":
        "A source-witnessed 'this subsection' table reference is rendered from the affecting subsection identity and inserted only at the explicitly named column end.",
    "uk_effect_table_entry_row_replace":
        "A table-entry row replace substitutes the addressed table row with the payload.",
    "uk_effect_table_entry_text_patch":
        "A table-entry text patch rewrites the text of the addressed table entry.",
    "uk_effect_schedule_terminology_table_word_substitution":
        "A source-owned Existing expression/Substituted expression table row uniquely matches the affected enactment and typed provision, then lowers its exact preimage and replacement without inferring appropriate-place placement.",
    "uk_effect_schedule_terminology_definition_entry_target_refined":
        "A unique source-marked Schedule definition term refines a broad terminology-table target to one typed schedule_entry carrier before replay, preserving the source row boundary.",
    "uk_effect_source_definition_entry_target_refined":
        "A typed source-carried definition-entry term may refine a broad supplements Schedule target only for an existing, uniquely provable entry; appropriate-place inserts and absent substitutions remain broad residuals.",
    "uk_effect_source_definition_entry_internal_text_omission":
        "A source clause that names one definition entry and quotes omitted words lowers to a DELETE selector scoped to that entry; it cannot repeal the containing schedule or a sibling entry.",
    "uk_effect_source_definition_entry_internal_text_insertion":
        "A source clause that names one definition entry and a before/after quote anchor lowers to a bounded insertion selector scoped to that entry; replay requires one live anchor preimage.",
    "uk_effect_source_definition_entry_internal_text_substitution":
        "A source clause that names one definition entry and quotes an old/new word pair lowers to a bounded REPLACE selector scoped to that entry; replay requires one live entry and one exact old-text preimage.",
    "uk_effect_source_definition_entry_after_insert":
        "A source clause that inserts a definition payload after a named entry lowers to the named-entry text boundary and preserves the payload as a typed insertion rather than an arbitrary schedule append.",
    "uk_effect_source_definition_entry_before_insert":
        "A source clause that inserts a definition payload before a named entry lowers to the named-entry text boundary and preserves the payload as a typed insertion rather than an arbitrary schedule prepend.",
    "uk_effect_source_definition_entry_repeal":
        "A source clause that omits one or more named definition entries lowers each term to a typed whole-entry text selector, preserving the schedule and unrelated definitions.",
    "uk_effect_source_complete_section_payload_structural":
        "A complete numbered section payload remains owned by structural replacement even when nearby source text contains definition-like means clauses; the ownership is recorded during lowering.",
    "uk_replay_definition_entry_flat_target_recovered":
        "When a source-named definition entry is carried as flat text under its explicit source-marked parent (including a Schedule parent), replay may recover to that parent only for a typed definition selector and must declare the recovered physical boundary.",
    "uk_replay_definition_entry_article_normalized":
        "A source-named definition entry may match the enacted drafting-article variant (for example, 'the filing date') only when the typed entry selector yields one unique live preimage; the recovery is recorded.",
    "uk_replay_schedule_partition_transparent_schedule_entry_resolved":
        "A logical Schedule definition-entry target resolves through only the enacted Part/crossheading wrappers that carry its typed source-marked schedule_entry, preserving the exact logical address and recording the physical carrier.",
    "uk_replay_text_match_quote_shape_normalized":
        "A terminology-table text patch admits one unique target-local preimage only when source and enacted surfaces differ in straight versus curly quote glyphs and no non-quote text differs.",
    "uk_effect_table_row_column_text_patch":
        "A table-row column patch rewrites the text of the named column in the addressed row.",
    "uk_effect_source_parent_table_column_entry_omission_text_patch":
        "A parent-scoped table-column entry omission deletes that column entry's text under the parent.",
    "uk_effect_source_parent_single_table_column_entry_omission_text_patch":
        "A singular child table-entry omission inherits only an explicit parent table-column scope and deletes one uniquely preimaged full cell.",
    "uk_effect_source_parent_table_entry_relating_substitution_text_patch":
        "A child table-entry substitution inherits only an explicit parent column and a source-proven Table witness, then replaces one uniquely resolved non-empty full cell.",
    "uk_effect_source_previous_table_column_entry_omission_text_patch":
        "A table-column entry omission scoped to the previous entry deletes that prior entry's text.",
    "uk_effect_embedded_table_payload_structural_insertion_preserved":
        "An embedded-table payload structural insertion is preserved as a whole-table insert.",
    "uk_effect_embedded_table_payload_structural_substitution_preserved":
        "An embedded-table payload structural substitution is preserved as a whole-table replace.",
    "uk_block_amendment_table_preserved":
        "A block-amendment payload that is itself a table is preserved as a structural table block.",

    # -- Metadata-carried text patches ------------------------------------------
    "uk_effect_metadata_carried_after_ordinal_insert_text_patch":
        "A metadata-carried insert places the payload after the named ordinal occurrence.",
    "uk_effect_metadata_carried_after_substitute_insert_text_patch":
        "A metadata-carried insert places the payload after a prior substitute anchor.",
    "uk_effect_metadata_carried_at_end_add_insert_text_patch":
        "A metadata-carried 'at the end add' insert appends the payload at the provision end.",
    "uk_effect_metadata_carried_at_end_insert_quoted_text_patch":
        "A metadata-carried at-end insert appends a carried quoted-words payload at the provision end.",
    "uk_effect_metadata_carried_at_end_substitute_insert_text_patch":
        "A metadata-carried at-end substitute insert appends the substituted payload at the end.",
    "uk_effect_metadata_carried_range_insert_substitution_text_patch":
        "A metadata-carried range insert/substitution rewrites the spanned text with the carried payload.",
    "uk_effect_metadata_carried_substituting_words_text_patch":
        "A metadata-carried 'substituting the words' patch rewrites the named words at the target.",
    "uk_effect_metadata_pseudo_definition_entry_insert_text_patch":
        "A metadata pseudo-definition entry insert adds a definition-shaped entry as a text patch.",
    "uk_payload_foreign_source_id_retargeted":
        "A foreign-source payload id that can be retargeted to the affected provision is recorded with an explicit retargeting rule.",
    "uk_effect_compound_lettered_text_patch_instruction":
        "A compound lettered instruction is lowered to per-letter text patches at the addressed children.",
    "uk_effect_flat_target_paragraph_substitution_text_payload":
        "A flat-target paragraph substitution rewrites the addressed paragraph with the text payload.",

    # -- Mixed structural/text split -------------------------------------------
    "uk_effect_mixed_body_heading_all_occurrences_substitution_text_patch":
        "A mixed body+heading all-occurrences substitution rewrites every occurrence in body and heading.",
    "uk_effect_mixed_body_heading_substitution_split_text_patch":
        "A mixed body+heading substitution is split into separate body and heading text patches.",
    "uk_effect_mixed_body_heading_insert_split_text_patch":
        "A mixed body+heading insertion is split into separate body and heading text patches.",
    "uk_effect_mixed_structural_text_rewrite_text_half_repeal":
        "A mixed structural+text instruction lowers its text half to a repeal alongside the structural op.",

    # -- Word-substitution reclassification to structural -----------------------
    "uk_effect_word_substitution_escalated_to_structural_replace":
        "A word substitution covering a whole node is escalated to a structural replace of that node.",
    "uk_effect_word_substitution_parent_child_replacement_reclassified":
        "A word substitution spanning parent and child is reclassified as a parent/child structural replace.",
    "uk_effect_word_substitution_structural_child_replacement_reclassified":
        "A word substitution covering a whole child is reclassified as a structural replacement of that child.",
    "uk_effect_connector_preceding_child_list_entry_substitution":
        "A substitution of a connector preceding a child list entry rewrites that connector text.",

    # -- Payload eID / label / kind normalization -------------------------------
    "uk_payload_descendant_eid_synthesis":
        "Inserted payload descendants are assigned synthesized eIDs derived from the target address.",
    "uk_whole_schedule_payload_descendant_eid_synthesis":
        "A whole-schedule inserted payload has its descendant eIDs synthesized from the schedule address.",
    "uk_effect_payload_kind_realigned_to_target_leaf":
        "An inserted payload's structural kind is realigned to match the resolved target leaf kind.",
    "uk_effect_payload_label_realigned_to_target_leaf":
        "An inserted payload's label is realigned to match the resolved target leaf label.",
    "uk_container_number_inferred_from_source_uri":
        "A missing container number is inferred from the source document URI rather than left unset.",

    # -- Target prelude / refinement / overrides --------------------------------
    "uk_effect_enacted_schedule_table_row_part_target_refined":
        "An enacted schedule table-row target is refined to the addressed Part within the schedule.",
    "uk_effect_numbered_schedule_entry_repeal_target_refined":
        "A numbered schedule-entry repeal target is refined to the specific numbered entry.",
    "uk_effect_source_text_schedule_paragraph_target_overrides_metadata":
        "Source-text schedule-paragraph addressing overrides conflicting effect metadata for the target.",
    "uk_effect_source_child_at_end_insert_target_expanded":
        "A source clause naming the end of one child provision expands a containing effect-feed target to that exact child before lowering the text-end insert.",
    "uk_effect_fee_target_refinement_failed":
        "A fee-target refinement that cannot pin the addressed fee provision fails rather than guessing.",
    "uk_effect_substituted_for_label_changing_target_rebound":
        "A substitution that changes the target's own label rebinds the target to the new label.",

    # -- Temporal / commencement (OPC §§6.8, 10.6, 10.7) ------------------------
    "uk_effect_temporal_ceases_to_have_effect_replay_excluded":
        "A 'ceases to have effect' from a future date is excluded from current-text replay (temporal lane).",
    "uk_effect_undated_applied_si_commencement_date":
        "An undated applied SI effect takes the SI's own commencement date as its in-force date.",
    "uk_effect_undated_applied_si_commencement_unresolved":
        "An undated applied SI effect whose commencement date cannot be resolved is left unresolved, not dated.",
    "uk_commencement_undated_effects_block_self_commencement":
        "Undated effects in a commencement provision do not self-commence the commencing instrument.",
    "uk_commencement_unnumbered_single_schedule_target_resolved":
        "An unnumbered commencement reference to 'the Schedule' resolves to the sole schedule present.",
    "uk_prospective_effect_applied_to_current":
        "A prospective (not-yet-in-force) effect is applied to the current text only when warranted.",
    "uk_repeal_target_not_source_warranted":
        "A repeal whose target is not warranted by the source text is flagged rather than applied.",
    "uk_effect_prospective_affecting_provision_start_date_observed":
        "A prospective effect's exact affecting provision supplies a source-backed start-date witness for the temporal lane.",
    "uk_effect_prospective_affecting_provision_start_date_ambiguous":
        "Conflicting exact-provision start-date witnesses remain ambiguous and do not silently choose a temporal date.",
    "uk_effect_prospective_never_in_force_source_note":
        "An affecting source note saying the provision never came into force is preserved as non-authorizing temporal evidence.",
    "uk_effect_affecting_source_extent_witness":
        "The affecting instrument's root extent is retained as a source witness without authorizing territorial replay by itself.",
    "uk_manual_frontier_territorial_extent_with_modifications_out_of_scope":
        "A territorial-extent-with-modifications effect remains on the manual frontier until its modified territorial scope is owned.",

    # -- Replay-time target resolution ------------------------------------------
    "uk_replay_target_resolved_by_recursive_descent":
        "A replay target absent at the addressed level is resolved by recursive descent into descendants.",
    "uk_replay_target_physical_path_bound":
        "An explicitly resolved UK target is bound to its unique enacted physical wrapper path for mutation-boundary accounting; the binding remains a strict-mode recovery witness, not a silent target widening.",
    "uk_replay_recovery_allowance_witness_missing":
        "A recovery allowance without the exact same-operation replay finding that owns its rule is rejected at the seam and retained as a typed proof/residual rather than widening mutation authority.",
    "uk_replay_schedule_root_stamped":
        "A legacy rootless schedule-shaped address is stamped with the typed supplements compartment before replay lookup; the surface path alone does not authorize routing.",
    "uk_replay_top_level_schedule_insert_recovered":
        "A top-level schedule insertion is recovered into the supplements root only when the typed payload is a schedule node.",
    "uk_replay_insertion_anchor_root_mismatch":
        "An insertion anchor EID resolved outside the operation's explicit UK compartment root is ignored and recorded so a side-channel anchor cannot reroute the insertion across the body/supplements forest.",
    "uk_replay_body_root_fallback_insert_resolved":
        "A missing parent insertion is recovered at the explicitly selected body or supplements root and retained as a boundary witness.",
    "uk_replay_source_parent_flattened_child_range_recovered":
        "A source-parent flattened child-range replacement is retained as an explicit replay recovery finding.",
    "uk_replay_in_definition_before_anchor_text_rewrite_applied":
        "A source-owned definition-entry insertion before a named anchor is applied only after one unique live definition entry and anchor are proved.",
    "uk_replay_physical_snapshot_path_bound":
        "When a replay-owned mutation path proves one physical wrapper/leaf for a source-named target, the ops-first timeline snapshot follows that path; ambiguous paths remain unresolved and never choose by iteration order.",
    "uk_replay_timeline_same_effect_snapshot_composed":
        "Sequential replay-owned physical snapshots for one exact UK source effect are composed only when source, group, date, sequence, and physical target agree; the final snapshot is retained as an observation-only timeline projection.",
    "uk_replay_timeline_cross_source_text_patch_snapshot_composed":
        "A later same-effective cross-source typed text patch is composed with the immediately preceding physical snapshot only when its exact selector preimage and replacement are witnessed in the typed payloads.",
    "uk_replay_timeline_cross_source_insert_action_family_preserved":
        "When that exact cross-source composition follows an INSERT snapshot, the composed timeline projection retains INSERT so a new target is not relabelled as a missing-target REPLACE.",
    "uk_replay_timeline_parent_snapshot_leaf_bound":
        "A broad replay-owned parent snapshot projects into a timeline leaf only when the source payload and snapshot contain one unique stable-identity or structural match; ambiguity remains unresolved.",
    "uk_replay_timeline_anonymous_container_snapshot_bound":
        "An exact anonymous UK payload projects into its unique named replay container only after root/source identity and structural equality are proved; duplicates, changed columns, and unrelated containers remain unresolved.",
    "uk_replay_timeline_table_column_snapshot_bound":
        "A typed UK table-column insert projects into a parent snapshot only after source-owned selector geometry and every inserted-cell alignment are proved; malformed or ambiguous tables remain unresolved.",
    "uk_replay_timeline_complete_parent_snapshot_bound":
        "An exact supplements-root schedule replacement may mark its replay snapshot complete only when source/replay payload and root identity agree; body, child, and mismatched replacements remain unmarked.",
    "uk_replay_timeline_definition_parent_snapshot_bound":
        "A typed definition-child deletion may mark its same-effective subsection snapshot complete only when the selector names one child and the replay-owned Definition payload proves that child absent; malformed, wrong-root, or still-present children remain unresolved.",
    "uk_replay_timeline_schedule_partition_text_patch_bound":
        "A typed supplements-root TEXT_PATCH projects through exactly one named schedule-part carrier only when the schedule root and every remaining path component match; the source selector/action remain unchanged and arbitrary wrappers remain unresolved.",
    "uk_replay_timeline_schedule_root_label_alias":
        "A source-facing numeric schedule root may project to the same supplements-root `SCHEDULE N` snapshot only when every non-root path component matches; other roots and schedules remain unresolved.",
    "uk_replay_timeline_schedule_root_legacy_target_bound":
        "Timeline compilation binds an explicit supplements-root schedule target to one unique legacy rootless enacted supplement only when its full path and schedule presentation alias agree; ambiguous, different-schedule, and body-root targets remain missing-target residuals.",
    "uk.payload_ir.mapping_shape":
        "A UK legacy payload mapping is converted only when its typed kind/label/text/attrs/children shape is valid; malformed mappings fail with the named payload-shape rule instead of being silently coerced.",
    "uk_replay_target_ambiguous_recursive_descent":
        "A recursive-descent target resolution that finds multiple candidates is reported ambiguous, not chosen.",
    "uk_replay_target_ambiguous_direct_sibling":
        "A direct-sibling target step with several kind/label matches and no ordinal is refused; replay does not apply the first sibling.",
    "uk_replay_descendant_renumber_provision":
        "A renumber of a provision cascades to renumber its descendant labels accordingly.",
    "uk_replay_renumber_root_mismatch":
        "A UK RENUMBER whose source and destination compartments differ is withheld; cross-compartment relocation requires an explicit migration operation.",
    "uk_replay_replace_materialized_as_insert_for_missing_leaf":
        "A replace whose target leaf is missing is materialized as an insert of the replacement leaf.",
    "uk_replay_schedule_entry_repeal_granularity_blocked":
        "A schedule-entry repeal coarser than the resolved target granularity is blocked rather than over-deleting.",
    "uk_replay_untyped_whole_container_structural_blocked":
        "A whole-Part/Chapter replace whose same-kind payload carries no child sections is blocked rather than clobbering the live container's untargeted children.",
    "uk_replay_schedule_item_target_from_parent_substitution_resolved":
        "A schedule-item target is resolved from a parent substitution's payload structure.",
    "uk_replay_schedule_p1group_paragraph_wrapper_resolved":
        "A schedule P1group paragraph-wrapper is resolved transparently to the wrapped paragraph target.",
    "uk_replay_schedule_partition_transparent_paragraph_resolved":
        "A schedule partition is treated as transparent so the addressed paragraph resolves through it.",
    "uk_replay_source_carried_labeled_child_text_substitution_recovered":
        "A source-carried labelled-child text substitution is recovered against the live child at replay.",
    "uk_replay_source_label_changing_substitution_resolved":
        "A label-changing substitution is resolved at replay by matching the pre-change label.",
    "uk_replay_connector_preceding_child_list_entry_insert_resolved":
        "A connector-preceding child-list-entry insert is resolved to its position at replay.",
    "uk_replay_crossheading_and_structural_repeal_resolved":
        "A combined crossheading-and-structural repeal resolves both the heading and the provision at replay.",
    "uk_replay_crossheading_and_structural_repeal_unresolved":
        "A combined crossheading-and-structural repeal that cannot resolve both is left unresolved, not partial.",

    # -- Replay-time schedule list-entry resolution -----------------------------
    "uk_replay_schedule_list_entry_alphabetical_position_resolved":
        "A schedule list-entry insert at an alphabetical position resolves to the sorted insertion point.",
    "uk_replay_schedule_list_entry_anchor_article_normalized":
        "A schedule list-entry anchor expressed as an article number is normalized to the live anchor.",
    "uk_replay_schedule_list_entry_anchor_ordinal_resolved":
        "A schedule list-entry anchor expressed as an ordinal resolves to that ordinal entry.",
    "uk_replay_schedule_list_entry_anchor_parenthetical_paragraph_normalized":
        "A schedule list-entry anchor in parenthetical-paragraph form is normalized to the live anchor.",
    "uk_replay_schedule_list_entry_anchor_prefix_normalized":
        "A schedule list-entry anchor with a label prefix is normalized to match the live entry prefix.",
    "uk_replay_schedule_list_entry_offence_definition_anchor_resolved":
        "A source-owned offence-definition schedule-entry anchor resolves through the live transparent schedule wrappers and inserts into that entry's physical parent.",
    "uk_replay_schedule_list_entry_nested_anchor_resolved":
        "A schedule-list-entry anchor resolves below only bounded transparent wrappers and mutates the physical entry parent while retaining the logical nested anchor.",
    "uk_replay_schedule_list_entry_anchor_unresolved":
        "A schedule list-entry anchor that matches no live entry is left unresolved, not force-placed.",
    "uk_replay_schedule_list_entry_beginning_position_resolved":
        "A schedule list-entry insert 'at the beginning' resolves to the head of the list.",
    "uk_replay_schedule_list_entry_end_position_resolved":
        "A schedule list-entry insert 'at the end' resolves to the tail of the list.",
    "uk_replay_schedule_list_entry_group_anchor_resolved":
        "A schedule list-entry group anchor resolves to the addressed group within the list.",
    "uk_replay_schedule_list_entry_repeal_numbered_anchor_normalized":
        "A schedule list-entry repeal anchored by number is normalized to the live numbered entry.",
    "uk_replay_schedule_list_entry_repeal_parenthetical_paragraph_normalized":
        "A schedule list-entry repeal in parenthetical-paragraph form is normalized to the live entry.",
    "uk_replay_schedule_list_entry_repeal_resolved":
        "A schedule list-entry repeal resolves to the live entry and removes it.",
    "uk_replay_schedule_list_entry_repeal_unresolved":
        "A schedule list-entry repeal that matches no live entry is left unresolved, not over-deleted.",
    "uk_replay_schedule_list_entry_replace_resolved":
        "A schedule list-entry replace resolves to the live entry and substitutes it.",
    "uk_replay_schedule_list_entry_replace_unresolved":
        "A schedule list-entry replace that matches no live entry is left unresolved, not guessed.",
    "uk_replay_schedule_list_entry_table_anchor_citation_short_title_normalized":
        "A schedule list-entry table anchor citing a short title is normalized to the live citation.",
    "uk_replay_schedule_list_entry_table_rows_insert_resolved":
        "A schedule list-entry table-rows insert resolves to its table position at replay.",
    "uk_replay_schedule_list_entry_table_rows_insert_unresolved":
        "A schedule list-entry table-rows insert that cannot resolve its position is left unresolved.",
    "uk_replay_schedule_table_end_rows_insert_resolved":
        "A schedule table-end rows insert resolves to append rows at the live table end.",
    "uk_replay_schedule_table_end_rows_insert_unresolved":
        "A schedule table-end rows insert that cannot resolve the table is left unresolved.",

    # -- Replay-time table resolution -------------------------------------------
    "uk_replay_table_cell_child_list_insert_resolved":
        "A table-cell child-list insert resolves to the addressed cell at replay.",
    "uk_replay_table_cell_child_list_insert_unresolved":
        "A table-cell child-list insert that cannot resolve its cell is left unresolved, not misplaced.",
    "uk_replay_table_column_insert_unresolved":
        "A table-column insert that cannot resolve its column position is left unresolved.",
    "uk_replay_table_entry_inline_text_insertion_unresolved":
        "A table-entry inline text insertion that cannot resolve its anchor is left unresolved.",
    "uk_replay_table_entry_inline_text_preimage_gap":
        "A table-entry inline text insertion whose preimage is missing records a preimage gap, not a guess.",
    "uk_replay_table_cell_statutory_alias_preimage_resolved":
        "A source-witnessed table-cell citation using FA YYYY or FA (No. 2) YYYY may resolve to one unique live full Finance Act title as its preimage; the alias and chosen cell remain recorded and ambiguity stays unresolved.",
    "uk_replay_table_entry_row_insert_unresolved":
        "A table-entry row insert that cannot resolve its position is left unresolved.",
    "uk_replay_table_entry_row_replace_unresolved":
        "A table-entry row replace that cannot resolve the target row is left unresolved.",

    # -- Adapter / preservation / oracle alignment ------------------------------
    "uk_oracle_eid_alignment_adapter":
        "The oracle-comparison adapter aligns LawVM and oracle eIDs before scoring divergences.",
    "uk_oracle_retain_text_repeal_elided":
        "An oracle <Repeal RetainText=\"true\"> retained phrase (a 1-D-consolidation display artifact, not law — the analogue of Finlex's 'Aiempi sanamuoto kuuluu:' marker) is elided into a comparison-only oracle text variant so the comparison accepts either the repeal-applied or repeal-not-applied form, never raising a spurious text_diff; replay is untouched (presentation_cleanup).",
    "uk_oracle_retain_text_whole_provision_repeal_presence_optional":
        "An oracle provision whose ENTIRE live body wording sits inside <Repeal RetainText=\"true\"> wrappers (only number/heading labels outside) is a repealed-but-editorially-retained provision, so its EID is presence-ambiguous: the comparison accepts either the repeal-applied (eId absent) or repeal-not-applied (eId present) replay form; replay is untouched (presentation_cleanup, presence dimension).",
    "uk_non_schedule_list_entry_preserved":
        "A non-schedule list entry that LawVM cannot lower is preserved verbatim rather than dropped.",
    "uk_schedule_list_entry_preserved":
        "A schedule list entry that LawVM cannot lower is preserved verbatim rather than dropped.",
    "uk_schedule_post_child_tail_preserved":
        "A schedule crossheading's source text after its labelled children is preserved as a typed unlabelled schedule entry rather than dropped.",
    "uk_p1group_title_heading_carrier":
        "An enacted P1group Title wrapping a single section-like provision is carried down onto that provision as an explicit heading child (clearing the transparent wrapper text), mirroring the inserted/rewrite heading-carrier shape so the enacted parse path no longer drops section headings.",
    "uk_effect_inserted_schedule_p1group_crossheading_wrapper_lowered":
        "An inserted schedule paragraph payload wrapped in a P1group/Title is lowered as a CROSSHEADING Pblock containing the paragraph(s), assigning a schedule-scoped crossheading EID and flat schedule EIDs to the child paragraphs.",

    # -- Manual-frontier classification family (OPC ambiguity lane) -------------
    # These ``uk_manual_frontier_*`` ids classify effects/rows that the automatic
    # compiler does not lower deterministically: each labels *why* an effect is at
    # the manual-review frontier (a typed "do not silently mutate" verdict per the
    # drafting ledger's ambiguity-stays-explicit decision order).
    "uk_manual_compile_frontier_classified":
        "A compiled effect carries a typed manual-compile-frontier verdict (the umbrella diagnostic emitted when an effect is classified into the manual-review frontier rather than lowered deterministically).",
    "uk_manual_frontier_unclassified":
        "An effect at the manual frontier with no more specific classification (catch-all, loud).",
    "uk_manual_frontier_deterministic_supported":
        "An effect that the deterministic compiler does support — not actually a manual-frontier case.",
    "uk_manual_frontier_non_textual_or_out_of_scope":
        "A non-textual or out-of-scope effect that current replay deliberately does not lower.",
    "uk_manual_frontier_unsupported_effect_family":
        "An effect whose family has no supported lowering — a named gap, not a silent skip.",
    "uk_manual_frontier_source_pathology_insufficient":
        "An effect whose source text is too pathological to support deterministic lowering.",
    "uk_manual_frontier_missing_payload_source_insufficient":
        "An insert/substitution whose payload is absent from the source is left to manual review.",
    "uk_manual_frontier_non_substantive_payload_source_insufficient":
        "An effect whose source payload is non-substantive (whitespace/noise) is left to manual review.",
    "uk_manual_frontier_payload_without_action_source_insufficient":
        "A source payload with no resolvable action verb is left to manual review.",
    "uk_manual_frontier_source_payload_without_instruction_context":
        "A source payload lacking surrounding instruction context is left to manual review.",
    "uk_manual_frontier_instruction_header_source_insufficient":
        "An instruction header with insufficient source detail to lower is left to manual review.",
    "uk_manual_frontier_misselected_target_context_source_insufficient":
        "An effect whose selected target context looks wrong and source is insufficient to repick.",
    "uk_manual_frontier_parser_or_extraction_candidate":
        "An effect whose failure looks like a parser/extraction gap rather than a semantic one.",
    "uk_manual_frontier_range_to_container_candidate":
        "A range whose endpoints span into a container, needing manual judgement on scope.",
    "uk_manual_frontier_amendment_program_target_candidate":
        "An amendment-program effect whose target needs manual confirmation.",
    "uk_manual_frontier_deictic_amendment_program_target_candidate":
        "A deictic amendment-program effect whose referenced target needs manual confirmation.",
    "uk_manual_frontier_schedule_list_entry_candidate":
        "A schedule list-entry effect at the frontier of deterministic schedule-list lowering.",
    "uk_manual_frontier_appropriate_place_definition_entry_candidate":
        "An 'in the appropriate place' definition-entry insert needing manual placement judgement.",
    "uk_effect_appropriate_place_definition_entry_insert_text_patch":
        "A source-owned appropriate-place definition entry is lowered to a typed insertion marker; replay may apply it only on a source-marked Definition list after verifying the live alphabetical preimage.",
    "uk_definition_list_alphabetical_order_verified":
        "Replay's typed appropriate-place definition compiler verifies a strict normalized alphabetical order and records the live preimage before choosing the insertion boundary.",
    "uk_definition_unordered_list_source_marker":
        "The UK source parser marks a provision that directly owns a Definition unordered-list surface; the marker is evidence for replay placement and carries no mutation authority by itself.",
    "uk_manual_frontier_appropriate_place_index_entry_candidate":
        "An 'in the appropriate place' index-entry insert needing manual placement judgement.",
    "uk_manual_frontier_appropriate_place_candidate":
        "An 'in the appropriate place' insert whose ordering convention needs manual judgement.",
    # FLAG(union-merge): appropriate-place claim validator/gate rule ids. A sibling
    # claim agent edits this catalog concurrently; keep these as additive lines.
    "uk_appropriate_place_claim_validated":
        "An appropriate-place insert claim's owned position is well-formed, bound to a real anchor-free appropriate-place insert, and admissible in the target list, so it may emit the insert.",
    "uk_appropriate_place_claim_rejected_schema":
        "An appropriate-place insert claim is rejected because its kind/position/ids/entry schema is malformed.",
    "uk_appropriate_place_claim_rejected_source_mismatch":
        "An appropriate-place insert claim is rejected because its source snippet or bound effect is not a real anchor-free appropriate-place insert, blocking free-form overrides and source-anchored inserts.",
    "uk_appropriate_place_claim_rejected_position":
        "An appropriate-place insert claim is rejected because its claimed sibling/index is not a real, unoccupied slot in the target list.",
    "uk_appropriate_place_insert_emitted_at_claimed_position":
        "A validated appropriate-place insert claim emits the INSERT operation at the claimed preceding/following sibling or alphabetical-order slot.",
    "uk_appropriate_place_insert_withheld_unvalidated":
        "An appropriate-place insert claim is unvalidated, so the insert is withheld and the effect stays on the manual frontier.",
    "uk_appropriate_place_insert_withheld_unsupported_container":
        "An appropriate-place claim is validated as editorial evidence but withheld because its generic list/entry container has no typed UK replay carrier yet.",
    "uk_appropriate_place_insert_withheld_unsupported_position":
        "A local-list appropriate-place claim is withheld because its alphabetical/index position has no exact replay carrier; named-sibling claims remain separately typed.",
    "uk_manual_frontier_table_appropriate_place_candidate":
        "An 'in the appropriate place' insert into a table needing manual placement judgement.",
    "uk_manual_frontier_repeal_table_candidate":
        "A repeal-table row at the frontier of deterministic repeal-table lowering.",
    "uk_manual_frontier_repeal_table_feed_source_target_gap":
        "A repeal-table feed row whose source/target linkage has a gap, left to manual review.",
    "uk_manual_frontier_application_by_reference_out_of_scope":
        "An 'applies ... by reference' modification treated as out of current replay scope.",
    "uk_manual_frontier_application_by_reference_deixis_resolution_candidate":
        "An application-by-reference effect whose applying provision is identified deictically ('applied by SI ... (as inserted)') that an owned deixis-in-application claim can resolve by naming the concrete applying provision via the cited inserting program.",
    "uk_deixis_in_application_claim_validated":
        "A deixis-in-application claim's owned resolution is well-formed, bound to a real N4 application-by-reference-with-deixis effect, and reachable via the cited inserting program, so it may emit a non-replayable resolved-reference finding.",
    "uk_deixis_in_application_claim_rejected_schema":
        "A deixis-in-application claim is rejected because its kind/ids/applying-instrument/deictic-provision/resolved-provision/basis schema is malformed.",
    "uk_deixis_in_application_claim_rejected_source_mismatch":
        "A deixis-in-application claim is rejected because its source snippet or bound effect is not a real application-by-reference-with-deixis effect, blocking free-form or non-deictic overrides.",
    "uk_deixis_in_application_claim_rejected_resolution":
        "A deixis-in-application claim is rejected because its claimed resolution is not reachable via the cited inserting program or is not label-consistent with the deictic provision the effect names.",
    "uk_deixis_in_application_resolved_reference_finding":
        "A validated deixis-in-application claim emits a non-replayable typed finding resolving the '(as inserted)' reference to a concrete applying provision, leaving the affected base text intact (the safe N4 under-application default).",
    "uk_deixis_in_application_finding_withheld_unvalidated":
        "An unvalidated deixis-in-application claim withholds its resolved-reference finding, so the N4 effect stays on the manual frontier byte-unchanged.",
    "uk_manual_frontier_range_to_container_resolution_candidate":
        "A range-to-container substitution whose target is a range of sibling units ('sections 12 to 14') resolved against a container with an uncertain member set, that an owned range-to-container claim can resolve by naming the concrete ordered member eids the range denotes.",
    "uk_range_to_container_claim_validated":
        "A range-to-container claim's owned resolution is well-formed, bound to a real range-to-container effect, and (when a live container is supplied) the resolved set is the contiguous member span between the endpoints, so it may emit a non-replayable resolved-members finding.",
    "uk_range_to_container_claim_rejected_schema":
        "A range-to-container claim is rejected because its kind/ids/container/range-endpoint/resolved-member/basis schema is malformed.",
    "uk_range_to_container_claim_rejected_source_mismatch":
        "A range-to-container claim is rejected because its source snippet or bound effect is not a real range-to-container effect, blocking free-form or single-unit overrides.",
    "uk_range_to_container_claim_rejected_member_consistency":
        "A range-to-container claim is rejected because its resolved member set is not the contiguous container span between the endpoints (a gap, stray, misordering, or an endpoint absent from the container).",
    "uk_range_to_container_resolved_members_finding":
        "A validated range-to-container claim emits a non-replayable typed finding naming the concrete ordered member eids the range denotes, leaving the affected base text intact (the safe under-application default for an uncertain container boundary).",
    "uk_range_to_container_finding_withheld_unvalidated":
        "An unvalidated range-to-container claim withholds its resolved-members finding, so the effect stays on the manual frontier byte-unchanged.",
    "uk_source_feed_reconciliation_claim_validated":
        "An N5 source/feed target-reconciliation claim's owned decision is well-formed, bound to a real child-qualified word-omission target-conflict effect, names two genuinely-different surfaces (source-named child vs feed-named parent), and resolves to one of them, so it may emit a reconciliation finding.",
    "uk_source_feed_reconciliation_claim_rejected_schema":
        "An N5 source/feed reconciliation claim is rejected because its kind/ids/named-targets/resolved-target/basis/effect-type/source-snippet schema is malformed.",
    "uk_source_feed_reconciliation_claim_rejected_source_mismatch":
        "An N5 source/feed reconciliation claim is rejected because its source snippet/effect-type or bound effect is not a real child-qualified word-omission target-mismatch source, blocking free-form or non-child-scoped overrides.",
    "uk_source_feed_reconciliation_claim_rejected_resolution":
        "An N5 source/feed reconciliation claim is rejected because the two named targets are identical, the resolved target is neither named surface, or the child-locatable basis's resolved child is absent from the supplied live target view.",
    "uk_source_feed_reconciliation_child_target_resolved":
        "A validated source-child-locatable N5 reconciliation claim emits a replayable child-target resolution naming the source-named child a downstream compiler may retarget the omission to (proved locatable in the live target); the gate itself mutates no base text.",
    "uk_source_feed_reconciliation_adjudication_finding":
        "A validated parent-authoritative or genuinely-ambiguous N5 reconciliation claim emits a non-replayable typed finding naming the authoritative surface, leaving the affected base text intact (the safe §2.1 default — never a silent over-omission).",
    "uk_source_feed_reconciliation_finding_withheld_unvalidated":
        "An unvalidated N5 source/feed reconciliation claim withholds its finding, so the source/feed target-conflict effect stays on the manual frontier byte-unchanged.",
    # -- Oracle-suspect (D3, #211/#219) feed-vs-consolidation contradiction ------
    "uk_oracle_suspect_claim_validated":
        "An authored oracle_suspect claim is well-formed and bound to reality — a compiled REPEAL op targets each claimed eId, the bound feed effect is an APPLIED repeal, and the oracle still retains each eId live — so its eIds are typed oracle_suspect (a feed-vs-consolidation publisher self-contradiction) and dropped from the oracle compare side where replay does not carry them; no replay forced.",
    "uk_oracle_suspect_claim_rejected_schema":
        "An oracle_suspect claim is rejected because its kind/ids/statute/effect-id/suspect-eids schema is malformed or names a different statute.",
    "uk_oracle_suspect_claim_rejected_no_repeal_op":
        "An oracle_suspect claim is rejected because no compiled REPEAL op targets a claimed suspect eId — replay did not apply the repeal, so there is no oracle contradiction to type.",
    "uk_oracle_suspect_claim_rejected_feed_not_applied":
        "An oracle_suspect claim is rejected because its bound feed effect is not an APPLIED repeal, so the feed did not authorise the removal the oracle would be contradicting.",
    "uk_oracle_suspect_claim_rejected_oracle_absent":
        "An oracle_suspect claim is rejected because the oracle does NOT retain a claimed suspect eId live, so there is no publisher self-contradiction to type oracle_suspect.",
    "uk_oracle_suspect_claim_store_residual":
        "A malformed oracle_suspect compare-store root or row is retained as a bounded evidence residual with a reason code and never treated as an empty, silently accepted claim set; valid neighbouring claims remain independently loadable.",
    "uk_oracle_suspect_claim_legacy_profile_refused":
        "A persisted bare-EID oracle_suspect row is explicitly retained on the legacy comparison-only profile; promotion to an exact rooted proof is refused because no subject coordinate, source-account root, keeper status, or landed-write chain may be inferred, and replay_authorized remains false.",
    "uk_manual_frontier_as_if_application_modification_out_of_scope":
        "An 'as if' application/modification effect treated as out of current replay scope.",
    "uk_manual_frontier_application_modification_payload_out_of_scope":
        "An application-modification payload treated as out of current replay scope.",
    "uk_manual_frontier_commencement_effect_out_of_scope":
        "A commencement effect treated as out of current text-replay scope (handled in the temporal lane).",
    "uk_manual_frontier_conditional_temporal_repeal_out_of_scope":
        "A conditional/temporal repeal treated as out of current text-replay scope.",
    "uk_manual_frontier_conditional_temporal_repeal_resolution_candidate":
        "A conditional/temporal repeal that an owned contingent-commencement claim can resolve by witnessing the trigger's (non-)commencement.",
    "uk_contingent_commencement_claim_validated":
        "A contingent-commencement claim's owned trigger resolution is well-formed, bound to a real conditional-temporal-repeal source, and witnessed, so it may gate replay.",
    "uk_contingent_commencement_claim_rejected_schema":
        "A contingent-commencement claim is rejected because its kind/resolution/deadline/trigger schema is malformed.",
    "uk_contingent_commencement_claim_rejected_source_mismatch":
        "A contingent-commencement claim is rejected because its source snippet or bound effect is not a real conditional-temporal-repeal shape, blocking free-form overrides.",
    "uk_contingent_commencement_claim_rejected_witness":
        "A contingent-commencement claim is rejected because its commenced/did-not-commence resolution lacks (or wrongly carries) the SI/date witness within the contingency window.",
    "uk_contingent_commencement_repeal_applied_at_pit":
        "A validated contingent-commencement claim applies its conditional repeal at a PIT past the deadline because the owned resolution is the trigger the repeal fires on.",
    "uk_contingent_commencement_repeal_withheld_pre_deadline":
        "A validated contingent-commencement claim withholds its conditional repeal because the PIT is before the contingency deadline.",
    "uk_contingent_commencement_repeal_withheld_trigger_not_fired":
        "A validated contingent-commencement claim withholds its conditional repeal because the owned resolution is not the trigger the repeal fires on, preventing over-repeal.",
    "uk_manual_frontier_same_moment_cross_act_precedence_resolution_candidate":
        "A same-moment cross-act incompatible-payload conflict that an owned same-moment-precedence claim can resolve by naming which affecting act prevails on a recognized basis.",
    "uk_same_moment_cross_act_incompatible_payload_withheld":
        "An unresolved same-moment cross-act incompatible-payload conflict is withheld at the effect admission boundary; no lexical affecting-act order is allowed to mutate legal state before an owned precedence claim proves a winner.",
    "uk_effect_same_moment_cross_act_precedence_required":
        "A source effect participating in an unresolved same-moment cross-act incompatible-payload conflict is rejected with an effect-level conservation witness until a validated precedence claim authorizes the collision.",
    "uk_same_moment_precedence_claim_validated":
        "A same-moment-precedence claim is well-formed, bound to a real detected cross-act conflict with exactly those acts, and names a conflicting act as winner on a recognized basis, so it may resolve the ordering ambiguity.",
    "uk_same_moment_precedence_claim_rejected_schema":
        "A same-moment-precedence claim is rejected because its kind/date/target/acts/winner/basis schema is malformed.",
    "uk_same_moment_precedence_claim_rejected_conflict_binding":
        "A same-moment-precedence claim is rejected because it does not bind to a real detected same-moment cross-act conflict with exactly those acts (or names a winner effect outside it), blocking free-form overrides.",
    "uk_same_moment_precedence_claim_rejected_basis":
        "A same-moment-precedence claim is rejected because its winner is not one of the conflicting acts or its basis is not a recognized precedence kind.",
    "uk_manual_frontier_empty_type_whole_act_action_out_of_scope":
        "A whole-Act action with an empty effect type treated as out of scope.",
    "uk_manual_frontier_external_act_target_out_of_scope":
        "An effect targeting an external Act (not the statute under replay) treated as out of scope.",
    "uk_manual_frontier_definition_child_and_tail_substitution_candidate":
        "A definition child-and-tail substitution at the frontier of deterministic lowering.",
    "uk_manual_frontier_definition_child_structural_insert_candidate":
        "A definition child structural insert needing manual confirmation.",
    "uk_manual_frontier_definition_child_structural_substitution_candidate":
        "A definition child structural substitution needing manual confirmation.",
    "uk_manual_frontier_nested_definition_child_structural_substitution_candidate":
        "A nested definition child structural substitution needing manual confirmation.",
    "uk_manual_frontier_definition_anchor_tail_insert_candidate":
        "A definition-anchor tail insert needing manual confirmation.",
    "uk_manual_frontier_definition_entry_substitution_candidate":
        "A whole definition-entry substitution at the frontier of deterministic lowering.",
    "uk_manual_frontier_definition_list_end_insert_candidate":
        "A definition insert at a list end needing manual placement judgement.",
    "uk_manual_frontier_definition_range_to_end_source_context_insufficient":
        "A definition range-to-end effect whose source context is insufficient to lower.",
    "uk_manual_frontier_definition_article_source_insufficient":
        "A definitions article for an Order or Rules instrument with no canonical amendment/application owner remains source-insufficient at the manual frontier rather than inventing a mutation of the affected Act.",
    "uk_manual_frontier_definition_target_fragment_source_insufficient":
        "A definition-target fragment effect whose source is insufficient to pin the target.",
    "uk_manual_frontier_sentence_scoped_repeated_insert_candidate":
        "A sentence-scoped repeated insert needing manual confirmation of scope.",
    "uk_manual_frontier_source_carried_multi_subunit_text_rewrite_candidate":
        "A source-carried multi-subunit text rewrite needing manual confirmation.",
    "uk_manual_frontier_source_carried_child_tail_text_rewrite_candidate":
        "A source-carried child-tail text rewrite needing manual confirmation.",
    "uk_manual_frontier_source_carried_structured_tail_substitution_candidate":
        "A source-carried structured-tail substitution needing manual confirmation.",
    "uk_manual_frontier_source_carried_structured_text_patch_candidate":
        "A source-carried structured text patch needing manual confirmation.",
    "uk_manual_frontier_relative_other_place_occurrence_candidate":
        "A relative 'other place' occurrence-scoped effect needing manual confirmation.",
    "uk_manual_frontier_referent_qualified_text_substitution_candidate":
        "A referent-qualified text substitution needing manual confirmation of the referent.",
    "uk_manual_frontier_scoped_occurrence_text_patch_with_exclusions_candidate":
        "A scoped-occurrence text patch carrying exclusions needing manual confirmation.",
    "uk_manual_frontier_scoped_occurrence_program_exclusion_candidate":
        "A scoped-occurrence program with an exclusion needing manual confirmation.",
    "uk_manual_frontier_scoped_occurrence_substitution_with_exclusions":
        "A scoped-occurrence substitution carrying exclusions at the manual frontier.",
    "uk_manual_frontier_structural_sibling_insert_candidate":
        "A structural sibling insert needing manual confirmation of position.",
    "uk_manual_frontier_deictic_structural_sibling_insert_candidate":
        "A deictic structural sibling insert needing manual confirmation of the referenced position.",
    "uk_manual_frontier_structural_child_range_substitution_candidate":
        "A structural child-range substitution needing manual confirmation.",
    "uk_manual_frontier_heading_facet_candidate":
        "A heading-facet effect at the frontier of deterministic heading lowering.",
    "uk_manual_frontier_crossheading_candidate":
        "A crossheading effect at the frontier of deterministic crossheading lowering.",
    "uk_manual_frontier_table_crossheading_candidate":
        "A table-crossheading effect at the frontier of deterministic lowering.",
    "uk_manual_frontier_crossheading_source_target_mismatch":
        "A crossheading effect whose source and target disagree, left to manual review.",
    "uk_manual_frontier_schedule_note_candidate":
        "A schedule-note effect at the frontier of deterministic lowering.",
    "uk_manual_frontier_whole_act_word_level_text_patch_candidate":
        "A whole-Act word-level text patch needing manual confirmation of occurrence scope.",
    "uk_manual_frontier_partial_whole_act_repeal_candidate":
        "A partial whole-Act repeal needing manual confirmation of the affected span.",
    "uk_manual_frontier_savings_qualified_text_omission_candidate":
        "A text omission qualified by a savings clause needing manual confirmation of scope.",
    "uk_manual_frontier_amendment_table_payload_without_row_context":
        "An amendment-table payload lacking row context, left to manual review.",
    "uk_manual_frontier_amount_specified_source_target_mismatch":
        "An 'amount specified' effect whose source amount and target disagree, left to manual review.",
    "uk_manual_frontier_child_qualified_word_omission_target_mismatch":
        "A child-qualified word omission whose target does not match, left to manual review.",
    "uk_manual_frontier_cross_container_renumber_candidate":
        "A renumber spanning containers needing manual confirmation.",
    "uk_manual_frontier_deictic_text_patch_source_insufficient":
        "A deictic text patch whose source context is insufficient to resolve the referent.",
    "uk_manual_frontier_effect_metadata_carried_text_patch_candidate":
        "An effect-metadata-carried text patch needing manual confirmation.",
    "uk_manual_frontier_effect_metadata_schedule_paragraph_range_to_part_renumber_candidate":
        "A schedule paragraph-range-to-part renumber inferred from effect metadata, needing confirmation.",
    "uk_manual_frontier_effect_metadata_unsupported_renumber_candidate":
        "An effect-metadata renumber with no supported lowering, left to manual review.",
    "uk_manual_frontier_labeled_child_end_range_candidate":
        "A labelled child end-range effect needing manual confirmation of the range.",
    "uk_manual_frontier_mixed_body_heading_text_substitution_split":
        "A mixed body+heading text substitution split into parts at the manual frontier.",
    "uk_manual_frontier_mixed_structural_definition_repeal_split":
        "A mixed structural+definition repeal split into parts at the manual frontier.",
    "uk_manual_frontier_mixed_structural_text_rewrite_split":
        "A mixed structural+text rewrite split into parts at the manual frontier.",
    "uk_manual_frontier_multi_enactment_specified_provisions_text_patch":
        "A text patch over specified provisions across multiple enactments, left to manual review.",
    "uk_manual_frontier_structural_pseudo_definition_entry_placement_candidate":
        "A pseudo-definition entry whose structural placement needs manual confirmation.",
    "uk_manual_frontier_structural_pseudo_definition_source_insufficient":
        "A pseudo-definition structural effect whose source is insufficient to place it.",
    "uk_manual_frontier_schedule_table_end_rows_payload_source_insufficient":
        "A schedule table-end rows insert whose payload source is insufficient to lower.",
    "uk_manual_frontier_table_column_insert_candidate":
        "A table-column insert needing manual confirmation of position.",
    "uk_manual_frontier_table_deictic_this_subsection_insert":
        "A deictic 'this subsection' table insert needing manual confirmation of the referent.",
    "uk_manual_frontier_table_entry_candidate":
        "A table-entry effect at the frontier of deterministic table lowering.",
    "uk_manual_frontier_table_entry_deictic_candidate":
        "A deictic table-entry effect needing manual confirmation of the referent.",
    "uk_manual_frontier_table_entry_placement_insert":
        "A table-entry placement insert needing manual confirmation of position.",
    "uk_manual_frontier_text_patch_postimage_chain_gap":
        "A text patch whose post-image cannot be chained from a prior patch, recorded as a chain gap.",
    "uk_manual_frontier_text_patch_preimage_chain_gap":
        "A text patch whose pre-image cannot be chained from a prior patch, recorded as a chain gap.",
    "uk_manual_frontier_text_patch_target_source_chain_gap":
        "A text patch whose target/source chain has a gap, recorded rather than guessed through.",
    "uk_manual_frontier_unquoted_preimage_substitution_source_insufficient":
        "An unquoted-preimage substitution whose source is insufficient to fix the preimage.",
    "uk_savings_scoped_omission_claim_validated":
        "A savings-scoped omission claim's owned scope is well-formed, bound to a real savings-qualified omission effect, and coherent against the target, so it may emit a non-replayable preserved-scope finding.",
    "uk_savings_scoped_omission_claim_rejected_schema":
        "A savings-scoped omission claim is rejected because its kind/ids/target/omitted-text/anchor/saving-basis/scope/snippet schema is malformed.",
    "uk_savings_scoped_omission_claim_rejected_source_mismatch":
        "A savings-scoped omission claim is rejected because its source snippet or bound effect is not a real savings-qualified text omission, blocking free-form or unconditional-omission overrides.",
    "uk_savings_scoped_omission_claim_rejected_scope":
        "A savings-scoped omission claim is rejected because its saving scope predicate is not anchored to the saving clause, not distinct from the omitted span, or (for the cross-reference basis) names no reference target.",
    "uk_savings_scoped_omission_preserved_scope_finding":
        "A validated savings-scoped omission claim emits a non-replayable typed finding recording the saving's preserved scope, leaving the affected base text intact (the safe under-application default; never a silent over-omission).",
    "uk_savings_scoped_omission_finding_withheld_unvalidated":
        "An unvalidated savings-scoped omission claim withholds its preserved-scope finding, so the omission stays on the manual frontier byte-unchanged.",
    "uk_manual_frontier_non_textual_modification_overlay_candidate":
        "A non-textual application/modification overlay (OPC Guidance 6.9) — an instrument applies/modifies/excludes/disapplies/restricts a provision for a scope/window without editing its text ('modified', 'excluded (temp.)', 'restricted') — that an owned application-overlay claim (M5) can record as a typed non-replayable overlay finding.",
    "uk_application_overlay_claim_validated":
        "An application-overlay claim's owned determination is well-formed, bound to a real out-of-scope non-textual application/modification effect, and scope-consistent (predicate matches the recorded scope kind; window coherent), so it may emit a non-replayable recorded-overlay finding.",
    "uk_application_overlay_claim_rejected_schema":
        "An application-overlay claim is rejected because its kind/ids/target/overlay-kind/scope-kind/applying-instrument/scope-predicate schema is malformed.",
    "uk_application_overlay_claim_rejected_source_mismatch":
        "An application-overlay claim is rejected because its source snippet or bound effect is not a real non-textual application/modification effect (blocking free-form and textual-amendment overrides), or it claims an M6 deixis resolution for a non-deictic source.",
    "uk_application_overlay_claim_rejected_scope_consistency":
        "An application-overlay claim is rejected because its scope predicate does not match the recorded scope kind, an unconditional overlay wrongly carries a predicate, or its temporal window is not a coherent bounded window.",
    "uk_application_overlay_recorded_overlay_finding":
        "A validated application-overlay claim emits a non-replayable typed finding recording the scoped application/modification reading (target, overlay kind, scope predicate, temporal window, applying instrument), leaving the affected base text intact (the application dimension is an overlay relation, not a coordinate; the safe under-application default).",
    "uk_application_overlay_finding_withheld_unvalidated":
        "An unvalidated application-overlay claim withholds its recorded-overlay finding, so the application/modification effect stays on the manual frontier byte-unchanged.",
    "uk_manual_claim_bound_effect_missing_rejected":
        "An authored UK manual claim names an effect id absent from the loaded statute feed; production claim promotion is withheld and the missing source-effect binding remains a typed blocking residual.",

    # -- Nonstructural series admission / schedule words-before-table -----------
    "uk_effect_nonstructural_substituted_series_all_inserts_admitted":
        "A nonstructural 'substituted for ss. X-Y' feed row whose targets all lower to source-backed after-anchor inserts (letter-suffix provisions absent from the base) is admitted into replay as a whole series rather than under-applied.",
    "uk_effect_schedule_words_before_table_substitution_lowered":
        "A schedule paragraph 'for the words before the table substitute' formula carrying lettered sibling paragraphs is lowered as a replace on the base paragraph plus bounded inserts of the sibling paragraphs after it, rather than misreading the inner omit/insert text as schedule-list-entry repeals.",
    "uk_effect_schedule_words_before_table_substitution_sibling_deferred_to_base":
        "A per-target call for a sibling paragraph (e.g. 161A/161B) of a 'words before the table substitute' block is consumed without separate lowering and records a typed deferral to the base-target effect (which lowers the whole P1 series), making the deferral visible in the census rather than a silent drop.",

    # -- Savings-qualified whole-target repeal block ----------------------------
    "uk_effect_savings_reference_text_repeal_admitted":
        "A source-bound savings-qualified repeal whose canonical lowering result contains only witnessed structural repeal/text-delete operations is admitted; the savings reference remains an applicability-evidence rider and does not widen the text mutation.",
    "uk_effect_savings_reference_text_repeal_rejected":
        "A source-bound savings-qualified repeal is rejected from the promotion lane because lowering emitted a blocking diagnostic, no typed repeal, a missing source witness, or a widening/non-repeal operation shape.",
    "uk_effect_savings_references_qualified_repeal_blocked":
        "A whole-target repeal/omission carrying a savings reference to an explicit schedule of the affecting instrument is blocked when no bounded source-owned text mutation is proved, rather than guessing through an unresolved saved-effect or payload boundary.",

    # -- Manual-frontier: source adjudication verdicts --------------------------
    "uk_manual_frontier_body_section_schedule_payload_candidate":
        "A body-section replacement whose extracted schedule payload contains no matching section-like unit is left to manual review to decide how the schedule structure maps onto the body section before replay.",
    "uk_manual_frontier_devolved_extent_limited_repeal_out_of_scope":
        "A whole-Act repeal under a devolved instrument repeals the Act only as it extends to that devolved territory; current replay does not materialize territorial-extent slices, so the row is out of scope.",
    "uk_manual_frontier_incorporation_of_enactments_out_of_scope":
        "An incorporation-of-enactments uptake article (not a direct text/tree mutation of the affected statute) is treated as out of replay scope rather than lowered as a structural amendment.",
    "uk_manual_frontier_savings_references_qualified_repeal_candidate":
        "A whole-target repeal qualified by an explicit savings-schedule reference is held at the manual frontier until a claim or future compiler owns the savings scope and affected-target boundary instead of applying an unconditional structural repeal.",

    # -- Overlay-authorization audit (D8, Tier B PR4) --------------------------
    "overlay_default_effect_execution_authorization_false":
        "The D8 §2.10 deterministic firewall rule id for overlay-tagged IRNode carrying effect_execution_authorization=True without a matching ExecutionAuthorization promotion event.",

    # -- Apply receipt contract (§2.3 / §4 WriteReceipt divergence-naming) -----
    "uk_section_renumber_relabel":
        "A UK RENUMBER op's bound_target_path (source label) vs landed_primary_path "
        "(destination label) divergence is the typed named migration for a "
        "provision relabel/renumber — stamped on the per-op WriteReceipt's "
        "migration_rule_ids by uk_legislation.uk_write_receipts.emit_uk_op_receipt "
        "so the §1.6 unstated-migration invariant's identity migration has a named "
        "owner. The receipt then audits as `qualified` (named-rule-explained "
        "divergence), not a `violation`, in core.observed_write_audit; mirrors "
        "SE's single `se_renumber_relabel` and NO's `no_section_renumber_relabel` "
        "(one id per family, the broad RENUMBER owner).",
    "uk_write_receipt.insert_copy_on_write_parent":
        "A top-level UK INSERT whose immutable IR diff is rooted at the containing body or supplements parent retains its semantic created target and records this named physical-parent evidence rule; only a path-related copy-on-write footprint is qualified, while unrelated paths remain a violation.",

    # -- Post-catalog UK source/replay hardening ------------------------------
    "uk_appropriate_place_claim_rejected_numeric_witness":
        "An appropriate-place claim carrying a malformed numeric position witness is rejected before it can name an executable insertion slot.",
    "uk_effect_after_paragraph_insert_connector_payload_shape_rejected":
        "An after-paragraph connector insert with a malformed payload carrier is rejected instead of defaulting its structural kind or target.",
    "uk_effect_after_paragraph_insert_connector_carrier_shape_rejected":
        "An after-paragraph connector carrier with a malformed mapping, anchor target, or anchor patch is retained as a blocking residual before any text patch or sibling insert is emitted.",
    "uk_effect_after_paragraph_insert_labelled_series_anchor_patch_kind_rejected":
        "A labelled after-paragraph series whose source-owned punctuation patch kind is absent or unknown is rejected rather than choosing append semantics.",
    "uk_effect_after_paragraph_insert_labelled_series_payload_shape_rejected":
        "A labelled after-paragraph series with a malformed carrier, payload sequence, or payload field is retained as a blocking residual rather than coercing an address or sibling node.",
    "uk_effect_after_paragraph_insert_single_label_payload_shape_rejected":
        "A single-label after-paragraph insert with a malformed payload mapping or granularity is rejected before a sibling operation is emitted.",
    "uk_effect_after_paragraph_insert_single_label_carrier_shape_rejected":
        "A single-label after-paragraph carrier with a malformed mapping or anchor field is retained as a blocking residual before any sibling insert is emitted.",
    "uk_effect_after_section_subsection_range_insert_payload_shape_rejected":
        "A subsection-range insertion whose extracted BlockAmendment or ordered labels are malformed is retained as a blocking residual, never an empty operation list.",
    "uk_effect_after_section_subsection_range_insert_carrier_shape_rejected":
        "A subsection-range insertion carrier with a malformed mapping or anchor field is retained as a blocking residual before any sibling range operation is emitted.",
    "uk_effect_malformed_table_geometry":
        "A table operation with malformed geometry is rejected at the table resolver boundary so a coercive row or column coordinate cannot authorize a mutation.",
    "uk_effect_repeal_table_column_words_text_repeal":
        "A repeal-table column-words instruction deletes only the source-named words in the proved table column and preserves other cells.",
    "uk_effect_source_carried_structured_tail_payload_kind_rejected":
        "A source-carried structured-tail substitution with an unknown payload kind is rejected instead of being coerced to a paragraph replacement.",
    "uk_effect_source_carried_structured_tail_payload_shape_rejected":
        "A source-carried structured-tail substitution with a malformed carrier, payload sequence, or payload field is retained as a blocking residual rather than coercing a child replacement.",
    "uk_effect_source_parent_flattened_child_range_replacement":
        "A bounded flattened-parent child-range substitution rewrites only the uniquely anchored host text and materializes the source-labelled child range.",
    "uk_effect_table_coordinated_first_second_columns_direct_row_insert":
        "A source instruction coordinating first- and second-column entries emits one row with the two independently witnessed cell payloads.",
    "uk_effect_table_distinct_first_second_columns_row_insert":
        "A table insert naming distinct first and second columns preserves their separate source payloads when constructing the row.",
    "uk_effect_table_each_column_entry_independent_anchor":
        "A per-column table-entry insert resolves each named column anchor independently instead of reusing a sibling-column match.",
    "uk_effect_table_each_column_final_words_row_insert":
        "A final-words table-row insert appends the source-named text to each proved column without widening into a whole-row replacement.",
    "uk_effect_table_entry_group_source_column_witness_recovered":
        "A grouped table-entry row recovers a source column only from the bounded source witness and retains that recovery as evidence.",
    "uk_effect_table_entry_row_replace_direct_text_following_entries":
        "A table-row replacement using direct following entries replaces the one source-proved row while preserving non-target columns and siblings.",
    "uk_effect_table_entry_row_replace_source_anchor_citation_stem":
        "A table-row replacement resolves an abbreviated source anchor only through its exact citation stem and a unique live row.",
    "uk_effect_table_entry_row_replace_source_parent_following_entries":
        "A parent-scoped following-entry row replacement consumes only the source-parent row payload and leaves adjacent table rows untouched.",
    "uk_effect_table_entry_row_selector_numeric_witness_rejected":
        "A table-row selector with a non-numeric row or column witness is rejected before geometry resolution can coerce it into a coordinate.",
    "uk_effect_table_entry_row_target_title_this_act_alias_resolved":
        "A table-row target titled 'this Act' is resolved to the affecting Act only when the source title witness proves that alias.",
    "uk_effect_table_first_second_columns_row_insert":
        "A first/second-column table instruction emits one bounded row with explicit column ownership rather than a host-text append.",
    "uk_effect_table_reference_group_cells_text_patch":
        "A reference-group table patch rewrites only the uniquely selected cells named by the source reference group.",
    "uk_effect_table_regulations_principal_act_target_title_alias":
        "A regulations table target using a principal-Act title alias is admitted only after the source title resolves to one affected provision.",
    "uk_effect_table_relating_anchor_exact_patch_preimage":
        "An abbreviated relating-cell patch carries its exact source preimage and may edit it only in one proved target-column cell.",
    "uk_effect_table_source_live_column_recovery":
        "A source-to-live table-column recovery maps only the explicitly witnessed columns and remains blocked when the mapping is ambiguous.",
    "uk_effect_table_source_parent_context_bounded_at_nearest_non_table_provision":
        "Inherited table context is bounded at the nearest non-table source provision so a child claim cannot smuggle a distant table payload.",
    "uk_effect_table_source_parent_table_context_recovered":
        "A table selector recovers its source-parent table context only from a unique enclosing source carrier.",
    "uk_effect_table_typed_target_entry_group_relating_row":
        "A typed target that names an entry group permits relating-row resolution only after one descendant table and one matching row are proved.",
    "uk_effect_table_typed_target_table_carrier":
        "A typed table target carries table authority only when its named provision has one unique descendant table.",
    "uk_effect_table_direct_payload_carrier":
        "A direct source-owned tabular payload proves the containing provision's table carrier before broad source-parent wording can alter column geometry.",

    # -- Source-pinned manual-claim validation and replay ---------------------
    "uk_historical_source_chain_commencement_tax_year_start":
        "A historical source-chain claim uses the source-owned tax-year commencement boundary and does not infer a different timeline date.",
    "uk_historical_source_chain_insertion_claim_rejected_commencement":
        "A historical insertion claim with an incoherent commencement date is rejected before operation preparation.",
    "uk_historical_source_chain_insertion_claim_rejected_commencement_source":
        "A historical insertion claim lacking an authoritative commencement source is rejected rather than inventing a date.",
    "uk_historical_source_chain_insertion_claim_rejected_schema":
        "A historical insertion claim with malformed identifiers, target, or payload schema is rejected at deserialization/validation.",
    "uk_historical_source_chain_insertion_claim_rejected_source_hash":
        "A historical insertion claim whose source hash does not match the witnessed artifact is rejected.",
    "uk_historical_source_chain_insertion_claim_rejected_source_missing":
        "A historical insertion claim whose named source artifact is unavailable is retained as a blocking source residual.",
    "uk_historical_source_chain_insertion_claim_rejected_source_shape":
        "A historical insertion claim whose source clause is not the owned insertion grammar is rejected without replay authority.",
    "uk_historical_source_chain_insertion_claim_rejected_statute":
        "A historical insertion claim bound to the wrong affected statute is rejected rather than retargeted.",
    "uk_historical_source_chain_insertion_claim_validated":
        "A historical insertion claim is validated only when its source identity, hash, clause, target, and commencement witnesses agree.",
    "uk_historical_source_chain_insertion_duplicate_effect_rejected":
        "A historical insertion claim duplicating an existing effect row is rejected so the source chain cannot double-apply an amendment.",
    "uk_historical_source_chain_insertion_effect_emitted":
        "A validated historical insertion claim gates ordinary effect compilation and emits a source-witnessed insertion operation.",
    "uk_historical_source_chain_insertion_withheld":
        "An unvalidated historical insertion claim withholds its operation and leaves the source omission visible on the manual frontier.",
    "uk_historical_source_chain_substitution_claim_rejected_commencement":
        "A historical substitution claim with an incoherent commencement date is rejected before operation preparation.",
    "uk_historical_source_chain_substitution_claim_rejected_schema":
        "A historical substitution claim with malformed identifiers, target, or replacement schema is rejected at validation.",
    "uk_historical_source_chain_substitution_claim_rejected_source_hash":
        "A historical substitution claim whose source hash does not match the witnessed artifact is rejected.",
    "uk_historical_source_chain_substitution_claim_rejected_source_missing":
        "A historical substitution claim whose named source artifact is unavailable remains a blocking residual.",
    "uk_historical_source_chain_substitution_claim_rejected_source_shape":
        "A historical substitution claim whose source clause is outside the owned grammar is rejected without inventing a text patch.",
    "uk_historical_source_chain_substitution_claim_rejected_statute":
        "A historical substitution claim bound to the wrong affected statute is rejected rather than broadened to a live match.",
    "uk_historical_source_chain_substitution_claim_validated":
        "A historical substitution claim is validated only when its source identity, hash, clause, target, replacement, and commencement agree.",
    "uk_historical_source_chain_substitution_duplicate_effect_rejected":
        "A historical substitution claim duplicating an existing effect row is rejected to prevent double application.",
    "uk_historical_source_chain_substitution_effect_emitted":
        "A validated historical substitution claim gates ordinary effect compilation and emits a source-witnessed substitution operation.",
    "uk_historical_source_chain_substitution_schedule_payload_link_validated":
        "A historical substitution schedule payload link is accepted only when the source-named payload resolves to the claimed effect.",
    "uk_historical_source_chain_substitution_withheld":
        "An unvalidated historical substitution claim withholds its operation and preserves the unresolved source gap.",
    "uk_historical_table_chain_substitution_claim_rejected_commencement":
        "A historical table-chain claim with an incoherent commencement date is rejected before table preparation.",
    "uk_historical_table_chain_substitution_claim_rejected_commencement_source":
        "A historical table-chain claim lacking an authoritative commencement source is rejected rather than dated by fallback.",
    "uk_historical_table_chain_substitution_claim_rejected_schema":
        "A historical table-chain claim with malformed identity, table, or payload fields is rejected at validation.",
    "uk_historical_table_chain_substitution_claim_rejected_source_hash":
        "A historical table-chain claim whose source hash mismatches the artifact is rejected.",
    "uk_historical_table_chain_substitution_claim_rejected_source_missing":
        "A historical table-chain claim whose named source artifact is unavailable remains a blocking residual.",
    "uk_historical_table_chain_substitution_claim_rejected_source_shape":
        "A historical table-chain claim outside the owned source-table grammar is rejected without copying a consolidated table.",
    "uk_historical_table_chain_substitution_claim_rejected_statute":
        "A historical table-chain claim bound to the wrong affected statute is rejected rather than retargeted.",
    "uk_historical_table_chain_substitution_claim_validated":
        "A historical table-chain claim is validated only when its source identity, hash, table shape, target, and timing agree.",
    "uk_historical_table_chain_substitution_duplicate_effect_rejected":
        "A historical table-chain claim duplicating an existing effect row is rejected to prevent duplicate table mutation.",
    "uk_historical_table_chain_substitution_effect_emitted":
        "A validated historical table-chain claim gates preparation of a source-witnessed physical table substitution.",
    "uk_historical_table_chain_substitution_payload_preparation_rejected":
        "A historical table-chain payload that cannot be prepared from the owned source witness is rejected before replay.",
    "uk_historical_table_chain_substitution_unique_descendant_replay":
        "A validated historical table-chain substitution replays only against one unique descendant table and preserves non-target cells.",
    "uk_historical_table_chain_substitution_withheld":
        "An unvalidated historical table-chain claim withholds its physical table operation and records the unresolved chain.",
    "uk_historical_table_effect_claim_rejected_commencement":
        "A historical table-effect claim with an incoherent commencement date is rejected before table operation emission.",
    "uk_historical_table_effect_claim_rejected_schema":
        "A historical table-effect claim with malformed identity, target, or row schema is rejected at validation.",
    "uk_historical_table_effect_claim_rejected_source_hash":
        "A historical table-effect claim whose source hash mismatches its artifact is rejected.",
    "uk_historical_table_effect_claim_rejected_source_missing":
        "A historical table-effect claim whose source artifact is unavailable remains a blocking residual.",
    "uk_historical_table_effect_claim_rejected_source_shape":
        "A historical table-effect claim outside the owned source-table grammar is rejected without oracle-derived row content.",
    "uk_historical_table_effect_claim_rejected_statute":
        "A historical table-effect claim bound to the wrong affected statute is rejected rather than widened.",
    "uk_historical_table_effect_claim_validated":
        "A historical table-effect claim is validated only when source identity, hash, table shape, target, and timing agree.",
    "uk_historical_table_effect_duplicate_effect_rejected":
        "A historical table-effect claim duplicating an existing effect row is rejected to prevent duplicate replay.",
    "uk_historical_table_effect_effect_emitted":
        "A validated historical table-effect claim gates the ordinary source-witnessed table operation.",
    "uk_historical_table_effect_source_parent_table_context":
        "A historical table-effect claim carries its source-parent table context as evidence for the bounded replay resolver.",
    "uk_historical_table_effect_withheld":
        "An unvalidated historical table-effect claim withholds its operation and preserves the source gap.",
    "uk_historical_text_effect_at_end_section_source_parse":
        "A source-pinned historical text effect parses the exact unparenthesized at-end section form into a typed append payload.",
    "uk_historical_text_effect_claim_rejected_commencement":
        "A historical text-effect claim with an incoherent commencement date is rejected before replay.",
    "uk_historical_text_effect_claim_rejected_schema":
        "A historical text-effect claim with malformed identifiers, target, or inserted text is rejected at validation.",
    "uk_historical_text_effect_claim_rejected_source_hash":
        "A historical text-effect claim whose source hash mismatches its artifact is rejected.",
    "uk_historical_text_effect_claim_rejected_source_missing":
        "A historical text-effect claim whose source artifact is unavailable remains a blocking residual.",
    "uk_historical_text_effect_claim_rejected_source_provision":
        "A historical text-effect claim naming the wrong source provision is rejected rather than mined from a neighbouring clause.",
    "uk_historical_text_effect_claim_rejected_source_shape":
        "A historical text-effect claim outside the owned at-end source grammar is rejected without inventing an append.",
    "uk_historical_text_effect_claim_rejected_source_statute":
        "A historical text-effect claim bound to the wrong source statute is rejected rather than retargeted.",
    "uk_historical_text_effect_claim_rejected_target":
        "A historical text-effect claim whose target is not the source-named section is rejected.",
    "uk_historical_text_effect_claim_validated":
        "A historical text-effect claim is validated only when source identity, hash, provision, target, text, and timing agree.",
    "uk_historical_text_effect_duplicate_rejected":
        "A historical text-effect claim duplicating an existing effect row is rejected to prevent duplicate append.",
    "uk_historical_text_effect_emitted":
        "A validated historical text-effect claim gates the ordinary source-witnessed text operation.",
    "uk_historical_text_effect_withheld":
        "An unvalidated historical text-effect claim withholds its operation and leaves the missing source row visible.",

    # -- Manual-store, oracle projection, and replay invariant receipts --------
    "uk_manual_claim_store_residual":
        "A malformed or unknown manual-claim row is retained as a typed store residual instead of being silently discarded.",
    "uk_oracle_all_structural_descendants_zombie_elided":
        "An oracle projection elides only a structural wrapper whose descendants are all repealed shells and whose own content is non-substantive metadata.",
    "uk_replay_historical_table_chain_substitution_applied":
        "Replay records successful application of a validated historical table-chain substitution as a source-witnessed event.",
    "uk_replay_historical_table_chain_substitution_unresolved":
        "Replay records a historical table-chain substitution as unresolved when its unique source-owned table or preimage proof is absent.",
    "uk_replay_malformed_fragment_substitution_provenance":
        "Replay rejects malformed fragment-substitution provenance before any text replacement can consume it.",
    "uk_replay_malformed_provenance_selector":
        "Replay rejects malformed selector provenance before it can be coerced into a different target, table, or coordinate.",
    "uk_replay_malformed_rewrite_witness_provenance":
        "Replay rejects malformed rewrite-witness provenance before it can authorize a text or structural mutation.",
    "uk_replay_malformed_statute_metadata":
        "Replay rejects malformed statute metadata at target lookup instead of deriving identity from a lossy field.",
    "uk_replay_malformed_target_address":
        "Replay rejects a malformed LegalAddress path, facet, root, or ordinal carrier before target lookup can coerce it into a different legal target.",
    "uk_replay_malformed_table_geometry":
        "Replay rejects malformed table geometry before row or column placement can be selected by coercion.",
    "uk_replay_strict_fold_exit_dossier_gate":
        "The strict fold-exit gate admits a replay dossier only when conservation, mutation-boundary, and guard-liveness receipts are complete.",
    "uk_replay_table_entry_group_source_column_resolved":
        "Replay records source-column resolution for an entry group only after the source witness and live geometry agree.",
    "uk_replay_table_entry_row_anchor_prefix_exact_resolved":
        "Replay resolves a table-row anchor by an exact source prefix only when one live row matches and no sibling is broadened.",
    "uk_replay_table_entry_row_replace_preserve_non_target_columns":
        "Replay replaces only the named table-row column span and preserves every non-target column unchanged.",
    "uk_replay_table_entry_row_source_alias_resolved":
        "Replay resolves a source table alias only through its typed statutory alias witness and a unique live table.",
    "uk_replay_table_relating_anchor_exact_patch_preimage_resolved":
        "Replay applies an exact patch preimage only in the one source-named relating cell that uniquely contains it.",
    "uk_replay_table_source_live_column_recovery":
        "Replay records a source/live table-column recovery only after the typed correspondence and live preimage are both unique.",
}

# Recent UK source-chain and table geometry owners are kept in this explicit
# additive block so the anti-drift catalog remains complete when those owners
# are introduced in a separate frontend lane.  These are not catch-all
# descriptions: each statement names the bounded source witness or refusal
# that the corresponding rule emits.
_UK_RULE_SPECS.update(
    {
        "uk_effect_source_parent_each_provision_after_anchor_insert_text_patch":
            "A child provision row under an 'In each of the following provisions, after X insert Y' parent lowers to the parent's exact quoted anchor and replacement, bounded by the nearest source instruction.",
        # -- Table source selectors / geometry ---------------------------------
        "uk_appropriate_place_claim_rejected_numeric_witness":
            "An appropriate-place claim carrying only a numeric position witness is rejected because a number does not identify an owned sibling or source-defined insertion slot.",
        "uk_appropriate_place_claim_rejected_target_carrier":
            "An appropriate-place table-row claim is rejected when its typed target LegalAddress is missing, malformed, or disagrees with the source/list witness; the display EID cannot authorize replay.",
        "uk_appropriate_place_insert_withheld_target_carrier":
            "An appropriate-place table-row insert is withheld when the validated typed target carrier is absent or stale, preserving the claim as a conserved blocking residual.",
        "uk_effect_trailing_repeal_typed_target_carrier_missing":
            "A replacement's source-owned trailing repeal tail is withheld when no canonical typed target carrier reaches the tail lowerer; a path-only display reference cannot authorize replay.",
        "uk_effect_trailing_repeal_typed_target_carrier_mismatch":
            "A replacement's trailing repeal tail is withheld when its typed target carrier disagrees with the canonical affected target root/path/ordinal frame.",
        "uk_effect_malformed_table_geometry":
            "A table mutation with malformed row/cell geometry is refused before replay, retaining the offending geometry as a typed source residual rather than guessing a table shape.",
        "uk_effect_repeal_table_column_words_text_repeal":
            "A repeal-table row naming words in one column lowers to a bounded text repeal of those resolved cells and does not remove the surrounding row or other columns.",
        "uk_effect_source_parent_flattened_child_range_replacement":
            "A flattened child range carried by a source parent is lowered only across the parent-owned contiguous child span, preserving each child boundary and refusing a broad host replacement.",
        "uk_effect_table_coordinated_first_second_columns_direct_row_insert":
            "A coordinated first/second-column source instruction emits one source-owned row insert with an independent typed anchor for each named column.",
        "uk_effect_table_distinct_first_second_columns_row_insert":
            "An instruction addressing distinct first and second columns inserts the payload only at those two source-selected anchors and leaves later columns untouched.",
        "uk_effect_table_each_column_entry_independent_anchor":
            "An each-column insertion resolves one live entry anchor per selected physical column instead of assuming that all columns share one row position.",
        "uk_effect_table_each_column_final_words_row_insert":
            "A final-words-in-each-column instruction remains a source-owned row insertion whose payload and column set are explicit, not a generic per-cell append.",
        "uk_effect_table_entry_group_source_column_witness_recovered":
            "A table-entry group carrying a source column witness preserves that named column through lowering while replay still requires one unique live anchor.",
        "uk_effect_table_entry_row_replace_direct_text_following_entries":
            "A direct-text following-entries payload replaces the one source-selected table row span and preserves non-target columns instead of treating text as a whole-table payload.",
        "uk_effect_table_entry_row_replace_source_anchor_citation_stem":
            "A row replacement may use the source-owned citation stem as its bounded anchor only when the typed table target and live preimage agree.",
        "uk_effect_table_entry_row_replace_source_parent_following_entries":
            "A source parent that names following entries supplies the row-replacement context, while the child payload remains limited to the parent-owned table row.",
        "uk_effect_table_entry_row_selector_numeric_witness_rejected":
            "A numeric-only table-row selector is rejected because a row ordinal is not an intrinsic source-owned table identity.",
        "uk_effect_table_entry_row_target_title_this_act_alias_resolved":
            "A source-owned 'this Act' table-row alias resolves only when it matches the typed affecting and affected titles and the exact live table carrier.",
        "uk_effect_table_first_second_columns_row_insert":
            "A first-and-second-columns row insertion mutates only those explicitly selected columns with separate anchors and leaves any third column unchanged.",
        "uk_effect_table_selected_columns_inline_text_payload":
            "A selected first/second-column insertion may carry one source-owned InlineAmendment text payload; the typed parent selector and unique live anchors still bound replay to those columns.",
        "uk_effect_table_reference_group_cells_text_patch":
            "A reference group naming several statutory cells patches every uniquely resolved named cell atomically and refuses partial or extra-cell matches.",
        "uk_effect_table_regulations_principal_act_target_title_alias":
            "A regulations/principal-Act table alias is accepted only when the typed affected title and source table host identify the same legal carrier.",
        "uk_effect_table_relating_anchor_exact_patch_preimage":
            "A relating-entry text patch requires the exact source-witnessed cell preimage before changing only the named cell text.",
        "uk_effect_table_source_live_column_recovery":
            "An admitted source-to-live column recovery records an exact column mapping and permits replay only for the mapped source columns with unique live anchors.",
        "uk_effect_table_source_parent_context_bounded_at_nearest_non_table_provision":
            "A carried table child inherits source table context only up to the nearest non-table provision, preventing a broad Part or Body marker from authorizing an unrelated child.",
        "uk_effect_table_source_parent_table_context_recovered":
            "A source parent table context is recovered as evidence for the child selector while the child target and table geometry remain independently typed.",
        "uk_effect_table_typed_target_entry_group_relating_row":
            "A typed table entry-group target carrying a relating row preserves the whole source row while replay resolves the named physical cell group exactly.",
        "uk_effect_table_typed_target_table_carrier":
            "A typed Table target authorizes table-descendant resolution only within that table carrier and never broadens to a neighbouring provision.",
        # -- Historical source-chain claims ------------------------------------
        "uk_historical_source_chain_commencement_tax_year_start":
            "A historical source-chain claim records the tax-year commencement date only when the source witness supplies that typed date; it does not infer a date from filing order.",
        "uk_historical_source_chain_insertion_claim_rejected_commencement":
            "A historical insertion claim is refused when its commencement witness cannot prove the claimed effective date.",
        "uk_historical_source_chain_insertion_claim_rejected_commencement_source":
            "A historical insertion claim is refused when its secondary commencement source is missing, mismatched, or not hash-bound to the claimed provision.",
        "uk_historical_source_chain_insertion_claim_rejected_schema":
            "A historical insertion claim with malformed claim, target, source, or status fields is rejected before any effect is emitted.",
        "uk_historical_source_chain_insertion_claim_rejected_source_hash":
            "A historical insertion claim is refused when the acquired source bytes do not match its pinned SHA-256 witness.",
        "uk_historical_source_chain_insertion_claim_rejected_source_missing":
            "A historical insertion claim is refused when its source artifact cannot be acquired, preserving the missing-source residual.",
        "uk_historical_source_chain_insertion_claim_rejected_source_shape":
            "A historical insertion claim is refused when the source provision does not contain the exact supported inserted-structure shape.",
        "uk_historical_source_chain_insertion_claim_rejected_statute":
            "A historical insertion claim is refused when the source and affected statute identities do not match the claimed legal relation.",
        "uk_historical_source_chain_insertion_claim_validated":
            "A historical insertion claim is validated only after its source bytes, source provision, target, action, and commencement witness all pass the typed admission checks.",
        "uk_historical_source_chain_insertion_duplicate_effect_rejected":
            "A duplicate historical insertion claim for the same source-owned effect is rejected rather than emitting a second mutation.",
        "uk_historical_source_chain_insertion_effect_emitted":
            "A validated historical insertion claim emits the ordinary typed insertion effect with its source and claim evidence attached.",
        "uk_historical_source_chain_insertion_withheld":
            "An unvalidated historical insertion claim is withheld from replay and remains visible as an owned residual.",
        "uk_historical_source_chain_substitution_claim_rejected_commencement":
            "A historical substitution claim is refused when its commencement witness cannot prove the claimed effective date.",
        "uk_historical_source_chain_substitution_claim_rejected_schema":
            "A historical substitution claim with malformed claim, target, source, or status fields is rejected before any effect is emitted.",
        "uk_historical_source_chain_substitution_claim_rejected_source_hash":
            "A historical substitution claim is refused when the acquired source bytes do not match its pinned SHA-256 witness.",
        "uk_historical_source_chain_substitution_claim_rejected_source_missing":
            "A historical substitution claim is refused when its source artifact cannot be acquired, preserving the missing-source residual.",
        "uk_historical_source_chain_substitution_claim_rejected_source_shape":
            "A historical substitution claim is refused when the source provision does not contain the exact supported substitution shape.",
        "uk_historical_source_chain_substitution_claim_rejected_statute":
            "A historical substitution claim is refused when the source and affected statute identities do not match the claimed legal relation.",
        "uk_historical_source_chain_substitution_claim_validated":
            "A historical substitution claim is validated only after its source bytes, source provision, target, action, and commencement witness all pass the typed admission checks.",
        "uk_historical_source_chain_substitution_duplicate_effect_rejected":
            "A duplicate historical substitution claim for the same source-owned effect is rejected rather than emitting a second mutation.",
        "uk_historical_source_chain_substitution_effect_emitted":
            "A validated historical substitution claim emits the ordinary typed substitution effect with its source and claim evidence attached.",
        "uk_historical_source_chain_substitution_schedule_payload_link_validated":
            "A schedule payload link is validated only when the source claim binds the schedule payload to the named affected provision and exact source witness.",
        "uk_historical_source_chain_substitution_withheld":
            "An unvalidated historical substitution claim is withheld from replay and remains visible as an owned residual.",
        # -- Historical table-chain / table-effect claims ----------------------
        "uk_historical_table_chain_substitution_claim_rejected_commencement":
            "A historical table-chain substitution is refused when its commencement witness cannot prove the claimed effective date.",
        "uk_historical_table_chain_substitution_claim_rejected_commencement_source":
            "A historical table-chain substitution is refused when its secondary commencement source is not hash-bound to the claimed date.",
        "uk_historical_table_chain_substitution_claim_rejected_schema":
            "A historical table-chain substitution with malformed claim or target schema is rejected before table payload preparation.",
        "uk_historical_table_chain_substitution_claim_rejected_statute":
            "A historical table-chain substitution is refused when its source and affected statute identities do not match the claimed legal relation.",
        "uk_historical_table_chain_substitution_claim_rejected_source_hash":
            "A historical table-chain substitution is refused when the acquired source bytes do not match its pinned hash.",
        "uk_historical_table_chain_substitution_claim_rejected_source_missing":
            "A historical table-chain substitution is refused when its source artifact is unavailable.",
        "uk_historical_table_chain_substitution_claim_rejected_source_shape":
            "A historical table-chain substitution is refused when the source payload is not one complete supported Table shape.",
        "uk_historical_table_chain_substitution_claim_validated":
            "A historical table-chain substitution is validated only after the source table, target provision, hash, and commencement witnesses agree.",
        "uk_historical_table_chain_substitution_duplicate_effect_rejected":
            "A duplicate historical table-chain substitution is rejected rather than applying the same table mutation twice.",
        "uk_historical_table_chain_substitution_effect_emitted":
            "A validated historical table-chain substitution emits the ordinary typed table effect with its source claim evidence.",
        "uk_historical_table_chain_substitution_payload_preparation_rejected":
            "A historical table-chain payload that cannot be prepared into the supported typed table carrier is rejected and retained as a residual.",
        "uk_historical_table_chain_substitution_unique_descendant_replay":
            "Replay applies a validated historical table-chain substitution only to the unique source-owned descendant table of the named target provision.",
        "uk_historical_table_chain_substitution_withheld":
            "An unvalidated historical table-chain substitution is withheld from replay and remains visible as an owned residual.",
        "uk_historical_table_effect_claim_rejected_commencement":
            "A historical table effect claim is refused when its commencement witness cannot prove the claimed effective date.",
        "uk_historical_table_effect_claim_rejected_schema":
            "A historical table effect claim with malformed claim or target schema is rejected before effect emission.",
        "uk_historical_table_effect_claim_rejected_statute":
            "A historical table effect claim is refused when its source and affected statute identities do not match the claimed legal relation.",
        "uk_historical_table_effect_claim_rejected_source_hash":
            "A historical table effect claim is refused when the acquired source bytes do not match its pinned hash.",
        "uk_historical_table_effect_claim_rejected_source_missing":
            "A historical table effect claim is refused when its source artifact is unavailable.",
        "uk_historical_table_effect_claim_rejected_source_shape":
            "A historical table effect claim is refused when its source provision lacks one of the exact supported table effect shapes.",
        "uk_historical_table_effect_claim_validated":
            "A historical table effect claim is validated only after its source table, target, action, hash, and commencement witnesses agree.",
        "uk_historical_table_effect_duplicate_effect_rejected":
            "A duplicate historical table effect claim is rejected rather than applying the same table mutation twice.",
        "uk_historical_table_effect_effect_emitted":
            "A validated historical table effect claim emits the ordinary typed effect with its source claim evidence.",
        "uk_historical_table_effect_source_parent_table_context":
            "A historical table effect retains the nearest source-parent table context as evidence for lowering without broadening the affected target.",
        "uk_historical_table_effect_withheld":
            "An unvalidated historical table effect claim is withheld from replay and remains visible as an owned residual.",
        # -- Historical text effects -------------------------------------------
        "uk_historical_text_effect_at_end_section_source_parse":
            "The historical text-effect parser admits an at-end-of-section source only when its section target and quoted insertion are both structurally witnessed.",
        "uk_historical_text_effect_claim_rejected_commencement":
            "A historical text effect claim is refused when its commencement witness cannot prove the claimed effective date.",
        "uk_historical_text_effect_claim_rejected_schema":
            "A historical text effect claim with malformed claim, target, or payload schema is rejected before text lowering.",
        "uk_historical_text_effect_claim_rejected_source_hash":
            "A historical text effect claim is refused when the acquired source bytes do not match its pinned hash.",
        "uk_historical_text_effect_claim_rejected_source_missing":
            "A historical text effect claim is refused when its source artifact is unavailable.",
        "uk_historical_text_effect_claim_rejected_source_provision":
            "A historical text effect claim is refused when its named source provision cannot be resolved in the source statute.",
        "uk_historical_text_effect_claim_rejected_source_shape":
            "A historical text effect claim is refused when the source lacks the exact supported at-end insertion shape.",
        "uk_historical_text_effect_claim_rejected_source_statute":
            "A historical text effect claim is refused when its source statute identity does not match the pinned source artifact.",
        "uk_historical_text_effect_claim_rejected_target":
            "A historical text effect claim is refused when its affected target is absent, ambiguous, or not the source-named section.",
        "uk_historical_text_effect_claim_validated":
            "A historical text effect claim is validated only after its source bytes, source provision, target, quoted payload, hash, and commencement witness agree.",
        "uk_historical_text_effect_duplicate_rejected":
            "A duplicate historical text effect claim is rejected rather than applying the same text insertion twice.",
        "uk_historical_text_effect_emitted":
            "A validated historical text effect claim emits the ordinary typed text effect with its source claim evidence.",
        "uk_historical_text_effect_withheld":
            "An unvalidated historical text effect claim is withheld from replay and remains visible as an owned residual.",
        # -- Store, replay, and oracle residuals -------------------------------
        "uk_manual_claim_store_residual":
            "A malformed or unknown manual-claim-store row is retained as a typed residual while valid neighbouring claims remain independently loadable.",
        "uk_oracle_all_structural_descendants_zombie_elided":
            "Oracle comparison elides only structural descendants proven to be zombie remnants of an applied source-owned repeal, never live replay state.",
        "uk_replay_historical_table_chain_substitution_applied":
            "Replay records application of a validated historical table-chain substitution to its exact table descendant.",
        "uk_replay_historical_table_chain_substitution_unresolved":
            "Replay records a typed unresolved historical table-chain substitution when its unique table descendant or preimage cannot be proved.",
        "uk_replay_malformed_fragment_substitution_provenance":
            "Replay blocks a substitution carrying malformed fragment provenance and preserves the offending witness in the receipt.",
        "uk_replay_malformed_provenance_selector":
            "Replay blocks an operation carrying a malformed provenance selector rather than selecting a target from a lossy fallback.",
        "uk_replay_malformed_rewrite_witness_provenance":
            "Replay blocks a rewrite whose witness provenance is malformed or incomplete and records the missing witness fields.",
        "uk_replay_malformed_statute_metadata":
            "Replay blocks a statute whose load-bearing metadata shape is malformed rather than deriving defaults from an absent field.",
        "uk_replay_malformed_table_geometry":
            "Replay blocks a table operation whose live row/cell geometry is malformed and preserves the concrete geometry residual.",
        "uk_replay_strict_fold_exit_dossier_gate":
            "Strict replay exits only after emitting a complete dossier for blocking residuals, so a failed fold cannot masquerade as a clean result.",
        "uk_replay_table_entry_group_source_column_resolved":
            "Replay records the exact source-column witness used to resolve a table-entry group and mutates only that selected cell group.",
        "uk_replay_table_entry_row_anchor_prefix_exact_resolved":
            "Replay resolves a row anchor from an exact source-owned citation prefix and records the live preimage before writing.",
        "uk_replay_table_entry_row_replace_preserve_non_target_columns":
            "Replay replaces only the selected table-row column content and proves that non-target columns retain their preimages.",
        "uk_replay_table_entry_row_source_alias_resolved":
            "Replay records a source-owned table-row alias resolution only when the alias and exact live row target agree.",
        "uk_replay_table_relating_anchor_exact_patch_preimage_resolved":
            "Replay applies a relating-anchor cell patch only after the exact source-witnessed cell preimage is found.",
        "uk_replay_table_source_live_column_recovery":
            "Replay records the admitted source-to-live column recovery and refuses any cell outside that exact mapping.",
        "uk.second_frontend.typed_effect_owner_audit.v1":
            "The bounded UK second-frontend qualification report remains blocked until independent finite-selection, CNF, and public-claim owners are named; an effect-feed row alone never grants those owners.",
        "uk_effect_schedule_entry_child_paragraph_omission_text_patch":
            "A schedule-entry child-paragraph omission patches only the explicitly named child paragraph and preserves neighbouring schedule descendants.",
        "uk_effect_source_parent_definition_range_to_end_text_patch":
            "A source definition child range-to-end substitution patches the named definition child from its source-owned start phrase through the child end, never widening to the parent definition without proof.",
        "uk_effect_in_definition_quoted_words_repeal_text_patch":
            "A clause that repeals quoted words inside one named definition deletes those words in that definition entry and does not repeal the entry itself.",
        "structural_substitution_fragment_parse_failed":
            "An empty fragment parse is not a whole-node replacement; when no more specific source-shape rule applies, the row is this blocking residual rather than a generic parse-failed bucket or a replace of the target with the instruction.",
        "uk_effect_schedule_list_entry_quoted_word_omission_rejected":
            "A word-omission clause whose quoted operands name words, not a schedule entry, is a blocking residual and does not repeal the schedule entry those words prefix.",
    }
)
