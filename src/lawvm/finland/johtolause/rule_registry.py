"""rule_registry — Canonical rule catalog for Finnish amendment clause parsing.

The Finnish instance of the core parse-rule registry
(``lawvm.core.rule_registry``): each rule has a stable ID, description, node
kind, category, shape, drafting-register tier, and example inputs with expected
outputs.

VPRI philosophy: the system explains itself from its own objects.
You can inspect a rule family without reading parser control flow.

All rule IDs use the ``fi.*`` namespace (e.g. ``fi.section_ref``).
Every ``ParseWitness.rule_id`` and ``SurfaceWitness.rule_id`` must resolve
to an entry in this catalog (or be an allowed catch-all ID).

Rule categories:
    structural   — section/chapter/part/appendix/nimike references
    insertion    — insertion patterns (uusi §, momentti, etc.)
    sub_target   — sub-target within insertion context
    sub_ref      — sub-reference qualifiers (momentti, kohta, otsikko, johd)
    resolution   — context-dependent resolution (backrefs, anaphoric)
    renumber     — renumbering patterns (§:n numero N:ksi, jolloin)
    meta         — non-structural (commencement, expiry, transition, delegation)
    text_amend   — textual amendment patterns (sanan X tilalle Y)
"""

from lawvm.core.rule_registry import ParseRule, Register, RuleExample, RuleRegistry


# ---------------------------------------------------------------------------
# Register tier assignment (DATA — one tier per registered rule_id)
# ---------------------------------------------------------------------------

