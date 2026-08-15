"""Unit tests for the typed Finland op-provenance / acceptance-mode model.

These lock the Phase-1 contract of ``lawvm.finland.op_provenance`` (the
consolidation target spec'd in ``notes/FI_OP_PROVENANCE_CONSOLIDATION_SPEC.md``)
and the typed ``blocks_in_strict()`` arbiter method on the recovery
authorization registry. Phase 1 does not wire the provenance type into
``AmendmentOp`` (that touches ``ops.py`` and is deferred to Phase 2), so these
tests cover the type's own semantics and the strict-disposition retirement.
"""

from __future__ import annotations

from typing import cast

from lawvm.core.compile_result import StrictProfile
from lawvm.finland.op_provenance import (
    AcceptanceMode,
    ConfidenceTier,
    Parsed,
    ProvenanceBag,
    RecognitionCoverage,
    RecognizerId,
    Recovered,
    RecoverySurface,
    SerializedProvenance,
    admits,
    deserialize_provenance,
    mode_for,
    serialize_provenance,
    serialized_bag_tags,
    serialized_provenance_bag,
)
from lawvm.finland.recovery_authorization_registry import (
    RECOVERY_AUTHORIZATION_RULES,
    recovery_authorization_rule,
)
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.target_selector_facades import fi_section_target


def _body_recovered() -> Recovered:
    return Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset({RecognizerId.EXTRACTION_FALLBACK_HEURISTIC}),
        tier=ConfidenceTier.HEURISTIC,
    )


def test_admits_strict_rejects_recovered_admits_parsed() -> None:
    parsed = Parsed(grammar_rule_id="fi.body.section_replace")
    recovered = _body_recovered()

    assert admits(AcceptanceMode.STRICT, parsed) is True
    assert admits(AcceptanceMode.STRICT, recovered) is False
    assert admits(AcceptanceMode.QUIRKS, parsed) is True
    assert admits(AcceptanceMode.QUIRKS, recovered) is True


def test_mode_for_none_profile_is_quirks() -> None:
    assert mode_for(None, _body_recovered()) is AcceptanceMode.QUIRKS
    assert mode_for(None, Parsed(grammar_rule_id="x")) is AcceptanceMode.QUIRKS


def test_mode_for_parsed_is_always_quirks_equivalent() -> None:
    # A Parsed op is never recovered, so the strictest profile still admits it.
    parsed = Parsed(grammar_rule_id="fi.body.section_replace")
    assert mode_for(default_finland_strict_profile(), parsed) is AcceptanceMode.QUIRKS


def test_mode_for_default_finland_profile_blocks_recovery_surfaces() -> None:
    # default_finland_strict_profile forbids target guessing, anchor resolution,
    # and omission expansion -> every recovery surface is STRICT.
    profile = default_finland_strict_profile()
    for surface, recognizer in (
        (RecoverySurface.BODY, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC),
        (RecoverySurface.TITLE, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC),
        (RecoverySurface.SCOPE, RecognizerId.CHAPTER_SCOPE_FROM_UNIQUE_LIVE_SECTION),
        (RecoverySurface.PAYLOAD, RecognizerId.NORMALIZE_ITEM_LIKE_TARGET),
    ):
        prov = Recovered(
            surface=surface,
            recognizer_ids=frozenset({recognizer}),
            tier=ConfidenceTier.HEURISTIC,
        )
        assert mode_for(profile, prov) is AcceptanceMode.STRICT, surface


def test_mode_for_lenient_profile_admits_recovery() -> None:
    lenient = StrictProfile(
        name="lenient_test",
        allows_target_guessing=True,
        allows_context_dependent_anchor_resolution=True,
        allows_omission_expansion=True,
    )
    for surface in (
        RecoverySurface.BODY,
        RecoverySurface.TITLE,
        RecoverySurface.SCOPE,
        RecoverySurface.PAYLOAD,
    ):
        prov = Recovered(
            surface=surface,
            recognizer_ids=frozenset({RecognizerId.EXTRACTION_FALLBACK_HEURISTIC}),
            tier=ConfidenceTier.HEURISTIC,
        )
        assert mode_for(lenient, prov) is AcceptanceMode.QUIRKS, surface


