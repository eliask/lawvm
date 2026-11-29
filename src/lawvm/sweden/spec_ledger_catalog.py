"""Sweden (SE) believed_spec catalog — the discovered-spec hypotheses, one per rule.

A standalone, import-light sibling of ``spec_ledger.py``'s ``_FI_RULE_SPECS`` and
``spec_ledger_uk_catalog.py``'s ``_UK_RULE_SPECS``. This module holds the one-line
falsifiable hypothesis per SE ``witness_rule_id`` discovered under
``src/lawvm/sweden/``. The main ledger's SE adapter can guard-import
``_SE_RULE_SPECS`` once its dispatch is generalized; nothing here imports the
sweden frontend, so it carries no heavy deps and stays conflict-free with
parallel ``spec_ledger.py`` edits.

Voice and contract (see ``spec_ledger.py``, ``spec_ledger_uk_catalog.py``,
``spec_ledger_ee_catalog.py``, and ``notes/SWEDEN_LAWVM_STATUS.md``):
each entry is a one-line, falsifiable hypothesis about the *legal-amendment
semantics* the witness rule encodes — the believed spec the compiler is testing
against the consolidated-text oracle. SE replays as consistency verification
against the authoritative SFS consolidated text surface (latest consolidation;
single-version oracle), so these describe genuine amendment semantics and
manual-compilation frontier states, not editorial conventions. Grounded in the
rule-emitting code under ``src/lawvm/sweden/``.

Anti-drift-guarded by ``tests/test_spec_ledger_se_catalog.py``: every statically
discoverable SE rule-id literal must have a non-empty entry, and every key here
must map to a real literal in the sweden source (no dead entries).

Honest scope note — what is and is not statically enumerable.

* SE call sites pass ``rule_id="..."`` / ``reason_code="..."`` / ``kind="..."``
  where the string is a literal, so the id *is* statically enumerable and is
  catalogued here.

* Dynamic construction families (f-string ``op_id`` prefixes like
  ``se_official_renumber_{sfs_id}_{src}->{dst}``, ``se_official_repeal_{...}``,
  ``se_official_insert_heading_{...}``, ``se_official_insert_appendix_{...}``,
  ``se_official_text_replace_{...}``, ``se_reverse_insert_{...}``,
  ``se_reverse_renumber_{...}``, ``se_reverse_heading_{...}``,
  ``se_reverse_appendix_{...}``, ``se_reverse_chain::``) are NOT believed-spec
  hypotheses — they are per-op instance identifiers constructed at compile time.
  Each is documented as a dynamic exclusion in the test's ``_NON_RULE_PREFIXES``
  set rather than fabricated per-instance.

* locator strings (``se_official_ops_locator``, ``se_rk_current_url``, etc.)
  and function names (``se_section_text_map``, ``se_legal_operation_from_dict``,
  ``se_pdf_bytes_to_text``, etc.) are excluded from the rule-id denominator
  because they carry a ``.`` (filename/locator shape) or are exported as
  ``__all__`` function names.

Every other ``"se_…"`` literal maps to exactly one believed-spec hypothesis here.
"""
# bound to ``se_*`` constants (or passed inline as ``rule_id=`` / ``reason_code=`` /
# ``kind=``) across ``src/lawvm/sweden/``.  Each value is a falsifiable one-line claim
# about the law.
_SE_RULE_SPECS: dict[str, str] = {
    # --- Current-text parse surface residual families ------------------------------------
    "se_current_text_orphan_item_skipped": "A current-text item node whose parent subsection was not parsed is a typed residual, not silently dropped.",
    "se_current_text_orphan_temporal_marker_skipped": "A current-text temporal marker (U/I restriction) whose sibling section is not parsed is a typed residual, not silently dropped.",

    # --- Later-chain reverse-patch exceptions --------------------------------------------
    "se_later_chain_reverse_op_exception": "A later-chain reverse-patch op that raises during apply is a typed frontier residual, the recovery lane is bounded, the residual surfaces as evidence.",
    "se_later_chain_renumber_placeholder_removed": "A ``Har betecknats … genom lag (X)`` tombstone at the label a later act X's inverse renumber restores is removed so the moved section can return; the removal is a named lineage finding with the removed text, refused under strict.",

    # --- Official-act payload-surface coercion (rows skipped as typed residuals) ----------
    "se_official_act_payload_row_duplicate_label": "A duplicate-label provision in a cached official-act JSON that is NOT a cross-reference continuation is a typed schema-drift diagnostic, not a silent fold.",
    "se_official_act_payload_row_invalid_shape": "A non-dict provision row in the official-act payload is a typed schema-diagnostic, skipped without inventing a payload.",
    "se_official_act_payload_row_skipped": "An official-act provision row that the payload-surface builder skips for an unspecified reason is a typed residual.",
    "se_official_act_payload_row_unlabeled": "An official-act provision row with an empty/missing label is a typed diagnostic, skipped without fabricating a label.",

    # --- Amendment register (RK current JSON) shape --------------------------------------
    "se_official_amendment_register_invalid_shape": "The RK amendment-register JSON root that isn't the expected ``hits`` container is a typed diagnostic, not silently defaulted.",
    "se_official_amendment_register_row_invalid_shape": "A non-dict amendment-register entry is a typed diagnostic, skipped without inventing the field set.",

    # --- Official SFS document acquisition -----------------------------------------------
    "se_official_artifacts_unavailable": "When the official SFS doc page + PDF + structured JSON sources are unavailable for a statute, the acquisition yields a typed unavailable residual, not a silent empty bundle.",
    "se_official_artifacts_fetch_failed": "When ``fetch_missing=True`` acquisition raises (network/HTTP/parse) inside ``fetch_se_official_artifacts``, the failure surfaces as a named acquisition-residual diagnostic on ``base_seed`` (sfs_id + error type + message), not a silent swallow that lets replay proceed against an empty base.",
    "se_official_base_ir_build_failed": "A base act for which the non-amending IR seed fails to construct is a typed acquisition failure, not a silent empty body.",
    "se_official_pdf_source_lane_fallback": "When the official SFS PDF is unreachable over HTTP, the acquisition falls back to the legacy SFS PDF index with a typed source-lane note.",
    "se_official_pdf_text_extraction_failed": "When pdftotext fails to extract text from a valid SFS PDF, the row is a typed extraction-failure residual, not a silent empty buffer.",
    "se_grafter_pdf_bytes_to_text_subprocess": "An unexpected pdftotext subprocess failure while extracting SFS PDF text is emitted as a named acquisition diagnostic, not swallowed to an empty text surface.",
    "se_grafter_pdf_bytes_to_text_cleanup_unlink": "An unexpected temporary-file cleanup failure after SFS PDF text extraction is emitted as a named acquisition diagnostic, not silently swallowed.",
    "se_official_artifacts_force_reextract_overwrite": "When ``--force-reextract`` overlays prior bytes at a cached locator, the prior+new content hashes are recorded as a typed SEOverwriteEvent in the caller accumulator — never a silent in-place mutation (KNOW-01 monotonicity + §1.6 no unstated migration at the archive-write boundary).",

    # --- Clause-surface parse findings ---------------------------------------------------
    "se_official_clause_renumber_arity_mismatch": "A renumber enacting clause whose source-label list and destination-label list have different arities is a typed parse diagnostic, not a silent best-effort zip.",
    "se_official_clause_surface_skipped": "A clause-surface diagnostic skipped for an unspecified reason is a typed residual.",

    # --- Effect-plan lowering (the canonical-effects-plan → ops waist) --------------------
    "se_official_effect_lowering_skipped": "A planned-effect that the lowering pass cannot emit is a typed lowering residual, not a silent drop.",
    "se_official_clause_section_without_action": "A section an enacting clause without a ``ska ha följande lydelse`` list names under no action phrase is a typed lowering residual, not a default replacement.",
    "se_official_word_substitution_not_lowered": "An enacting clause whose word-substitution phrase lowered to no text patch (for example beside replaced sections) is a typed lowering residual, not a silently dropped part.",
    "se_official_effect_payload_not_found": "A planned effect whose source provision is not in the payload surface is a typed lowering diagnostic, not a silent default.",
    "se_official_effect_plan_missing_base_act": "An official-effects-plan that has no amended-act SFS id is a typed frontier residual; the lowering raises ``NotImplementedError`` so the outcome can carry the fact.",
    "se_official_effect_plan_missing_elaboration": "An official-effects-plan whose elaboration is None is a typed lowering diagnostic, not a silent empty op list.",
    "se_official_effect_plan_unclaimed_payload": "A payload row that the effect plan never claimed is a typed residual surface, not a silent drop.",
    "se_official_effect_plan_unsupported": "An official-effects-plan with no planned items is a typed frontier residual; the lowering raises ``NotImplementedError`` so the outcome surfaces it.",
    "se_official_effect_text_patch_incomplete": "A text-patch planned effect with a selector but no replacement is a typed lowering diagnostic, not a silent no-op.",
    "se_official_effect_text_patch_missing": "A text-patch planned effect with no structured text_patch is a typed lowering diagnostic, not a silent default.",

    # --- Effect-plan lowering capability gaps (typed non-billable frontier) ---------------
    # These are ``SeCapabilityGap`` (a ``NotImplementedError`` subclass) raises:
    # the amendment's effect shape cannot be lowered to replay ops given the
    # available data, so the gate types the row as a SOURCE/coverage frontier
    # (SeOpsStatus.UNSUPPORTED / older_base_required), never a billable replay
    # bug. Sweden's single-version anchor surface makes these edges reachable.
    "se_capability_gap__effect_plan_missing_base_act": "An amending official act whose clause surface names no base act to graft onto is an extraction/coverage frontier — a typed non-billable capability gap, not a replay bug; the outcome carries the gap rather than crashing.",
    "se_capability_gap__effect_plan_empty": "An amending official act that coerces to zero planned canonical effects (no repeal/renumber/replace/insert/text target extractable) is a typed non-billable coverage frontier, not a replay bug; the outcome carries the gap rather than crashing.",
    "se_capability_gap__unsupported_effect_plan_item_kind": "An effect-plan item kind with no lowering op-emitter (schema drift: a new builder kind added without a handler) is a typed non-billable capability gap surfaced at the exhaustive lowering fallthrough, not a silent drop or bare crash.",

    # --- Effective-date inference (manual-compilation frontier) ---------------------------
    "se_official_effective_date_inferred_from_issued_date": "An effective-date inferred from the cached ``issued_date`` (vs the legal publication + 7 days default) is a typed assumption, not silent substitution.",
    "se_official_effective_date_inferred_from_published_date": "An effective-date inferred from the cached ``published_date`` (vs the legal publication + 7 days default) is a typed assumption, not silent substitution.",

    # --- Non-amending act ---------------------------------------------------------------
    "se_official_non_amending_act_ops_skipped": "A non-amending official act has no replay ops; the lowering path emits a typed non-blocking note, not a silent empty op list.",

    # --- Older-base rebuild chain (the recovery ladder's deepest rung) --------------------
    "se_official_rebuild_chain_invalid_official_act": "A prior chain-step act that the act parser cannot coerce is a typed rebuild-chain row, the chain is partial, not silently dropped.",
    "se_official_rebuild_chain_missing_official_act": "A prior chain-step act whose official-act surface is not archived is a typed rebuild-chain row, the chain is incomplete, not silently skipped.",
    "se_official_rebuild_chain_ops_unsupported": "A prior chain-step act whose compiled ops are unsupported is a typed rebuild-chain row, the chain is partial, not silently dropped.",
    "se_official_rebuild_chain_unknown_ops_status": "A prior chain-step act whose ops-status is unknown to the rebuild chain is a typed schema-drift row, not a silent default.",
    "se_official_rebuild_chain_population_unaccounted": "A prior chain step whose lowered operations are not the whole effect-plan population is a typed rebuild-chain row, not a compiled empty or partial step.",
    "se_official_rebuild_chain_unresolved_effective_date": "A prior amendment with no effective date is a typed unresolved temporal-membership row; reconstruction does not treat it as outside scope.",
    "se_capability_gap__older_base_rebuild_prerequisites_unmet": "An older-base rebuild invoked without its prerequisites (no archived historical base IR seed, or one/more prior-amendment chain steps did not compile) is a typed non-billable coverage frontier of Sweden's single-version anchor surface, surfaced with the precise plan-carried blocker rather than a bare crash.",
    "se_capability_gap__older_base_chain_step_not_compiled": "An older-base rebuild whose folded prior-amendment chain contains a step not compiled to replayable ops (missing act / unsupported shape / unparseable) cannot reconstruct the historical base; this is a typed non-billable coverage frontier naming the offending step, not a silent partial fold.",

    # --- Unclaimed payload ---------------------------------------------------------------
    "se_official_unclaimed_payload_skipped": "A payload row that the effect-plan did not claim during lowering is a typed surface residual, not a silent drop.",

    # --- Replay outcome typed signals (§1.0 Mutation Boundary Invariant failures) ----------
    "se_replay_base_surface_contains_post_amendment_targets": "When the contaminated base current surface has post-amendment targets before the amending act's effective date and reverse-patching plateaued, the replay outcome is ``older_base_required`` (a typed frontier signal), not a silent replay.",
    "se_replay_classification_to_agreement_residual": "Each check_se_official_replay row classification is projected to a typed AgreementResidual carrying residual_id, family, status, missing_proofs — the evidence-plane dossier the CLI/aggregate dict is re-derived FROM (§2.10 projection plane). Closed-vocabulary classification→family mapping; an unknown class raises (§1.10 fail-loud), not a silent drop.",
    "se_replay_cached_effects_source_missing": "Cached effects need the archived official act to verify the source of the operations before reconstruction or reverse replay.",
    "se_replay_official_target_mismatch": "An official amending act cannot change a replay base other than the act named by its source.",
    "se_official_wrapped_replacement_source_conflict": "A wrapped replacement requires a single printed target, all of its unchaptered payload, and compatible archived identity and dates.",
    "se_replay_effect_population_unaccounted": "Blocking compilation residuals withhold replay of an amending act whose full effect population is unresolved.",
    "se_replay_destination_missing": "A RENUMBER op whose destination address is absent is a typed replay-skip adjudication, not a silent no-op.",
    "se_replay_noop": "A REPLACE (or section apply) whose payload is content-equal to the live target lands no write (I1-strong: object identity reports ``applied`` but the identity-pruned body diff is empty); it is a typed replay-skip adjudication that lands the op REJECTED, not an accepted-without-write no-op (#186).",
    "se_replay_payload_missing": "A REPLACE/INSERT op whose payload is missing or wrong-kind is a typed replay-skip adjudication, not a silent default.",
    "se_replay_recovered_base_lacks_required_targets": "When the recovered older-base rebuild still lacks a replay target the amending act needs, the replay outcome is ``precondition_issues_blocking``, not a silent mismatch.",
    "se_replay_renumber_collision": "A RENUMBER op whose destination section already exists is a typed replay-skip adjudication, not a silent overwrite.",
    "se_replay_skipped_unspecified": "A skipped op whose reason the replay accumulator did not record is typed as ``se_replay_skipped_unspecified`` (a fail-loud gap), not a silent drop.",
    "se_replay_target_ambiguous": "A section repeal, replace, renumber, or text patch whose label matches more than one section is a typed replay-skip, not an edit of the first DFS hit.",
    "se_replay_target_not_found": "An op whose target section does not exist in the base statute is a typed replay-skip adjudication, not a silent no-op.",
    "se_replay_text_replace_no_match": "A TEXT_REPLACE op whose ``selector.match_text`` is not found in the target subtree is a typed replay-skip adjudication, not a silent fallback to whole-section replacement.",
    "se_replay_text_replace_selection_mismatch": "A text patch whose live word-bounded match count is not the admitted occurrence selection rewrites nothing, including the other copies of that phrase.",
    "se_older_base_chain_op_id_missing": "An archived older-base chain op with an empty op_id is a RejectedItem before the conserved wrapper can raise, and the op is not dropped.",
    "se_older_base_chain_op_id_duplicate": "Archived older-base chain ops that share an op_id are RejectedItems before the conserved wrapper can raise, and neither copy is applied.",
    "se_older_base_chain_population_unaccounted": "An older-base chain step whose effect-plan population is missing, empty without a supported zero-effect disposition, or only partly lowered is a blocking reconstruction residual, not a complete fold.",
    "se_older_base_rebuild_not_publishable": "An older-base rebuild that rejected a chain op, or that holds an op neither accepted nor a RejectedItem, is not published as pre_statute.",
    "se_later_chain_reverse_act_missing": "A later-chain reverse source whose official act is not archived is a blocking residual on the returned account, not a silent continue.",
    "se_later_chain_reverse_ops_missing": "A later-chain reverse source whose ops payload is missing or empty is a blocking residual on the returned account, not a silent continue.",
    "se_replay_unsupported_action": "An op whose action is not in the SE replay-supported set is a typed replay-skip adjudication, not a silent pass.",
    "se_replay_unsupported_target_kind": "An op whose target leaf-kind is not in the SE replay-supported set is a typed replay-skip adjudication, not a silent pass.",

    # --- Apply receipt contract (§4 WriteReceipt divergence-naming) -----------------------
    "se_renumber_relabel": "A RENUMBER op's bound_target_path (source label) vs landed_primary_path (destination label) divergence is the typed named migration for a section relabel/renumber — receipt-audited as ``qualified`` (named-rule-explained divergence), not a ``violation`` (unexplained); the §1.6 unstated-migration invariant risks being violated if the receipt omits this rule id.",

    # --- RK current JSON acquisition (the consolidated-text-oracle source) ----------------
    "se_rk_current_fetch_failed": "A network/HTTP/RK failure when fetching the current-text oracle is a typed acquisition residual, not a silent empty buffer.",
    "se_rk_current_invalid_hit": "A malformed entry inside the RK current-text hits container is a typed acquisition residual, the row is skipped without fabrication.",
    "se_rk_current_invalid_json": "A RK current-text payload that does not decode as a JSON object is a typed acquisition residual, not a silent default.",
    "se_rk_current_invalid_root": "A RK current-text payload whose root is not the expected dict is a typed acquisition residual, not a silent fallback.",
    "se_rk_current_invalid_source": "A RK current-text payload whose ``source`` field is not the expected dict is a typed acquisition residual, not a silent default.",
    "se_rk_current_missing_hits_container": "A RK current-text payload whose ``hits`` container is absent is a typed acquisition residual, not a silent empty hits list.",
    "se_rk_current_no_hits": "A RK current-text query whose result set is empty is a typed acquisition residual, surfaced as evidence (not a silent empty oracle).",

    # --- Scraped-doc ingestion -----------------------------------------------------------
    "se_scraped_doc_entry_invalid_shape": "A scraped doc-page entry that does not decode to a dict is a typed ingestion residual, skipped without fabrication.",
    "se_scraped_doc_entry_unrecognized_url": "A scraped doc-page entry whose URL does not match the SFS doc shape is a typed ingestion residual, skipped without fabrication.",

    # --- Archive acquisition I/O boundary (named_swallow at fetch.py::_se_archive_fetch) --
    # iter2 W6 M4 (4e9aa5ab): previously ``return None`` silently swallowed
    # unexpected HTTP/network resets inside ``_se_archive_fetch::_attempt``; now
    # routes through ``named_swallow`` so a typed Finding is logged at WARNING
    # with the fetched URL + storage_class as ``clause_text`` (AGENTS.md §1.10).
    # The swallow lives on ``log_emitter`` (acquisition I/O boundary sanctioned
    # per ``core/named_swallow.py`` docstring); the evidence-ledger reach is
    # Wave-N+1 (no findings_out accumulator in scope at closure level).
    "se_archive_fetch_url_attempt": "An unexpected HTTP/network failure inside ``_se_archive_fetch::_attempt`` is a named-swallow Finding (WARNING, with fetched URL + storage_class as ``clause_text`` per §1.10), not a silent ``return None`` that lets replay proceed against an empty buffer.",

    # --- Apply-fold orchestration failure (fetch.py production caller) ------------------
    # iter3 W3 (silent-failure review HIGH #3): when ``apply_se_ops_conserved``
    # raises mid-fold, the production caller ``check_se_official_replay``
    # catches broadly (``except Exception as e:``) and appends a non-blocking
    # ``se_replay_apply_raise`` orchestration adjudication per §1.10 (embedding
    # ``exception_type`` / ``exception`` / ``clause_text`` via
    # ``diagnostic_detail``) before returning a structured
    # ``outcome='apply_raise'`` / ``reason_code='se_replay_apply_raise'`` dict
    # via ``_se_replay_unresolved_outcome`` (the blocking gate — SE convention
    # for apply-fold failure that the scan-lane typed-outcome dispatcher keys on,
    # distinct from the manual-compilation-frontier ``older_base_required`` /
    # ``precondition_issues_blocking`` outcomes). The adjudication is a
    # WITNESS, not the gate; bare-apply's partial witnesses (appended in place
    # before the raise by the conserved wrapper) persist on the returned
    # dict's ``adjudications`` key — §1.0 evidence-not-silently-destroyed
    # contract. Mirrors the NO/EE/EU precedent (silent-failure review HIGH #1-3).
    "se_replay_apply_raise": "An apply-fold exception raised mid-``apply_se_ops_conserved`` is a non-blocking typed orchestration adjudication carrying the exception type/exception/clause_text snippet per §1.10 (the blocking gate is the structured ``outcome='apply_raise'`` signal); bare-apply's partial witnesses persist on the returned dict's ``adjudications`` key — §1.0 evidence-not-silently-destroyed contract.",

    # --- EV-05 execution-authorization proof carrier (the firewall waist) ---------------
    # Mirrors NO's ``no_affecting_act_authorizes_apply`` and EU's
    # ``eu_amending_act_authorizes_apply``. The concrete ``authorization_rule_id``
    # appends the affecting act id (``se_affecting_act:<statute>``, a per-instance
    # f-string prefix excluded from the rule-id denominator in the catalog test);
    # this constant is the rule *family* the minted proof stamps into its ``detail``.
    "se_affecting_act_authorizes_apply": "A Sweden op's execution authority is its source affecting act: a typed ExecutionAuthorization proof is minted from the op's affecting-act identity (``se_affecting_act:<statute>``) so the EV-05 observe gate stays quiet on authorized ops; an op with no affecting-act identity carries UNKNOWN authority and no proof is fabricated, so the gate fires honestly on the real unauthorized residue.",
    "se_official_interstitial_range_replacement": "An explicit numeric whole-section replacement span includes a separately printed interstitial section only when its bound prior-wording note and the cited earlier publication establish the same pre-existing section of the same statute.",

    # --- Per-op mutation-boundary escape observation (§1.0 in-fold twin) -----------------
    # Mirrors EE's ``ee_replay_mutation_boundary_per_op_violation_observed`` and
    # UK's ``uk_replay_mutation_boundary_per_op_violation_observed``.
    "se_replay_mutation_boundary_per_op_violation_observed": "A per-op Sweden write whose changed paths escape the op's declared section region is recorded as a boundary-escape observation (the in-fold twin of the apply-seam boundary witness), not silently absorbed.",
    "se_same_moment_cross_act_incompatible_payload_withheld": "When same-moment cross-act payloads for one Sweden provision are incompatible, the conflicting operation is withheld with a typed conservation finding instead of being selected by iteration order.",
    # --- Source-history qualification / correction verticals ---------------------------
    "se_source_history_multi_version_unrepresented": "A Sweden source record that names multiple historical versions without a typed version register is blocked as an incomplete source-history account, never collapsed to one version.",
    "se_source_history_multi_version_register_incomplete": "A Sweden multi-version source register whose entries do not cover the declared history is retained as a blocking source-history residual, not silently treated as complete.",
    "se_source_history_corrigendum_effect_unresolved": "A Sweden corrigendum whose legal effect cannot be resolved by the source-history adapter remains a typed blocker and is not lowered into replay authority.",
    "se_source_history_revalidation_unresolved": "A Sweden source-history transition lacking a completed revalidation plan remains a typed blocker until its dependent claims are rechecked.",
    "se_source_history_blocker": "A Sweden source-history blocker is content-addressed from its typed code, subject, detail, and evidence references so unresolved history remains an auditable non-authorizing finding.",
    "se_source_correction_vertical_required_kind_missing": "A correction vertical missing one of its required transition kinds remains an explicit residual rather than being reported as a qualified vertical account.",
    "se_source_correction_vertical_unknown_kind": "An unrecognized Sweden correction transition kind is retained as a typed vertical residual and cannot silently satisfy the required correction taxonomy.",
    "se_source_correction_vertical_closure_missing": "A Sweden correction vertical without a closed delta/transition account remains unqualified and emits a typed closure residual.",
    "se_source_correction_vertical_revalidation_plan_missing": "A Sweden correction vertical row without a source-owned revalidation plan remains unqualified and cannot authorize replay.",
    "se_source_correction_vertical_residual": "A Sweden correction-vertical residual is content-addressed with its code, subject, detail, and evidence references and remains evidence-only.",
    "se_source_correction_vertical_qualification": "A Sweden correction-vertical qualification report is a typed, non-authorizing account whose qualified status requires all required kinds, rows, plans, and residual sets to close.",
    "se_official_pdf": "The Sweden source-history input records the reviewed official PDF lane as extraction evidence; the lane label does not itself authorize replay.",
    "se_source_history_metadata": "A Sweden source-history metadata root commits the source record identity and amendment-register metadata without deriving legal state from the rendered surface.",
}