# rule_id -> Register tier.  Every rule registered in ``_build_registry`` MUST
# appear here exactly once; the build raises otherwise (no silent default).
# Rationale for the below-canonical entries is in the trailing comments and in
# `notes/FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md` + memory
# project_fi_best_practice_grammar_sidegoal / project_fi_parser_swap_adjudication.
_REGISTER_TIERS: dict[str, Register] = {
    # --- CANONICAL: dominant clean modern forms; recommend for new drafting ---
    "fi.section_ref": "canonical",  # the 130k-op workhorse "N §"
    "fi.chapter_ref": "canonical",
    "fi.part_ref": "canonical",
    "fi.nimike_ref": "canonical",
    "fi.appendix_ref": "canonical",
    "fi.lettered_appendix_item_ref": "canonical",
    "fi.insertion_lettered_appendix": "canonical",
    "fi.insertion_section_ill": "canonical",  # "N §:ään uusi M momentti"
    "fi.insertion_momentti_ill": "canonical",
    "fi.insertion_law_level": "canonical",  # "lakiin uusi N §"
    "fi.insertion_chapter_ill": "canonical",
    "fi.insertion_chapter_scoped": "canonical",
    "fi.heading_placement": "canonical",  # "N §:n edelle uusi väliotsikko"
    "fi.sub_ref_momentti": "canonical",
    "fi.sub_ref_kohta": "canonical",
    "fi.sub_ref_otsikko": "canonical",
    "fi.sub_ref_johdantokappale": "canonical",
    "fi.sub_target_momentti": "canonical",
    "fi.sub_target_kohta": "canonical",
    "fi.sub_target_pykala": "canonical",
    "fi.sub_target_luku": "canonical",
    "fi.section_renumber": "canonical",  # "N §:n numero M:ksi"
    "fi.chapter_renumber": "canonical",
    "fi.part_renumber": "canonical",
    "fi.jolloin_section_renumber": "canonical",  # "jolloin nykyinen N § siirtyy"
    "fi.jolloin_chapter_renumber": "canonical",
    "fi.jolloin_renumber": "canonical",  # canonical consequence-clause emitter
    "fi.current_section_renumber_tail": "canonical",  # "nykyinen N § uudeksi M §:ksi"
    "fi.meta_commencement": "canonical",
    "fi.meta_expiry": "canonical",
    "fi.meta_transition": "canonical",
    "fi.meta_delegation": "canonical",
    "fi.text_amend_sana": "canonical",
    "fi.text_amend_sanat": "canonical",
    "fi.target_version_binding": "canonical",  # "sellaisena kuin se on laissa X"
    # --- ACCEPTED: rare-but-modern-clear; legitimate compositions ---
    "fi.scope_block_chapter": "accepted",
    "fi.scope_block_part": "accepted",
    "fi.valiotsikko_heading_ref": "accepted",  # "sen edellä oleva väliotsikko"
    "fi.lukuun_ottamatta_exception": "accepted",  # clear carve-out, rare
    "fi.coordinated_part_chapter_heading_ref": "accepted",
    "fi.heading_edelle_luvun_otsikko": "accepted",
    "fi.text_amend_target": "accepted",  # target ref inside a text-amend clause
    "fi.insertion_alakohta_into_item": "accepted",  # explicit item subparagraph insert
    "fi.coordinated_same_label_section_move": "accepted",
    # Explicit provision-scoped commencement is a clear, valid construction;
    # unlike the sentence-level meta catch-all, it preserves the target scope.
    "meta_parse:commencement_target_provision": "accepted",
    "meta_parse:commencement_target_instrument": "accepted",
    # --- DISCOURAGED: needlessly-variant / ambiguous / hack / catch-all ---
    # Catch-all buckets: a witness signalling a shape that matched no precise
    # rule — by definition off the recommended subset.
    "fi.insertion_section": "discouraged",
    "fi.insertion_law_level_bare_section": "discouraged",
    "fi.insertion_chapter": "discouraged",
    # Source-pathology serialization: a section noun followed by luku is
    # retained for old-corpus fidelity, but new drafting should use a direct
    # chapter noun.
    "fi.insertion_malformed_section_luku_chapter": "archaic",
    "fi.insertion_heading": "discouraged",
    "fi.insertion_sub_target": "discouraged",
    "fi.insertion_other": "discouraged",
    # Anaphora-dependent inserts: rely on discourse resolution of the antecedent
    # section/momentti rather than restating it; ambiguous for a fresh reader and
    # the source of cosmetic witness deltas (anaphoric_bare_uusi vs sub_target).
    "fi.insertion_chapter_anaphoric": "discouraged",
    "fi.anaphoric_pykala_ill": "discouraged",
    "fi.anaphoric_momentti_ill": "discouraged",
    "fi.anaphoric_bare_uusi": "discouraged",
    "fi.anaphoric_determiner_insert": "discouraged",  # "sanottuun/samaan pykälään"
    # Cross-verb-group context inheritance: fragile, leans on VerbGroupContext;
    # restate the target instead.
    "fi.cross_verb_momentti": "discouraged",
    "fi.cross_verb_bare_uusi": "discouraged",
    "fi.cross_verb_move_retarget": "discouraged",
    "fi.direct_section_relabel": "discouraged",  # context-dependent relabel
    # Renumber backref continuation — same anaphora objection as the backrefs.
    "fi.renumber_backref": "discouraged",
    # Heading-arm continuations that caused truncation deltas (2003/1067,
    # 2007/461) — parser-hack-requiring, needs a precedence rule.
    "fi.heading_edelle_otsikko_after_uusi": "discouraged",
    "fi.heading_edelle_otsikko_target_list": "discouraged",
    # Glued "N § otsikko" target including its preceding heading — ambiguous
    # boundary between the section ref and the heading qualifier.
    "fi.including_preceding_heading_target": "discouraged",
    # Sentence-level heuristic meta duplicates of the fi.meta_* rules — a
    # needless second path to the same clause; the structured fi.meta_* is canon.
    "meta_parse:commencement": "discouraged",
    "meta_parse:expiry": "discouraged",
    "meta_parse:transition": "discouraged",
    "meta_parse:delegation": "discouraged",
    # --- ARCHAIC: archaic register; parse forever, never recommend ---
    # Genitive-plural prefix "pykälien N, M" instead of "N, M §" — archaic
    # ministerial register, a needless variant of the canonical postfix form.
    "fi.section_ref_pykala_prefix": "archaic",
    # Old-style anaphora "mainitun/mainittujen pykälän" / "mainittu pykälä":
    # restate the section number for a modern, self-contained clause.
    "fi.backref_singular": "archaic",
    "fi.backref_plural": "archaic",
    # Chapter list written in reversed numeric order (e.g. "5-2 luku") — a
    # malformed/buggy shape preserved only to parse legacy text.
    "fi.chapter_ref_reversed": "archaic",
    # Section-postfix-chapter insertion "uusi 35 a § lukuun 5" — single-owner
    # weirdness-ledger fossil; the canonical form puts the chapter scope first.
    "fi.insertion_section_postfix_chapter": "archaic",
}


# ---------------------------------------------------------------------------
# Registry population
# ---------------------------------------------------------------------------


