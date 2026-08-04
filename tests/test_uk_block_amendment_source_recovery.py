from __future__ import annotations

from dataclasses import replace

from farchive import Farchive

from lawvm.uk_legislation.effects import (
    UKEffectRecord,
    get_affecting_act_xml_from_archive,
    get_affecting_act_enacted_xml_from_archive,
    load_effects_for_statute_from_archive,
)
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.source_context import (
    UKAffectingSourceContext,
    _extract_from_affecting_source_context_with_observations,
    _build_affecting_source_context,
    _select_enacted_source_for_current_shell,
    shared_block_amendment_payload_for_placement,
    evict_source_root_caches,
)
from lawvm.uk_legislation.uk_grafter import _LEG_NS


def _effect(
    *,
    affected_provisions: str,
    affecting_provisions: str = "s. 175(2)(b)",
) -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_block_amendment_target_recovery",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2024-01-01",
        affected_uri="/id/ukpga/2000/10",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="10",
        affected_provisions=affected_provisions,
        affecting_uri="/id/ukpga/2022/32",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2022",
        affecting_number="32",
        affecting_provisions=affecting_provisions,
        affecting_title="Block Amendment Source Act",
        in_force_dates=[{"date": "2024-01-01", "prospective": "false"}],
    )


def _context(payload_label: str, *, payload_tag: str = "P1") -> UKAffectingSourceContext:
    if payload_tag == "P1":
        payload = f"""
                <P1><Pnumber>{payload_label}</Pnumber><P1para>
                  <P2><Pnumber>1</Pnumber><P2para>
                    <P3><Pnumber>b</Pnumber><P3para><Text>Nested payload text.</Text></P3para></P3>
                  </P2para></P2>
                </P1para>
                </P1>
        """
    else:
        payload = f"""
                <P2><Pnumber>{payload_label}</Pnumber><P2para>
                  <P3><Pnumber>a</Pnumber><P3para><Text>Nested payload text.</Text></P3para></P3>
                  <P3><Pnumber>b</Pnumber><P3para><Text>Nested payload text.</Text></P3para></P3>
                </P2para></P2>
        """
    payload_wrapper = (
        f"<P1group>{payload}</P1group>" if payload_tag == "P1" else payload
    )
    xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body>
        <P1 id="section-175"><Pnumber>175</Pnumber><P1para>
          <P2 id="section-175-2"><Pnumber>2</Pnumber><P2para>
            <P3 id="section-175-2-a"><Pnumber>a</Pnumber><P3para>
              <Text>after the gateway provision insert—</Text>
              <BlockAmendment>
                {payload_wrapper}
              </BlockAmendment>
            </P3para></P3>
          </P2para></P2>
        </P1para></P1>
      </Body>
    </Legislation>
    """.encode("utf-8")
    return _build_affecting_source_context(
        xml_bytes=xml,
        locator="memory://uk-block-amendment",
        authority_layer="AFFECTING_ACT_TEXT",
    ).source_context


def _suffix_context(*, ambiguous: bool = False) -> UKAffectingSourceContext:
    second = (
        "<P2 id=\"schedule-37-paragraph-11-2\"><Pnumber>2</Pnumber><P2para>"
        "<P3 id=\"schedule-37-paragraph-11-2-a\"><Pnumber>a</Pnumber>"
        "<P3para><Text>b branch.</Text></P3para></P3></P2para></P2>"
    )
    first = (
        "<P2 id=\"schedule-37-paragraph-11-1\"><Pnumber>1</Pnumber><P2para>"
        "<P3 id=\"schedule-37-paragraph-11-1-a\"><Pnumber>a</Pnumber>"
        "<P3para><Text>a branch.</Text></P3para></P3></P2para></P2>"
    )
    xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><Schedule id="schedule-37"><Pnumber>37</Pnumber><ScheduleBody>
        <P1 id="schedule-37-paragraph-11"><Pnumber>11</Pnumber><P1para>
          {first if ambiguous else ""}{second}
        </P1para></P1>
      </ScheduleBody></Schedule></Body>
    </Legislation>
    """.encode("utf-8")
    return _build_affecting_source_context(
        xml_bytes=xml,
        locator="memory://uk-parenthesized-suffix",
        authority_layer="AFFECTING_ACT_TEXT",
    ).source_context