def test_mode_for_is_keyed_per_surface() -> None:
    # Profile forbids target guessing only: body/title STRICT, scope/payload QUIRKS.
    profile = StrictProfile(
        name="body_only_strict",
        allows_target_guessing=False,
        allows_context_dependent_anchor_resolution=True,
        allows_omission_expansion=True,
    )
    rids = frozenset({RecognizerId.EXTRACTION_FALLBACK_HEURISTIC})
    body = Recovered(surface=RecoverySurface.BODY, recognizer_ids=rids, tier=ConfidenceTier.HEURISTIC)
    scope = Recovered(surface=RecoverySurface.SCOPE, recognizer_ids=rids, tier=ConfidenceTier.HEURISTIC)
    payload = Recovered(surface=RecoverySurface.PAYLOAD, recognizer_ids=rids, tier=ConfidenceTier.HEURISTIC)
    assert mode_for(profile, body) is AcceptanceMode.STRICT
    assert mode_for(profile, scope) is AcceptanceMode.QUIRKS
    assert mode_for(profile, payload) is AcceptanceMode.QUIRKS


def test_confidence_tiers_are_discrete_string_enum() -> None:
    # No floats: every tier is a string-valued enum member.
    for tier in ConfidenceTier:
        assert isinstance(tier.value, str)
    # Title is the weakest surface by construction; the tiers are distinct.
    assert len({t.value for t in ConfidenceTier}) == len(list(ConfidenceTier))


def test_recognition_coverage_totality() -> None:
    assert RecognitionCoverage().is_total is True
    assert RecognitionCoverage(recognized_spans=((0, 5),)).is_total is True
    assert RecognitionCoverage(skipped_spans=((5, 9),)).is_total is False


def test_provenance_records_are_frozen_and_hashable() -> None:
    a = _body_recovered()
    b = _body_recovered()
    assert a == b
    assert hash(a) == hash(b)
    assert Parsed("x") == Parsed("x")


def test_recognizer_id_values_are_distinct_strings() -> None:
    # Closed namespace: every member is a distinct string-valued recognizer id.
    values = [r.value for r in RecognizerId]
    for v in values:
        assert isinstance(v, str)
    assert len(set(values)) == len(values)


def test_recognizer_id_values_match_existing_literals() -> None:
    # Each member's value is the literal string used at the apply/compile site it
    # will replace in Phase 2, so the rekey is mechanical and round-trippable.
    assert RecognizerId.SEC1_BODY_JOHTO.value == "sec1_body_johto_fallback"
    assert RecognizerId.BODY_ROOT_REPLACE.value == "body_root_replace_fallback"
    assert RecognizerId.UNCOVERED_BODY.value == "uncovered_body_recovery"
    assert RecognizerId.EXTRACTION_FALLBACK_HEURISTIC.value == "extraction_fallback_heuristic"
    assert (
        RecognizerId.JOLLOIN_MOMENT_RENUMBER_SUPPLEMENT.value == "jolloin_moment_renumber_supplement"
    )
    assert (
        RecognizerId.NAMED_TABLE_ROW_SINGLE_RECOVERY.value
        == "named_table_row_single_recovery"
    )
    assert (
        RecognizerId.NAMED_TABLE_ROW_MIXED_RECOVERY.value
        == "named_table_row_mixed_recovery"
    )
    assert (
        RecognizerId.UNIQUE_ITEM_LABEL_SUBSECTION_FALLBACK.value
        == "unique_item_label_subsection_fallback"
    )
    assert RecognizerId.NORMALIZE_ITEM_LIKE_TARGET.value == "normalize_item_like_target"
    assert (
        RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE.value
        == "rebase_duplicate_target_shifted_replace"
    )
    assert RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE.value == "rebase_replaced_renumber_source"
    assert (
        RecognizerId.CHAPTER_SCOPE_FROM_UNIQUE_LIVE_SECTION.value
        == "chapter_scope_from_unique_live_section"
    )
    assert RecognizerId.JOLLOIN_RENUMBER.value == "fi.jolloin_renumber"
    assert RecognizerId.REPEAL_VTS_VOIMAANTULO.value == "fi.repeal_vts_voimaantulo"