def _build_registry() -> RuleRegistry:
    reg = RuleRegistry()

    # -----------------------------------------------------------------------
    # STRUCTURAL — section/chapter/part/appendix/nimike target references
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.section_ref",
            description="Section reference: number_list § with optional sub-refs",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NUM+ PYKALA [SUB_REF]",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 12 §",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "SECTION", "label": "12"},
                    description="basic single section ref",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 3, 5 ja 7 §",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "SECTION"},
                    description="comma+ja section list",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 21–23 §",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "SECTION"},
                    description="section range expansion",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 5 a §",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "SECTION", "label": "5a"},
                    description="letter-suffix section",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.section_ref_pykala_prefix",
            description="Section reference in genitive-plural prefix form (pykälien N, M ...)",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="PYKALIEN NUM+",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_section_postfix_chapter",
            description="Section insertion whose chapter scope trails the section (lisätään uusi N § ... lukuun)",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="INSERT SECTION ... LUKU",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.coordinated_part_chapter_heading_ref",
            description="Coordinated part+chapter heading reference (osan/luvun otsikko)",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="OSA LUKU OTSIKKO",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.chapter_ref",
            description="Chapter reference: number_list LUKU with optional sub-refs",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NUM+ LUKU [SUB_REF]",
            examples=(
                RuleExample.from_fields(
                    input_text="kumotaan 3 luku",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "CHAPTER", "label": "3"},
                    description="basic chapter repeal",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 5 luvun otsikko",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "CHAPTER", "label": "5"},
                    description="chapter heading",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 3 luvun 12 §:n 2 momentti",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "SECTION", "label": "12", "chapter": "3"},
                    description="chapter context propagation to section",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.part_ref",
            description="Part reference: number_list OSA (often Roman numerals)",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NUM+ OSA",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 1 osa",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "PART", "label": "1"},
                    description="Arabic numeral part",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan III ja V osa",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "PART"},
                    description="Roman numeral part list",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.nimike_ref",
            description="Title (nimike) reference — the statute's own title",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NIMIKE",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan nimike ja 1 §",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "NIMIKE"},
                    description="nimike before section list",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.appendix_ref",
            description="Appendix reference: LIITE with optional number",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="LIITE [NUM]",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 1 § ja liite",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "APPENDIX"},
                    description="appendix after section list",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.lettered_appendix_item_ref",
            description="Item in a lettered appendix",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="LIITE:GEN LETTER NUM KOHTA:NOM",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan liitteen E 2 kohta",
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={"kind": "APPENDIX", "label": "E"},
                ),
            ),
        )
    )
    reg.register(
        ParseRule(
            rule_id="fi.insertion_lettered_appendix",
            description="Insertion of a lettered appendix at the end of a clause",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="DOC:ILL UUSI LIITE:NOM LETTER END",
            examples=(
                RuleExample(
                    input_text="lisätään lakiin uusi liite F",
                    expected_node_kind="SurfaceInsertion",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.lukuun_ottamatta_exception",
            description="Exception qualifier: lukuun ottamatta number_list § (exception from scope)",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="LUKU:ILL OTTAMATTA NUM+ PYKALA",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.scope_block_chapter",
            description="Scope block: chapter-scoped group of section targets",
            node_kind="SurfaceScopeBlock",
            category="structural",
            shape="NUM LUKU:GEN targets",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.scope_block_part",
            description="Scope block: part-scoped group of section/chapter targets",
            node_kind="SurfaceScopeBlock",
            category="structural",
            shape="NUM OSA:GEN targets",
            examples=(),
        )
    )

    # -----------------------------------------------------------------------
    # INSERTION patterns
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.insertion_section_ill",
            description="Insert into section (illative): number §:ILL uusi sub_target",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="NUM+ PYKALA:ILL [REINST] UUSI SUB_TARGET",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään 8 §:ään uusi 3 momentti",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "8"},
                    description="insert momentti into section",
                ),
                RuleExample(
                    input_text="lisätään 8 §:ään uusi 3 ja 4 momentti",
                    expected_node_kind="SurfaceInsertion",
                    description="insert multiple momenti",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_momentti_ill",
            description="Insert into momentti (illative): §:GEN number MOMENTTI:ILL uusi sub_target",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="NUM PYKALA:GEN NUM MOMENTTI:ILL [REINST] UUSI SUB_TARGET",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään 3 §:n 1 momenttiin uusi 5 kohta",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "3"},
                    description="insert kohta into momentti",
                ),
                RuleExample(
                    input_text="lisätään 3 §:n 1 momenttiin uusi 10 ja 11 kohta",
                    expected_node_kind="SurfaceInsertion",
                    description="insert multiple kohdats",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_alakohta_into_item",
            description="Insert subparagraph into an existing item: §:GEN momentti item:ILL uusi letter alakohta",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="NUM PYKALA:GEN NUM MOMENTTI:GEN NUM KOHTA:ILL UUSI LETTER ALAKOHTA",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään 1 §:n 1 momentin 1 kohtaan uusi c alakohta",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "1"},
                    description="encode alakohta insertion as compound item label for replay",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_law_level",
            description="Law-level insert: DOC:ILL uusi number_list §/LUKU",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="DOC:ILL UUSI NUM+ PYKALA|LUKU",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään lakiin uusi 5 a §",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "5a"},
                    description="law-level section insert with letter suffix",
                ),
                RuleExample.from_fields(
                    input_text="lisätään lakiin uusi 3 luku",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "CHAPTER", "label": "3"},
                    description="law-level chapter insert",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_law_level_bare_section",
            description="Historical law-level section insert with omitted § after uusi number",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="DOC:ILL [target citation residue] UUSI NUM [LETTER] END",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään asetukseen (1546 /2011) uusi 1 a seuraavasti:",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "1a"},
                    description="bare section insert with spaced parent citation residue",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_malformed_section_luku_chapter",
            description="Source-pathology chapter insert serialized as DOC:ILL UUSI NUM+ PYKALA:NOM LUKU:NOM",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="DOC:ILL UUSI NUM+ PYKALA:NOM LUKU:NOM",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään lakiin uusi 7 a § luku",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "CHAPTER", "label": "7a"},
                    description="retain the incumbent chapter repair for malformed source",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_chapter_ill",
            description="Insert into chapter (illative): number LUKU:ILL uusi sub_target",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="NUM LUKU:ILL [REINST] UUSI NUM+ PYKALA|LUKU",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään 10 lukuun siitä lailla 361/1999 kumotun 14 §:n tilalle uusi 14 §",
                    expected_node_kind="SurfaceInsertion",
                    expected_fields={"kind": "SECTION", "label": "14", "chapter": "10"},
                    description="chapter-illative reinstatement insert",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_chapter_anaphoric",
            description="Anaphoric chapter insert: LUKU:ILL uusi number_list §/LUKU",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="LUKU:ILL [REINST] UUSI NUM+ PYKALA|LUKU",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_chapter_scoped",
            description="Chapter-scoped section insert: number LUKU:GEN number §:ILL uusi sub_target",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="NUM LUKU:GEN NUM PYKALA:ILL UUSI SUB_TARGET",
            examples=(),
        )
    )

    # -----------------------------------------------------------------------
    # HEADING PLACEMENT
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.heading_placement",
            description="Heading insertion before a section: N §:n edelle uusi väliotsikko / luvun otsikko",
            node_kind="SurfaceHeadingPlacement",
            category="structural",
            shape="NUM PYKALA EDELLE UUSI VALIOTSIKKO|LUVUN_OTSIKKO",
            examples=(
                RuleExample.from_fields(
                    input_text="lisätään lakiin uusi 53 a § ja 53 §:n edelle uusi luvun otsikko",
                    expected_node_kind="SurfaceHeadingPlacement",
                    expected_fields={"target_section": "53"},
                    description="heading placement before section 53",
                ),
                RuleExample.from_fields(
                    input_text="sekä lisätään lakiin uusi 25 a ja 25 b §, 38 §:n edelle uusi väliotsikko",
                    expected_node_kind="SurfaceHeadingPlacement",
                    expected_fields={"target_section": "38"},
                    description="heading placement (väliotsikko) before section 38",
                ),
            ),
        )
    )

    # -----------------------------------------------------------------------
    # SUB-REFERENCE qualifiers
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.sub_ref_momentti",
            description="Subsection qualifier: number_list MOMENTTI[:GEN]",
            node_kind="SurfaceSubRef",
            category="sub_ref",
            shape="NUM+ MOMENTTI[:GEN]",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 5 §:n 2 momentti",
                    expected_node_kind="SurfaceSubRef",
                    expected_fields={"momentti": "2"},
                    description="section sub-ref: momentti",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 70 §:n 2 momentin 1 ja 3 kohta",
                    expected_node_kind="SurfaceSubRef",
                    expected_fields={"momentti": "2"},
                    description="momentti with multiple kohta",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_ref_kohta",
            description="Item qualifier: number_list KOHTA",
            node_kind="SurfaceSubRef",
            category="sub_ref",
            shape="NUM+ KOHTA",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 5 §:n 1 momentin 3 kohta",
                    expected_node_kind="SurfaceSubRef",
                    expected_fields={"item": "3"},
                    description="basic kohta sub-ref",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_ref_otsikko",
            description="Heading qualifier: OTSIKKO (section or chapter heading)",
            node_kind="SurfaceSubRef",
            category="sub_ref",
            shape="OTSIKKO",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 6 §:n otsikko",
                    expected_node_kind="SurfaceSubRef",
                    expected_fields={"special": "otsikko"},
                    description="section otsikko sub-ref",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_ref_johdantokappale",
            description="Introductory paragraph qualifier: JOHDANTOKAPPALE",
            node_kind="SurfaceSubRef",
            category="sub_ref",
            shape="JOHD",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 15 §:n johdantokappale",
                    expected_node_kind="SurfaceSubRef",
                    expected_fields={"special": "johd"},
                    description="section johd sub-ref",
                ),
            ),
        )
    )

    # -----------------------------------------------------------------------
    # RESOLUTION — backrefs, anaphoric, valiotsikko heading
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.backref_singular",
            description="Singular back-reference: mainitun pykälän [sub_ref]",
            node_kind="SurfaceBackRef",
            category="resolution",
            shape="BACKREF:SG PYKALA [SUB_REF]",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 2 §:n numero 4:ksi ja mainitun pykälän 1 momentti",
                    expected_node_kind="SurfaceBackRef",
                    expected_fields={"referent_type": "singular"},
                    description="mainitun pykälän genitive backref",
                ),
                RuleExample.from_fields(
                    input_text="muutetaan 11 §:n numero 13:ksi ja mainittu pykälä",
                    expected_node_kind="SurfaceBackRef",
                    expected_fields={"referent_type": "singular"},
                    description="mainittu pykälä nominative backref",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.backref_plural",
            description="Plural back-reference: mainittujen pykälien [sub_ref]",
            node_kind="SurfaceBackRef",
            category="resolution",
            shape="BACKREF:PL PYKALA [SUB_REF]",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 5 ja 6 §:n numero 7 ja 8:ksi ja mainittujen pykälien 1 momentti",
                    expected_node_kind="SurfaceBackRef",
                    expected_fields={"referent_type": "plural"},
                    description="mainittujen pykälien plural backref",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.valiotsikko_heading_ref",
            description="Valiotsikko heading back-reference: sen edellä oleva väliotsikko",
            node_kind="SurfaceValiotsikkoRef",
            category="resolution",
            shape="VALIOTSIKKO → otsikko ops for preceding section(s)",
            examples=(
                RuleExample(
                    input_text="muutetaan 5 § ja sen edellä oleva väliotsikko",
                    expected_node_kind="SurfaceValiotsikkoRef",
                    description="section ja sen edellä oleva väliotsikko",
                ),
                RuleExample(
                    input_text="muutetaan 10 §:n 2 momentti sekä pykälän edellä olevan väliotsikon sanamuoto",
                    expected_node_kind="SurfaceValiotsikkoRef",
                    description="pykälän valiotsikko sanamuoto",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.anaphoric_pykala_ill",
            description="Anaphoric §:ILL insertion: pykälään uusi N momentti/kohta",
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="PYKALA:ILL [REINST] UUSI SUB_TARGET",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.anaphoric_momentti_ill",
            description="Anaphoric MOMENTTI:ILL insertion: N momenttiin [prov] uusi sub_target (inherits section)",
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="NUM MOMENTTI:ILL [PROV] UUSI SUB_TARGET",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.anaphoric_bare_uusi",
            description="Bare anaphoric insertion: uusi N momentti/kohta (inherits section)",
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="UUSI NUM+ MOMENTTI|KOHTA",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.anaphoric_determiner_insert",
            description=(
                "Anaphoric determiner insertion: sanottuun/mainittuun/samaan "
                "pykälään|momenttiin|lakiin uusi ... (inherits the last mentioned "
                "section/momentti so the continuation loop does not abort)"
            ),
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="DET (PYKALA|MOMENTTI|DOC):ILL [PROV] UUSI ...",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.cross_verb_momentti",
            description="Cross-verb-group: MOMENTTI:ILL uusi sub_target (inherits section from VerbGroupContext)",
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="MOMENTTI:ILL [REINST] UUSI SUB_TARGET",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.cross_verb_bare_uusi",
            description="Cross-verb-group: uusi sub_target (inherits section from VerbGroupContext)",
            node_kind="SurfaceInsertion",
            category="resolution",
            shape="UUSI SUB_TARGET",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.direct_section_relabel",
            description="Direct section relabel from context: §:n numero M:ksi resolved to renumber",
            node_kind="SurfaceTargetRef",
            category="resolution",
            shape="NUM+ PYKALA NUMERO NUM+",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.cross_verb_move_retarget",
            description="Cross-verb-group move retarget: section moved to a different chapter",
            node_kind="SurfaceCrossVerbMoveTail",
            category="resolution",
            shape="NUM PYKALA NUM LUKU:ILL",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.coordinated_same_label_section_move",
            description=(
                "Embedded joista consequence: exact members of a preceding "
                "section batch move, at the same labels, to a named chapter"
            ),
            node_kind="SurfaceTargetRef",
            category="resolution",
            shape="WORD:joista NUM+ PYKALA [WORD:samalla] VERB:SIIRTAA NUM LUKU:ILL",
            examples=(
                RuleExample.from_fields(
                    input_text=(
                        "muutetaan 31–34 §, joista 33 ja 34 § samalla "
                        "siirretään 5 lukuun"
                    ),
                    expected_node_kind="SurfaceTargetRef",
                    expected_fields={
                        "move_clause_target_unit_kind": "chapter",
                        "renumber_dest_chapter": "5",
                    },
                    description="same-label section move to another chapter",
                ),
            ),
        )
    )

    # -----------------------------------------------------------------------
    # RENUMBER — §:n numero N:ksi, jolloin renumber clauses
    # -----------------------------------------------------------------------

    # -----------------------------------------------------------------------
    # SUB-TARGET — sub-target within insertion context
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.sub_target_momentti",
            description="Insert subsection: number_list MOMENTTI",
            node_kind="SurfaceSubRef",
            category="sub_target",
            shape="NUM+ MOMENTTI",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_target_kohta",
            description="Insert item: number_list KOHTA",
            node_kind="SurfaceSubRef",
            category="sub_target",
            shape="NUM+ KOHTA",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_target_pykala",
            description="Insert section (within insertion): number_list PYKALA",
            node_kind="SurfaceSubRef",
            category="sub_target",
            shape="NUM+ PYKALA",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.sub_target_luku",
            description="Insert chapter (within insertion): number_list LUKU",
            node_kind="SurfaceSubRef",
            category="sub_target",
            shape="NUM+ LUKU",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.section_renumber",
            description="Section renumber: number_list §:n numero N:ksi",
            node_kind="SurfaceTargetRef",
            category="renumber",
            shape="NUM+ PYKALA NUMERO NUM+",
            examples=(
                RuleExample.from_fields(
                    input_text="muutetaan 1 §:n numero 3:ksi",
                    expected_node_kind="SurfaceRenumberTail",
                    expected_fields={"new_label": "3"},
                    description="basic section renumber",
                ),
                RuleExample(
                    input_text="muutetaan 5 ja 6 §:n numero 7 ja 8:ksi ja mainittujen pykälien otsikot",
                    expected_node_kind="SurfaceRenumberTail",
                    description="plural section renumber with backref",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.chapter_renumber",
            description="Chapter renumber: number_list luvun numero N:ksi",
            node_kind="SurfaceTargetRef",
            category="renumber",
            shape="NUM+ LUKU NUMERO NUM+",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.part_renumber",
            description="Part renumber: number_list osan numero N:ksi",
            node_kind="SurfaceTargetRef",
            category="renumber",
            shape="NUM+ OSA NUMERO NUM+",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.jolloin_chapter_renumber",
            description="Jolloin chapter renumber: jolloin nykyinen N luku siirtyy M luvuksi",
            node_kind="SurfaceMoveTail",
            category="renumber",
            shape="JOLLOIN NUM+ LUKU VERB:siirtyy NUM+ LUKU",
            examples=(
                RuleExample(
                    input_text="lisätään 7 §:ään uusi 4 ja 5 momentti, jolloin nykyinen 4-8 momentti siirtyvät 6-10 momentiksi",
                    expected_node_kind="SurfaceMoveTail",
                    description="jolloin momentti renumber (move tail)",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.jolloin_section_renumber",
            description="Jolloin section renumber: jolloin nykyinen N § siirtyy M §:ksi",
            node_kind="SurfaceMoveTail",
            category="renumber",
            shape="JOLLOIN NUM+ PYKALA VERB:siirtyy NUM+ [LETTER] PYKALA",
            examples=(
                RuleExample(
                    input_text="lisätään uusi 10 §, jolloin nykyinen 10 § siirtyy 10 a §:ksi",
                    expected_node_kind="SurfaceMoveTail",
                    description="jolloin section renumber with letter suffix",
                ),
                RuleExample(
                    input_text="lisätään lakiin uusi 5 §, jolloin nykyinen 5 § siirtyy 6 §:ksi",
                    expected_node_kind="SurfaceMoveTail",
                    description="jolloin section renumber numeric dest",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.renumber_backref",
            description="Renumber backref continuation: mainitun/mainittujen pykälän sub_ref",
            node_kind="SurfaceBackRef",
            category="renumber",
            shape="BACKREF PYKALA SUB_REF",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.jolloin_renumber",
            description="Jolloin-enriched renumber tail from annotation pass (api.py Phase 1b)",
            node_kind="SurfaceRenumberTail",
            category="renumber",
            shape="JOLLOIN RENUMBER_PAIR",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.current_section_renumber_tail",
            description="Explicit SIIRTAA tail renumbering current sections to new section labels",
            node_kind="SurfaceRenumberTail",
            category="renumber",
            shape="nykyinen NUM+ PYKALA uudeksi NUM+ PYKALA:TRANS",
            examples=(
                RuleExample(
                    input_text=(
                        "siirretään 8 luvun otsikko uuden 67 §:n edelle sekä "
                        "nykyinen 63 § uudeksi 69 §:ksi"
                    ),
                    expected_node_kind="SurfaceRenumberTail",
                    description="current section renumber tail in SIIRTAA target list",
                ),
            ),
        )
    )

    # -----------------------------------------------------------------------
    # CATCH-ALL insertion rules (used by surface_parse for generic insertions)
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.insertion_section",
            description="Catch-all: generic section insertion",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_chapter",
            description="Catch-all: generic chapter insertion",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_heading",
            description="Catch-all: generic heading insertion",
            node_kind="SurfaceHeadingPlacement",
            category="insertion",
            shape="",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_sub_target",
            description="Catch-all: generic sub-target insertion",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.insertion_other",
            description="Catch-all: unclassified insertion pattern",
            node_kind="SurfaceInsertion",
            category="insertion",
            shape="",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.heading_edelle_luvun_otsikko",
            description="Heading placement: edelle luvun otsikko pattern",
            node_kind="SurfaceHeadingPlacement",
            category="structural",
            shape="NUM PYKALA EDELLE LUVUN OTSIKKO",
            examples=(),
        )
    )

    # -----------------------------------------------------------------------
    # META clauses (commencement, expiry, transition, delegation)
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.meta_commencement",
            description="Commencement clause: Tämä laki tulee voimaan [date]",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="tulee|tuli voimaan",
            examples=(
                RuleExample.from_fields(
                    input_text="Tämä laki tulee voimaan 1 päivänä tammikuuta 2020.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "commencement"},
                    description="standard commencement clause",
                ),
                RuleExample.from_fields(
                    input_text="Tämä asetus tulee voimaan 15 päivänä maaliskuuta 2023.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "commencement"},
                    description="asetus commencement clause",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.meta_expiry",
            description="Expiry clause: Tämä laki on voimassa [until date]",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="on voimassa | voimassaoloaika",
            examples=(
                RuleExample.from_fields(
                    input_text="Tämä laki on voimassa 31 päivään joulukuuta 2025.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "expiry"},
                    description="standard expiry clause",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.meta_transition",
            description="Transition/applicability clause: siirtymäsäännös, tätä lakia sovelletaan",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="siirtymäsäännös | tätä lakia sovelletaan | ennen voimaantuloa",
            examples=(
                RuleExample.from_fields(
                    input_text="Tätä lakia sovelletaan lain voimaantulon jälkeen vireille tuleviin asioihin.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "transition"},
                    description="applicability transition sentence",
                ),
                RuleExample.from_fields(
                    input_text="Ennen tämän lain voimaantuloa vireille tulleisiin asioihin sovelletaan aiempaa lakia.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "transition"},
                    description="pre-commencement transition provision",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.meta_delegation",
            description="Delegation clause: antaa tarkempia säännöksiä/määräyksiä",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="antaa [tarkempia] säännöksiä|määräyksiä",
            examples=(
                RuleExample.from_fields(
                    input_text="Valtioneuvoston asetuksella voidaan antaa tarkempia säännöksiä lain täytäntöönpanosta.",
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "delegation"},
                    description="ministerial delegation provision",
                ),
            ),
        )
    )

    # -----------------------------------------------------------------------
    # TEXT AMEND — word/phrase substitution patterns
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="fi.text_amend_sana",
            description='Text amendment: sana "X" korvataan sanalla "Y" (single word replacement)',
            node_kind="SurfaceTextAmend",
            category="text_amend",
            shape='[N §:n [M momentissa]] sana "X" korvataan sanalla "Y"',
            examples=(
                RuleExample.from_fields(
                    input_text='5 §:n 2 momentissa sana "lääninhallitus" korvataan sanalla "aluehallintovirasto"',
                    expected_node_kind="SurfaceTextAmend",
                    expected_fields={"old_text": "lääninhallitus", "new_text": "aluehallintovirasto"},
                    description="section+momentti scoped single word replacement",
                ),
                RuleExample.from_fields(
                    input_text='3 §:ssä sana "terveyskeskus" korvataan sanalla "hyvinvointialue"',
                    expected_node_kind="SurfaceTextAmend",
                    expected_fields={"old_text": "terveyskeskus", "new_text": "hyvinvointialue"},
                    description="section-inessive scoped single word replacement",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.text_amend_sanat",
            description='Text amendment: sanat "X" korvataan sanoilla "Y" (multi-word replacement)',
            node_kind="SurfaceTextAmend",
            category="text_amend",
            shape='[N §:n [M momentissa]] sanat "X" korvataan sanoilla "Y"',
            examples=(
                RuleExample.from_fields(
                    input_text='sanat "kauppa- ja teollisuusministeriö" korvataan sanoilla "työ- ja elinkeinoministeriö"',
                    expected_node_kind="SurfaceTextAmend",
                    expected_fields={
                        "old_text": "kauppa- ja teollisuusministeriö",
                        "new_text": "työ- ja elinkeinoministeriö",
                    },
                    description="unscoped multi-word replacement (agency rename)",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.text_amend_target",
            description="Text amendment target: section ref within text amend context (api.py regex)",
            node_kind="SurfaceTargetRef",
            category="text_amend",
            shape="NUM PYKALA [MOMENTTI]",
            examples=(),
        )
    )

    # -----------------------------------------------------------------------
    # META PARSE — dynamic meta_parse:<kind> IDs from meta_parse.py
    # -----------------------------------------------------------------------

    reg.register(
        ParseRule(
            rule_id="meta_parse:commencement",
            description="Meta-parse commencement: tulee/tuli voimaan (sentence-level heuristic)",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="tulee|tuli voimaan",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="meta_parse:commencement_target_provision",
            description=(
                "Meta-parse provision-scoped commencement with an explicit target"
            ),
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="TARGET tulee voimaan DATE",
            examples=(
                RuleExample.from_fields(
                    input_text=(
                        "muutetaan lain voimaantulosäännös näin kuuluvaksi: "
                        "Tämä laki tulee voimaan 1 päivänä marraskuuta 1984."
                    ),
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "commencement"},
                    description="explicit amended commencement provision",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="meta_parse:commencement_target_instrument",
            description=(
                "Meta-parse commencement of an explicitly named or cited target "
                "instrument"
            ),
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="INSTRUMENT [(NUMBER/YEAR)] tulee|tuli voimaan DATE",
            examples=(
                RuleExample.from_fields(
                    input_text=(
                        "Isyyslaki (700/75) tulee voimaan "
                        "1 päivänä lokakuuta 1976."
                    ),
                    expected_node_kind="SurfaceMetaClause",
                    expected_fields={"kind": "commencement"},
                    description="explicitly cited target instrument",
                ),
            ),
        )
    )

    reg.register(
        ParseRule(
            rule_id="meta_parse:expiry",
            description="Meta-parse expiry: on voimassa (sentence-level heuristic)",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="on voimassa",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="meta_parse:transition",
            description="Meta-parse transition: siirtymäsäännös / tätä lakia sovelletaan (sentence-level heuristic)",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="siirtymäsäännös | sovelletaan",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="meta_parse:delegation",
            description="Meta-parse delegation: antaa säännöksiä/määräyksiä (sentence-level heuristic)",
            node_kind="SurfaceMetaClause",
            category="meta",
            shape="antaa säännöksiä|määräyksiä",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.chapter_ref_reversed",
            description="Chapter reference with reversed numeric order (e.g. 5-2 luku)",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NUM+ LUKU (reversed range)",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.heading_edelle_otsikko_after_uusi",
            description="Heading placement before section after uusi verb: uusi N § edellä otsikko",
            node_kind="SurfaceHeadingPlacement",
            category="structural",
            shape="UUSI NUM PYKALA EDELLA OTSIKKO",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.heading_edelle_otsikko_target_list",
            description=(
                "Target-first heading placement with a list/range of sections: "
                "<num_list> §:n edelle uusi otsikko, inside a coordinated insert "
                "enumeration (the multi-target form previously aborted the parse)"
            ),
            node_kind="SurfaceHeadingPlacement",
            category="structural",
            shape="NUM_LIST PYKALA:GEN EDELLA UUSI? OTSIKKO",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.including_preceding_heading_target",
            description="Section target including its preceding heading: N § otsikko",
            node_kind="SurfaceTargetRef",
            category="structural",
            shape="NUM PYKALA OTSIKKO",
            examples=(),
        )
    )

    reg.register(
        ParseRule(
            rule_id="fi.target_version_binding",
            description="Version binding: target labels bound to a cited statute version",
            node_kind="SurfaceTargetVersionBinding",
            category="structural",
            shape="NUM PYKALA (sellaisena kuin|siten kuin) STATUTE_REF",
            examples=(),
        )
    )

    # Every registered rule has exactly one tier; no tier names an unregistered rule.
    reg.assign_registers(_REGISTER_TIERS)
    return reg


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

FINLAND_RULE_REGISTRY: RuleRegistry = _build_registry()