def _suffix_operational_sibling_tie_context() -> UKAffectingSourceContext:
    xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><Schedule id="schedule-37"><Pnumber>37</Pnumber><ScheduleBody>
        <P1 id="schedule-37-paragraph-11"><Pnumber>11</Pnumber><P1para>
          <P2 id="schedule-37-paragraph-11-1"><Pnumber>1</Pnumber><P2para>
            <P3 id="schedule-37-paragraph-11-1-a"><Pnumber>a</Pnumber>
              <P3para><Text>a for “old” there shall be substituted “new”.</Text></P3para>
            </P3>
          </P2para></P2>
          <P2 id="schedule-37-paragraph-11-2"><Pnumber>2</Pnumber><P2para>
            <P3 id="schedule-37-paragraph-11-2-d"><Pnumber>d</Pnumber>
              <P3para><Text>d . . . . . . . . . . . . . .</Text></P3para>
            </P3>
          </P2para></P2>
        </P1para></P1>
      </ScheduleBody></Schedule></Body>
    </Legislation>
    """.encode("utf-8")
    return _build_affecting_source_context(
        xml_bytes=xml,
        locator="memory://uk-operational-sibling-tie",
        authority_layer="AFFECTING_ACT_TEXT",
    ).source_context


def _duplicate_label_sibling_context(*, ambiguous: bool = False) -> UKAffectingSourceContext:
    second_payload = (
        '<P2 id="section-58-2"><Pnumber>2</Pnumber>'
        '<P2para><Text>another replacement payload.</Text></P2para></P2>'
        if ambiguous
        else
        '<P2 id="section-58-2b"><Pnumber>2B</Pnumber><P2para><Text>2B text.</Text></P2para></P2>'
        '<P2 id="section-58-2c"><Pnumber>2C</Pnumber><P2para><Text>2C text.</Text></P2para></P2>'
    )
    xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><Schedule id="schedule-1"><ScheduleBody>
        <P1 id="schedule-1-paragraph-12"><Pnumber>12</Pnumber><P1para>
          <P3 id="schedule-1-paragraph-12-an1"><Pnumber>a</Pnumber><P3para>
            <Text>a for subsection (2) there shall be substituted—</Text>
            <BlockAmendment><P2 id="section-58-2"><Pnumber>2</Pnumber>
              <P2para><Text>replacement payload.</Text></P2para>
            </P2></BlockAmendment>
          </P3para></P3>
          <P3 id="schedule-1-paragraph-12-an2"><Pnumber>a</Pnumber><P3para>
            <Text>a before subsection (3) there shall be inserted—</Text>
            <BlockAmendment>
              {second_payload}
            </BlockAmendment>
          </P3para></P3>
        </P1para></P1>
      </ScheduleBody></Schedule></Body>
    </Legislation>
    """.encode("utf-8")
    return _build_affecting_source_context(
        xml_bytes=xml,
        locator="memory://uk-duplicate-label-sibling",
        authority_layer="AFFECTING_ACT_TEXT",
    ).source_context