def test_recovered_recognizer_ids_are_composable() -> None:
    # Co-occurring recovery markers all land in the set; membership is the
    # Phase-2 apply-site query shape.
    prov = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(
            {RecognizerId.SEC1_BODY_JOHTO, RecognizerId.UNCOVERED_BODY}
        ),
        tier=ConfidenceTier.HEURISTIC,
    )
    assert RecognizerId.SEC1_BODY_JOHTO in prov.recognizer_ids
    assert RecognizerId.UNCOVERED_BODY in prov.recognizer_ids
    assert RecognizerId.BODY_ROOT_REPLACE not in prov.recognizer_ids
    # Equality / hashing is order-independent for the set.
    other = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(
            {RecognizerId.UNCOVERED_BODY, RecognizerId.SEC1_BODY_JOHTO}
        ),
        tier=ConfidenceTier.HEURISTIC,
    )
    assert prov == other
    assert hash(prov) == hash(other)


def test_blocks_in_strict_typed_method_matches_disposition() -> None:
    # Typed arbiter method replaces the stringly `strict_disposition == "block"`.
    for rule in RECOVERY_AUTHORIZATION_RULES.values():
        assert rule.blocks_in_strict() == (rule.strict_disposition == "block")
    # A known blocking rule and a known non-blocking rule.
    blocking = recovery_authorization_rule("ELAB.STRICT_REJECTED_OPERATION")
    assert blocking is not None and blocking.blocks_in_strict() is True
    nonblocking = recovery_authorization_rule("APPLY.LEGACY_DISPATCH_FALLBACK")
    assert nonblocking is not None and nonblocking.blocks_in_strict() is False


def test_recognizer_id_namespace_is_exhaustive_over_serialized_tag_bags() -> None:
    """Pin the full closed ``RecognizerId`` namespace (Step A census).

    Every tag string a whole-corpus census (59,574 statutes,
    ``official_consolidation`` replay) observed in the three serialized
    provenance bags — unioned with the static write-site literals that are
    written-then-stripped before serialization — has a typed ``RecognizerId``
    member whose ``.value`` is the exact literal. This guard fails loudly if a
    new tag string is added to a bag without a typed home (silent string growth)
    OR a member is renamed/dropped (serialized-identity drift).
    """
    expected_values = {
        # Boolean recovery flags on AmendmentOp.
        "sec1_body_johto_fallback",
        "body_root_replace_fallback",
        "uncovered_body_recovery",
        # extraction_provenance_tags serialized + write-site set.
        "extraction_fallback_heuristic",
        "extraction_body_root_replace",
        "extraction_enacting_formula_body_replace",
        "extraction_enacting_formula_body_insert",
        "extraction_ceremonial_body_only",
        "extraction_act_wide_body_section_replace",
        "extraction_title_fallback",
        "extraction_preamble_body",
        "jolloin_moment_renumber_supplement",
        "repeal_reenact_normalized",
        "numbered_table_target",
        "item_and_moment_target_supplement",
            "mixed_explicit_target_supplement",
            "sparse_osalta_row_omission_repeal",
            "named_table_row_single_recovery",
            "named_table_row_mixed_recovery",
            "fi.historical_top_level_kohta_as_subsection",
        # target_guessing_provenance_tags serialized + write-site set.
        "unique_item_label_subsection_fallback",
        "normalize_item_like_target",
        "rebase_duplicate_target_shifted_replace",
        "rebase_replaced_renumber_source",
        "rebase_sparse_stale_predecessor",
        "numbered_table_xml_subsection_offset",
        "follow_same_wave_migration",
        "preserve_same_wave_insert_descendant",
        # scope_provenance_tags serialized + closed read/write set.
        "chapter_scope_from_unique_live_section",
        "chapter_scope_from_base_unique_section",
        "chapter_scope_from_base_unique_descendant",
        "chapter_scope_carry_forward",
        "chapter_scope_from_explicit_chunk",
        "chapter_scope_from_preamble",
        "chapter_scope_from_same_amendment_stem",
        "chapter_scope_from_letter_suffix_stem_host",
        "operation_source_part_scope_without_chapter",
        "grouped_chapter_scope",
        "grouped_part_scope",
        "chapter_seed",
        "mixed_scope_group_merge",
        "identity_renumber_absent_target_to_insert",
        # scope_provenance_tags explicit-scope-rewrite witnesses (read by the
        # compile_result scope-witness legacy fallback + scope_confidence_from_tags).
        "chapter_scope_stripped_subsection_insert",
        "chapter_scope_stripped_section_facet_insert",
        "chapter_scope_stripped_unique_section",
        "chapter_scope_stripped_duplicate_label_outside_stated_chapter",
        # Branched witness_rule_id values.
        "fi.jolloin_renumber",
        "fi.repeal_vts_voimaantulo",
    }
    actual_values = {m.value for m in RecognizerId}
    assert actual_values == expected_values
    # No enum aliasing collapsed two members onto one value.
    assert len(actual_values) == len(list(RecognizerId))


def test_recognizer_bag_classification_is_total_and_partitions_namespace() -> None:
    """Every ``RecognizerId`` has a bag; the bagged members partition the namespace.

    The serialized provenance columns are reconstructed FROM the typed recognizer
    set via the bag classification, so the classification must be TOTAL over the
    closed namespace (no recognizer without a bag) and each bagged member must
    round-trip its literal back to itself in its own bag (and nowhere else).
    """
    from lawvm.finland.op_provenance import (
        ProvenanceBag,
        recognizer_bag,
        recognizer_for_tag,
    )

    bagged = 0
    for member in RecognizerId:
        bag = recognizer_bag(member)  # raises KeyError if a member is unclassified
        if bag is ProvenanceBag.NONE:
            # Boolean-flag / witness members synthesize no serialized bag tag.
            for serialized_bag in (
                ProvenanceBag.EXTRACTION,
                ProvenanceBag.TARGET_GUESSING,
                ProvenanceBag.SCOPE,
            ):
                assert recognizer_for_tag(serialized_bag, member.value) is None
            continue
        bagged += 1
        # The literal round-trips to its member in its own bag only.
        assert recognizer_for_tag(bag, member.value) is member
        for other in (
            ProvenanceBag.EXTRACTION,
            ProvenanceBag.TARGET_GUESSING,
            ProvenanceBag.SCOPE,
        ):
            if other is not bag:
                assert recognizer_for_tag(other, member.value) is None
    # Exactly the boolean-flag (3) + witness (2) members are unbagged.
    assert bagged == len(list(RecognizerId)) - 5