def _shared_block_placement_context(*, ambiguous: bool = False) -> UKAffectingSourceContext:
    competing = (
        "<P2 id=\"schedule-37-paragraph-11-0\"><Pnumber>0</Pnumber><P2para>"
        "<Text>The following subsection—</Text><BlockAmendment><P2><Pnumber> </Pnumber>"
        "<P2para><Text>competing payload.</Text></P2para></P2></BlockAmendment>"
        "</P2para></P2>"
        if ambiguous
        else ""
    )
    xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><Schedule id="schedule-37"><Pnumber>37</Pnumber><ScheduleBody>
        <P1 id="schedule-37-paragraph-11"><Pnumber>11</Pnumber><P1para>
          {competing}
          <P2 id="schedule-37-paragraph-11-1"><Pnumber>1</Pnumber><P2para>
            <Text>The following subsection—</Text>
            <BlockAmendment><P2><Pnumber> </Pnumber><P2para>
              <Text>shared payload.</Text>
            </P2para></P2></BlockAmendment>
          </P2para></P2>
          <P2 id="schedule-37-paragraph-11-2"><Pnumber>2</Pnumber><P2para>
            <Text>The subsection shall be inserted—</Text>
            <P3 id="schedule-37-paragraph-11-2-a"><Pnumber>a</Pnumber><P3para>
              <Text>in section 17 (returns from banks etc.), after subsection (1), as subsection (1A);</Text>
            </P3para></P3>
          </P2para></P2>
        </P1para></P1>
      </ScheduleBody></Schedule></Body>
    </Legislation>
    """.encode("utf-8")
    return _build_affecting_source_context(
        xml_bytes=xml,
        locator="memory://uk-shared-block-placement",
        authority_layer="AFFECTING_ACT_ENACTED_TEXT",
    ).source_context


def test_exact_first_level_payload_target_selects_source_instruction() -> None:
    effect = _effect(affected_provisions="s. 343")
    result = _extract_from_affecting_source_context_with_observations(
        _context("343"),
        effect,
    )

    assert result.extracted_element is not None
    assert result.extracted_element.get("id") == "section-175-2-a"
    assert [row["rule_id"] for row in result.observations] == [
        "uk_affecting_act_block_amendment_target_source_selected"
    ]
    observation = result.observations[0]
    assert observation["blocking"] is False
    assert observation["selected_source_lane"] == "block_amendment_source_instruction"
    assert observation["payload_target_label"] == "343"
    assert observation["recovered_from_rule_id"] == (
        "uk_affecting_act_block_amendment_payload_descendant_ref_rejected"
    )


def test_mismatched_payload_target_remains_a_blocking_residual() -> None:
    effect = _effect(affected_provisions="s. 343(2)")
    result = _extract_from_affecting_source_context_with_observations(
        _context("1A", payload_tag="P2"),
        effect,
    )

    assert result.extracted_element is None
    assert len(result.observations) == 1
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_block_amendment_payload_descendant_ref_rejected"
    )
    assert result.observations[0]["blocking"] is True


def test_real_1970_effect_recovers_finance_act_2020_payload_source() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        effect = next(
            row
            for row in effects
            if row.effect_id == "key-e55e466f9c812fcb92ec7edc222377da"
        )
        context = _build_affecting_source_context(
            xml_bytes=get_affecting_act_xml_from_archive(effect.affecting_act_id, archive),
            locator="https://www.legislation.gov.uk/ukpga/2020/14/data.xml",
            authority_layer="AFFECTING_ACT_TEXT",
        ).source_context
        result = _extract_from_affecting_source_context_with_observations(context, effect)

    assert result.extracted_element is not None
    assert result.extracted_element.get("id") == "section-104-1"
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_block_amendment_target_source_selected"
    )
    assert result.observations[0]["payload_target_label"] == "12abzaa"


def test_unique_parenthesized_source_suffix_selects_typed_xml_node() -> None:
    effect = _effect(
        affected_provisions="s. 17(1A)",
        affecting_provisions="Sch. 37 para. 11(1)(2)(a)",
    )
    result = _extract_from_affecting_source_context_with_observations(
        _suffix_context(),
        effect,
    )

    assert result.extracted_element is not None
    assert result.extracted_element.get("id") == "schedule-37-paragraph-11-2-a"
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_parenthesized_source_suffix_selected"
    )
    assert result.observations[0]["normalized_affecting_provisions"] == (
        "Sch. 37 para. 11(2)(a)"
    )
    assert result.observations[0]["dropped_parenthesized_prefix"] == "(1)"


def test_parenthesized_suffix_tie_remains_unresolved() -> None:
    effect = _effect(
        affected_provisions="s. 17(1A)",
        affecting_provisions="Sch. 37 para. 11(1)(a)(2)(a)",
    )
    result = _extract_from_affecting_source_context_with_observations(
        _suffix_context(ambiguous=True),
        effect,
    )

    assert result.extracted_element is None
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected"
    )
    assert result.observations[0]["blocking"] is True


def test_parenthesized_suffix_dot_sibling_selects_typed_operational_source() -> None:
    effect = _effect(
        affected_provisions="s. 17(1A)",
        affecting_provisions="Sch. 37 para. 11(1)(a)(2)(d)",
    )
    effect = replace(effect, effect_type="words substituted")
    result = _extract_from_affecting_source_context_with_observations(
        _suffix_operational_sibling_tie_context(),
        effect,
    )

    assert result.extracted_element is not None
    assert result.extracted_element.get("id") == "schedule-37-paragraph-11-1-a"
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_parenthesized_source_suffix_"
        "operational_sibling_selected"
    )
    assert result.observations[0]["blocking"] is False


def test_duplicate_same_parent_label_uses_typed_payload_geometry() -> None:
    context = _duplicate_label_sibling_context()
    substitute = replace(
        _effect(
            affected_provisions="s. 58(2)",
            affecting_provisions="Sch. 1 para. 12(a)",
        ),
        effect_type="substituted",
    )
    inserted = _effect(
        affected_provisions="s. 58(2B)(2C)",
        affecting_provisions="Sch. 1 para. 12(b)",
    )
    try:
        first = _extract_from_affecting_source_context_with_observations(
            context,
            substitute,
        )
        second = _extract_from_affecting_source_context_with_observations(
            context,
            inserted,
        )
    finally:
        evict_source_root_caches(context.root)

    assert first.extracted_element is not None
    assert first.extracted_element.get("id") == "schedule-1-paragraph-12-an1"
    assert second.extracted_element is not None
    assert second.extracted_element.get("id") == "schedule-1-paragraph-12-an2"
    assert first.observations[0]["rule_id"] == (
        "uk_affecting_act_duplicate_structural_label_sibling_selected"
    )
    assert second.observations[0]["rule_id"] == (
        "uk_affecting_act_duplicate_structural_label_sibling_selected"
    )
    assert second.observations[0]["blocking"] is False


def test_duplicate_same_parent_label_true_tie_stays_unresolved() -> None:
    context = _duplicate_label_sibling_context(ambiguous=True)
    effect = replace(
        _effect(
            affected_provisions="s. 58(2)",
            affecting_provisions="Sch. 1 para. 12(a)",
        ),
        effect_type="substituted",
    )
    try:
        result = _extract_from_affecting_source_context_with_observations(context, effect)
    finally:
        evict_source_root_caches(context.root)

    assert result.extracted_element is None
    assert all(
        row["rule_id"] != "uk_affecting_act_duplicate_structural_label_sibling_selected"
        for row in result.observations
    )


def test_shared_block_payload_is_labelled_by_typed_placement_witness() -> None:
    context = _shared_block_placement_context()
    effect = _effect(
        affected_provisions="s. 17(1A)",
        affecting_provisions="Sch. 37 para. 11(1)(2)(a)",
    )
    try:
        extracted = _extract_from_affecting_source_context_with_observations(
            context,
            effect,
        )
        assert extracted.extracted_element is not None
        selection = shared_block_amendment_payload_for_placement(
            context,
            effect,
            extracted.extracted_element,
        )
    finally:
        evict_source_root_caches(context.root)

    assert selection.payload_element is not None
    assert any(
        child.tag.rsplit("}", 1)[-1] == "Pnumber"
        for child in selection.payload_element.iter()
    )
    payload_text = " ".join(str(part) for part in selection.payload_element.itertext())
    assert "1a" in payload_text.lower()
    assert "shared payload." in payload_text
    assert selection.observations[0]["rule_id"] == (
        "uk_affecting_act_shared_block_amendment_payload_for_placement_selected"
    )


def test_shared_block_payload_true_sibling_tie_stays_unresolved() -> None:
    context = _shared_block_placement_context(ambiguous=True)
    effect = _effect(
        affected_provisions="s. 17(1A)",
        affecting_provisions="Sch. 37 para. 11(1)(2)(a)",
    )
    try:
        extracted = _extract_from_affecting_source_context_with_observations(
            context,
            effect,
        )
        assert extracted.extracted_element is not None
        selection = shared_block_amendment_payload_for_placement(
            context,
            effect,
            extracted.extracted_element,
        )
    finally:
        evict_source_root_caches(context.root)

    assert selection.payload_element is None
    assert selection.observations == ()


def test_real_shared_block_placement_uses_enacted_payload_and_not_instruction_text() -> None:
    selected_ids = {
        "key-6b00a6a65a5c9af23464b42e02828a45": "In this section “bank” has the meaning given by section 840A of the principal Act.",
        "key-7ef42e74d68c451329c570127ac86b58": "In this section “bank” has the meaning given by section 840A of the principal Act.",
    }
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id, expected_text in selected_ids.items():
            effect = next(row for row in effects if row.effect_id == effect_id)
            extraction_cache: dict[str, UKAffectingSourceContext] = {}
            enacted_extraction_cache: dict[str, UKAffectingSourceContext] = {}
            diagnostics: list[dict[str, object]] = []
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache=extraction_cache,
                enacted_extraction_cache=enacted_extraction_cache,
                effect_diagnostics_out=diagnostics,
            )
            lowering: list[dict[str, object]] = []
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                lowering_rejections_out=lowering,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
            )
            assert selection.source_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
            assert selection.payload_element is not None
            assert len(ops) == 1
            assert ops[0].payload is not None
            assert ops[0].payload.text == expected_text
            assert all(
                row.get("rule_id") != "uk_effect_instruction_text_payload_rejected"
                for row in lowering
            )
            assert any(
                row.get("rule_id")
                == "uk_affecting_act_shared_block_amendment_payload_for_placement_selected"
                for row in diagnostics
            )
            for context in (*extraction_cache.values(), *enacted_extraction_cache.values()):
                evict_source_root_caches(context.root)


def test_real_consolidated_current_source_switches_to_operative_enacted_source() -> None:
    selected_ids = {
        "key-707f484a0d7910cf32b5b4de5612f85c": "uk_affecting_act_current_nonoperative_enacted_source_selected",
        "key-a7bc607e4876041cd5e5d8060db1375d": "uk_affecting_act_current_nonoperative_enacted_source_selected",
        "key-d23687270d98614921c3503c1ae7b055": "uk_affecting_act_current_nonoperative_enacted_source_selected",
    }
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        for effect_id, rule_id in selected_ids.items():
            effect = next(row for row in effects if row.effect_id == effect_id)
            extraction_cache: dict[str, UKAffectingSourceContext] = {}
            enacted_extraction_cache: dict[str, UKAffectingSourceContext] = {}
            diagnostics: list[dict[str, object]] = []
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache=extraction_cache,
                enacted_extraction_cache=enacted_extraction_cache,
                effect_diagnostics_out=diagnostics,
            )
            assert selection.source_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
            assert any(row.get("rule_id") == rule_id for row in diagnostics)
            for context in (*extraction_cache.values(), *enacted_extraction_cache.values()):
                evict_source_root_caches(context.root)


def test_real_1994_duplicate_label_source_branches_are_recovered() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        selected = {
            "key-0e22e5cb71598168209a3bc28b9bfb9e": "schedule-1-paragraph-12-an1",
            "key-9df04ddbd7ce5856d320440ac8a843db": "schedule-1-paragraph-12-an2",
        }
        for effect_id, expected_id in selected.items():
            effect = next(row for row in effects if row.effect_id == effect_id)
            context = _build_affecting_source_context(
                xml_bytes=get_affecting_act_enacted_xml_from_archive(
                    effect.affecting_act_id,
                    archive,
                ),
                locator=f"https://www.legislation.gov.uk/{effect.affecting_act_id}/enacted/data.xml",
                authority_layer="AFFECTING_ACT_ENACTED_TEXT",
            ).source_context
            result = _extract_from_affecting_source_context_with_observations(context, effect)
            evict_source_root_caches(context.root)
            assert result.extracted_element is not None
            assert result.extracted_element.get("id") == expected_id
            assert result.observations[0]["rule_id"] == (
                "uk_affecting_act_duplicate_structural_label_sibling_selected"
            )


def test_real_flattened_parenthesized_effects_select_operational_siblings() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effects = load_effects_for_statute_from_archive("ukpga/1970/9", archive)
        selected = {
            "key-577c776690515af233c431976834bc00": "schedule-2-paragraph-13-1-a",
            "key-5806d616ccec0b622da019e66dde67aa": "schedule-2-paragraph-13-1-b",
        }
        for effect_id, expected_id in selected.items():
            effect = next(row for row in effects if row.effect_id == effect_id)
            context = _build_affecting_source_context(
                xml_bytes=get_affecting_act_xml_from_archive(effect.affecting_act_id, archive),
                locator=f"https://www.legislation.gov.uk/{effect.affecting_act_id}/data.xml",
                authority_layer="AFFECTING_ACT_TEXT",
            ).source_context
            result = _extract_from_affecting_source_context_with_observations(context, effect)
            assert result.extracted_element is not None
            assert result.extracted_element.get("id") == expected_id
            assert result.observations[0]["rule_id"] == (
                "uk_affecting_act_parenthesized_source_suffix_"
                "operational_sibling_selected"
            )


def test_real_1996_effect_recovers_flattened_parenthesized_source_suffix() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == "key-6b00a6a65a5c9af23464b42e02828a45"
        )
        context = _build_affecting_source_context(
            xml_bytes=get_affecting_act_enacted_xml_from_archive(
                effect.affecting_act_id,
                archive,
            ),
            locator=f"https://www.legislation.gov.uk/{effect.affecting_act_id}/enacted/data.xml",
            authority_layer="AFFECTING_ACT_ENACTED_TEXT",
        ).source_context
        result = _extract_from_affecting_source_context_with_observations(context, effect)

    assert result.extracted_element is not None
    assert result.extracted_element.get("id") == "schedule-37-paragraph-11-2-a"
    assert result.observations[0]["rule_id"] == (
        "uk_affecting_act_parenthesized_source_suffix_selected"
    )


def test_numeric_current_shell_selects_enacted_instruction_source() -> None:
    """A current XML provision containing only its label must not hide enacted text."""
    effect = _effect(
        affected_provisions="s. 11(1)",
        affecting_provisions="s. 181(1)",
    )
    current_xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body>
        <P1 id="section-181"><Pnumber>181</Pnumber><P1para><Text /></P1para></P1>
      </Body>
    </Legislation>
    """.encode("utf-8")
    enacted_xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body>
        <P1 id="section-181"><Pnumber>181</Pnumber><P1para>
          <Text>181 1 For subsection (1) of section 11 there shall be inserted the word “reasonably”.</Text>
        </P1para></P1>
      </Body>
    </Legislation>
    """.encode("utf-8")
    current_context, current_error = _build_affecting_source_context(
        xml_bytes=current_xml,
        locator="memory://current-shell",
        authority_layer="AFFECTING_ACT_TEXT",
    )
    assert current_error is None
    current_result = _extract_from_affecting_source_context_with_observations(
        current_context,
        effect,
    )
    enacted_context_holder: list[UKAffectingSourceContext] = []

    def enacted_loader(_act_id: str, _archive: object) -> bytes:
        return enacted_xml

    try:
        selected_context, selected_element, observations = (
            _select_enacted_source_for_current_shell(
                effect=effect,
                archive=object(),
                current_context=current_context,
                current_el=current_result.extracted_element,
                enacted_context_cache={},
                enacted_xml_loader=enacted_loader,
            )
        )
        enacted_context_holder.append(selected_context)
        assert selected_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
        assert selected_element is not None
        selected_text = " ".join(str(part) for part in selected_element.itertext())
        assert "reasonably" in selected_text
        assert observations[0]["rule_id"] == (
            "uk_affecting_act_current_shell_enacted_source_selected"
        )
    finally:
        evict_source_root_caches(current_context.root)
        for context in enacted_context_holder:
            evict_source_root_caches(context.root)


def test_current_following_table_sibling_gap_selects_enacted_payload_lane() -> None:
    """A table moved outside its source-owned P2 is recovered from enacted XML."""
    effect = _effect(
        affected_provisions="s. 11(1A)",
        affecting_provisions="s. 181",
    )
    current_xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><P1 id="section-181"><Pnumber>181</Pnumber><P1para>
        <Text>For subsection (1) insert—</Text>
        <BlockAmendment>
          <P2><Pnumber>1A</Pnumber><P2para>
            <Text>The relevant day is specified in the following table.</Text>
          </P2para></P2>
          <Tabular><table cols="1"><tbody><tr><td>day</td></tr></tbody></table></Tabular>
        </BlockAmendment>
      </P1para></P1></Body>
    </Legislation>
    """.encode("utf-8")
    enacted_xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><P1 id="section-181"><Pnumber>181</Pnumber><P1para>
        <Text>For subsection (1) insert—</Text>
        <BlockAmendment><P2><Pnumber>1A</Pnumber><P2para>
          <Text>The relevant day is specified in the following table.</Text>
          <Tabular><table cols="1"><tbody><tr><td>day</td></tr></tbody></table></Tabular>
        </P2para></P2></BlockAmendment>
      </P1para></P1></Body>
    </Legislation>
    """.encode("utf-8")
    diagnostics: list[dict[str, object]] = []
    selection = select_source_for_effect(
        effect=effect,
        archive=object(),
        applicability_mode="effective_date_plus_feed_applied",
        extraction_cache={},
        enacted_extraction_cache={},
        effect_diagnostics_out=diagnostics,
        current_xml_loader=lambda _act_id, _archive: current_xml,
        enacted_xml_loader=lambda _act_id, _archive: enacted_xml,
    )
    try:
        assert selection.source_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
        assert selection.extracted_el is not None
        assert any(
            row.get("rule_id")
            == "uk_affecting_act_current_embedded_table_gap_enacted_source_selected"
            for row in diagnostics
        )
        lowering: list[dict[str, object]] = []
        ops = compile_effect_to_ir_ops(
            effect,
            selection.extracted_el,
            payload_extracted_el=selection.payload_element,
            source_root=selection.source_context.root,
            lowering_rejections_out=lowering,
        )
        assert len(ops) == 1
        assert ops[0].payload is not None
        assert any(child.kind.value == "table" for child in ops[0].payload.children)
    finally:
        evict_source_root_caches(selection.source_context.root)


def test_current_following_table_owned_payload_stays_on_current_lane() -> None:
    """The lane switch must not fire when the current P2 owns its table."""
    effect = _effect(
        affected_provisions="s. 11(1A)",
        affecting_provisions="s. 181",
    )
    current_xml = f"""
    <Legislation xmlns="{_LEG_NS}">
      <Body><P1 id="section-181"><Pnumber>181</Pnumber><P1para>
        <Text>For subsection (1) insert—</Text>
        <BlockAmendment><P2><Pnumber>1A</Pnumber><P2para>
          <Text>The relevant day is specified in the following table.</Text>
          <Tabular><table cols="1"><tbody><tr><td>day</td></tr></tbody></table></Tabular>
        </P2para></P2></BlockAmendment>
      </P1para></P1></Body>
    </Legislation>
    """.encode("utf-8")
    diagnostics: list[dict[str, object]] = []
    selection = select_source_for_effect(
        effect=effect,
        archive=object(),
        applicability_mode="effective_date_plus_feed_applied",
        extraction_cache={},
        enacted_extraction_cache={},
        effect_diagnostics_out=diagnostics,
        current_xml_loader=lambda _act_id, _archive: current_xml,
        enacted_xml_loader=lambda _act_id, _archive: b"<not-used/>",
    )
    try:
        assert selection.source_context.authority_layer == "AFFECTING_ACT_TEXT"
        assert not any(
            row.get("rule_id")
            == "uk_affecting_act_current_embedded_table_gap_enacted_source_selected"
            for row in diagnostics
        )
    finally:
        evict_source_root_caches(selection.source_context.root)