def test_derive_op_provenance_folds_every_serialized_bag_tag() -> None:
    """COMPLETENESS PIN: every serialized tag a write-site emits is captured.

    The migration replaces the three raw string bag columns with the typed
    provenance, so the derived ``recognizer_ids`` must losslessly capture every
    tag string the closed namespace can carry — including the Step-A members that
    earlier folds dropped (the ``extraction_*`` / scope / ``repeal_reenact_*``
    families). This fails loudly if a typed tag stops being folded (a silent
    serialization-content loss).
    """
    from lawvm.finland.op_provenance import ProvenanceBag, recognizer_bag
    from lawvm.finland.ops import _derive_op_provenance

    extraction = tuple(
        m.value for m in RecognizerId if recognizer_bag(m) is ProvenanceBag.EXTRACTION
    )
    target_guessing = tuple(
        m.value
        for m in RecognizerId
        if recognizer_bag(m) is ProvenanceBag.TARGET_GUESSING
    )
    scope = tuple(
        m.value for m in RecognizerId if recognizer_bag(m) is ProvenanceBag.SCOPE
    )

    prov = _derive_op_provenance(
        from_fallback=False,
        extraction_provenance_tags=extraction,
        target_guessing_provenance_tags=target_guessing,
        scope_provenance_tags=scope,
        witness_rule_id=RecognizerId.JOLLOIN_RENUMBER.value,
        # ``SEC1_BODY_JOHTO`` and ``BODY_ROOT_REPLACE`` are now stamped directly
        # (their legacy booleans were deleted in the M2 inversion), so they arrive
        # via ``stamped_recognizers``.
        stamped_recognizers=frozenset(
            {
                RecognizerId.SEC1_BODY_JOHTO,
                RecognizerId.BODY_ROOT_REPLACE,
                RecognizerId.UNCOVERED_BODY,
            }
        ),
    )
    assert isinstance(prov, Recovered)
    # Every member except the second witness (only one witness_rule_id per op)
    # is present: all bagged tags + the booleans + the stamped SEC1 + the witness.
    expected = {
        m
        for m in RecognizerId
        if m is not RecognizerId.REPEAL_VTS_VOIMAANTULO
    }
    assert prov.recognizer_ids == frozenset(expected)


def test_bag_tags_reconstructs_each_serialized_column() -> None:
    """The serialization codec round-trips a recognizer set back to bag columns."""
    from lawvm.finland.op_provenance import ProvenanceBag, bag_tags

    rids = frozenset(
        {
            RecognizerId.EXTRACTION_FALLBACK_HEURISTIC,
            RecognizerId.REPEAL_REENACT_NORMALIZED,
            RecognizerId.NORMALIZE_ITEM_LIKE_TARGET,
            RecognizerId.SCOPE_CARRY_FORWARD,
            # Boolean-flag member: contributes to NO serialized bag.
            RecognizerId.BODY_ROOT_REPLACE,
        }
    )
    assert bag_tags(rids, ProvenanceBag.EXTRACTION) == (
        "extraction_fallback_heuristic",
        "repeal_reenact_normalized",
    )
    assert bag_tags(rids, ProvenanceBag.TARGET_GUESSING) == ("normalize_item_like_target",)
    assert bag_tags(rids, ProvenanceBag.SCOPE) == ("chapter_scope_carry_forward",)
    # Boolean-flag member never lands in a serialized column.
    assert bag_tags(frozenset({RecognizerId.BODY_ROOT_REPLACE}), ProvenanceBag.EXTRACTION) == ()


def test_representative_scope_tag_is_deterministic_and_order_free() -> None:
    """The display-tag picker depends only on the typed SET, not insertion order.

    Order-free replacement for the positional ``scope_provenance_tags[0]`` read:
    the same recognizer set always yields the same representative scope tag, by a
    fixed precedence (explicit chunk > carry-forward), and a non-scope provenance
    yields ``None``.
    """
    from lawvm.finland.op_provenance import (
        ConfidenceTier,
        Parsed,
        Recovered,
        RecoverySurface,
        representative_scope_tag,
    )

    both = frozenset(
        {RecognizerId.SCOPE_FROM_PREAMBLE, RecognizerId.SCOPE_FROM_EXPLICIT_CHUNK}
    )
    rec = Recovered(
        surface=RecoverySurface.SCOPE, recognizer_ids=both, tier=ConfidenceTier.ANCHORED
    )
    # Highest-precedence scope recognizer wins, irrespective of set member order.
    assert representative_scope_tag(rec) == "chapter_scope_from_explicit_chunk"
    # A Recovered carrying only a non-scope (boolean-flag) recognizer has no scope tag.
    non_scope = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset({RecognizerId.BODY_ROOT_REPLACE}),
        tier=ConfidenceTier.HEURISTIC,
    )
    assert representative_scope_tag(non_scope) is None
    # Parsed / None provenance never carry a scope display tag.
    assert representative_scope_tag(Parsed(grammar_rule_id="r")) is None
    assert representative_scope_tag(None) is None


def test_amendment_op_provenance_is_replace_durable() -> None:
    """``provenance`` is STORED and CARRIED through ``dataclasses.replace``.

    Step B inversion: ``_provenance`` is an init field, so a non-marker-mutating
    ``replace`` carries the stored stamp (not a fresh re-derivation), while a
    marker-mutating ``replace`` re-derives so the stamp stays in lockstep with
    the markers (byte-identical while the markers remain authoritative).
    """
    from dataclasses import replace as dc_replace

    from lawvm.finland.op_provenance import has_recognizer
    from lawvm.finland.ops import AmendmentOp

    op = AmendmentOp(
        **fi_section_target("5"),
        extraction_provenance_tags=("extraction_fallback_heuristic",),
        _from_fallback=True,
    )
    assert has_recognizer(op.provenance, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC)

    # Non-marker-mutating replace CARRIES the same stamp object value.
    carried = dc_replace(op, op_id="renamed")
    assert carried.provenance == op.provenance

    # Marker-mutating replace re-derives, composing the new recognizer in.
    mutated = dc_replace(
        op, target_guessing_provenance_tags=("normalize_item_like_target",)
    )
    assert has_recognizer(mutated.provenance, RecognizerId.NORMALIZE_ITEM_LIKE_TARGET)
    assert has_recognizer(
        mutated.provenance, RecognizerId.EXTRACTION_FALLBACK_HEURISTIC
    )

    # A non-recovery op has no stamp, and the absence carries too.
    plain = AmendmentOp(**fi_section_target("7"))
    assert plain.provenance is None
    assert dc_replace(plain, op_id="x").provenance is None


def test_serialized_provenance_wire_carrier_round_trips_bag_views() -> None:
    """The named wire carrier preserves typed provenance and derived bags."""
    provenance = Recovered(
        surface=RecoverySurface.BODY,
        recognizer_ids=frozenset(
            {
                RecognizerId.EXTRACTION_FALLBACK_HEURISTIC,
                RecognizerId.NORMALIZE_ITEM_LIKE_TARGET,
                RecognizerId.SCOPE_FROM_PREAMBLE,
            }
        ),
        tier=ConfidenceTier.HEURISTIC,
        coverage=RecognitionCoverage(recognized_spans=((1, 4),), skipped_spans=((4, 6),)),
        from_fallback_provenance=True,
    )

    serialized = serialize_provenance(provenance)
    assert serialized is not None
    wire: SerializedProvenance = serialized
    assert deserialize_provenance(wire) == provenance
    assert serialized_provenance_bag(wire, ProvenanceBag.EXTRACTION) == (
        "extraction_fallback_heuristic",
    )
    assert serialized_bag_tags(wire, ProvenanceBag.TARGET_GUESSING) == (
        "normalize_item_like_target",
    )
    assert serialized_provenance_bag(wire, ProvenanceBag.SCOPE) == (
        "chapter_scope_from_preamble",
    )


def test_serialized_provenance_reader_fails_closed_for_malformed_wire() -> None:
    """Malformed projection input stays an absent provenance, never a guess."""
    assert deserialize_provenance(None) is None
    assert deserialize_provenance({}) is None
    malformed = cast(SerializedProvenance, ["not-a-mapping"])
    assert deserialize_provenance(malformed) is None
    assert serialized_bag_tags(None, ProvenanceBag.EXTRACTION) == ()
