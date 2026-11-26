"""Source-owned quoted structural-label payload regressions."""

from dataclasses import replace
from pathlib import Path
from typing import Any

from lxml import etree as ET
import pytest

from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core import tree_ops
from lawvm.core.compile_records import is_blocking_compile_record
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.statute_tree_paths import diff_ir_statute_paths_identity_pruned
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.uk_legislation.compiled_effect_facts import uk_compiled_effect_facts
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.lowering_records import (
    append_source_pathology_filter_lowering_rejections,
)
from lawvm.uk_legislation.source_adjudication import classify_uk_effect_source_pathology
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.target_parser import UK_ADJACENT_LETTER_ROMAN_TARGET_RULE_ID
from lawvm.uk_legislation.uk_amendment_replay import (
    UKReplayPipeline,
    _classify_compiled_effect_source_pathology,
)
from lawvm.uk_legislation.uk_grafter import _LEG_NS, parse_uk_statute_ir_bytes

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

requires_uk_archive = pytest.mark.skipif(
    not _DB_PATH.exists(), reason="UK farchive is not available"
)

def _effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_quoted_structural_payload_label",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2009-04-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 42(7)(g) and word",
        affecting_uri="/id/ukpga/2009/4",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2009",
        affecting_number="4",
        affecting_provisions="Sch. 1 para. 302(d)",
        affecting_title="Corporation Tax Act 2009",
        in_force_dates=[{"date": "2009-04-01", "prospective": "false"}],
    )

def _source_payload(label: str = "“g") -> ET._Element:
    return ET.fromstring(
        f"""
        <P3 xmlns="{_LEG_NS}" id="schedule-1-paragraph-302-d">
          <Pnumber>d</Pnumber>
          <P3para>
            <Text>at the end insert</Text>
            <BlockAmendment>
              <Text>, and</Text>
              <P3><Pnumber>{label}</Pnumber><P3para>
                <Text>sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009.</Text>
              </P3para></P3>
            </BlockAmendment>
          </P3para>
        </P3>
        """
    )

def test_synthetic_quoted_payload_label_is_normalized_and_not_rejected() -> None:
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source_payload(),
        lowering_rejections_out=lowering,
    )

    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.label == "g"
    assert ops[0].payload.text == (
        "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."
    )
    assert any(
        row.get("rule_id") == "uk_effect_quoted_structural_payload_label_normalized"
        and row.get("raw_payload_label") == "“g"
        and row.get("normalized_payload_label") == "g"
        for row in lowering
    )

    facts = uk_compiled_effect_facts(ops=ops, lowering_rejections=lowering)
    assert (
        classify_uk_effect_source_pathology(
            extracted_tag="P3",
            extracted_text="d at the end insert , and “g sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009.",
            op_actions=facts.op_actions,
            payload_kinds=facts.payload_kinds,
            payload_texts=facts.payload_texts,
            target_paths=facts.target_paths,
            lowering_rule_ids=facts.lowering_rule_ids,
            effect_type=_effect().effect_type,
            is_structural=True,
        )
        == ""
    )
    filter_rows: list[dict[str, Any]] = []
    assert (
        append_source_pathology_filter_lowering_rejections(
            _effect(),
            source_pathology="",
            structural_for_replay=True,
            compiled_ops=ops,
            lowering_rejections_out=filter_rows,
        )
        is False
    )
    assert filter_rows == []

def test_synthetic_quoted_payload_label_negative_does_not_widen_to_target() -> None:
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source_payload("“h"),
        lowering_rejections_out=lowering,
    )

    assert not any(
        row.get("rule_id") == "uk_effect_quoted_structural_payload_label_normalized"
        for row in lowering
    )
    assert ops
    assert ops[0].payload is not None
    assert ops[0].payload.text != "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."

@requires_uk_archive
def test_real_2009_4_quoted_structural_payload_label_replays_as_child_payload() -> None:
    effect_id = "key-b23096de94f6fbb7ffa1e0c1de4f1d4a"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        lowering: list[dict[str, Any]] = []
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=lowering,
            )
            assert len(ops) == 1
            assert ops[0].payload is not None
            assert ops[0].payload.label == "g"
            assert ops[0].payload.text == (
                "sections 109(1), 124(2), 127(2), 178 and 268 of CTA 2009."
            )
            assert any(
                row.get("rule_id")
                == "uk_effect_quoted_structural_payload_label_normalized"
                for row in lowering
            )
            assert all(
                row.get("rule_id") != "uk_effect_instruction_text_payload_rejected"
                for row in lowering
            )
            assert (
                _classify_compiled_effect_source_pathology(
                    effect=effect,
                    extracted_tag="P3",
                    extracted_text=(
                        "d at the end insert , and “g sections 109(1), 124(2), "
                        "127(2), 178 and 268 of CTA 2009."
                    ),
                    compiled_ops=ops,
                    lowering_rejections=lowering,
                    lowering_rejection_start_index=0,
                    structural_for_replay=True,
                )
                == ""
            )
        finally:
            evict_source_root_caches(selection.source_context.root)


@requires_uk_archive
def test_real_quoted_fifth_level_items_support_an_exact_leaf_replay() -> None:
    with Farchive(_DB_PATH, readonly=True) as archive:
        base_bytes = archive.get("https://www.legislation.gov.uk/ukpga/2003/42/enacted/data.xml")
        amender_bytes = archive.get("https://www.legislation.gov.uk/ukpga/2023/50/enacted/data.xml")
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/2003/42", archive)
            if row.effect_id == "key-f73998125e7db7df09ba36271ad86f7a"
        )
    assert base_bytes is not None and amender_bytes is not None
    base = parse_uk_statute_ir_bytes(base_bytes, statute_id="ukpga/2003/42")
    source = parse_corpus_xml(amender_bytes)
    clause = source.find(".//*[@id='schedule-14-paragraph-16-4']")
    assert clause is not None
    assert len(tuple(clause.iter("{*}P5"))) == 6
    try:
        ops = compile_effect_to_ir_ops(effect, clause, source_root=source)
    finally:
        evict_source_root_caches(source)
    assert [op.target.path[-1] for op in ops] == [("paragraph", "33a"), ("paragraph", "33b")]
    inserted = replay_uk_ops(base, ops, allow_oracle_alignment=False)

    patch_effect = replace(
        effect,
        effect_id="test-exact-fifth-level-item",
        effect_type="words substituted",
        affected_provisions="Sch. 3 para. 33A(b)(ii)(a)",
    )
    patch = ET.fromstring(f"""
        <P5 xmlns="{_LEG_NS}"><Pnumber>a</Pnumber><P5para>
          <Text>In paragraph 33A(b)(ii)(a), for “term of imprisonment” substitute “specified sentence”.</Text>
        </P5para></P5>
    """)
    edits = compile_effect_to_ir_ops(patch_effect, patch)
    assert [op.target.path for op in edits] == [
        (("schedule", "3"), ("paragraph", "33a"), ("item", "b"), ("item", "ii"), ("item", "a"))
    ]
    replayed = replay_uk_ops(inserted, edits, allow_oracle_alignment=False)

    def leaf_text(statute, paragraph):
        schedule = next(schedule for schedule in statute.supplements if schedule.label == "SCHEDULE 3")

        def walk(node):
            yield node
            for child in node.children:
                yield from walk(child)

        node = next(provision for provision in walk(schedule) if provision.label == paragraph)
        for label in ("b", "ii", "a"):
            node = next(child for child in node.children if child.label == label)
        return node.text

    assert leaf_text(inserted, "33A") == leaf_text(inserted, "33B") == "sentenced to a term of imprisonment,"
    assert leaf_text(replayed, "33A") == "sentenced to a specified sentence,"
    assert leaf_text(replayed, "33B") == leaf_text(inserted, "33B")


@pytest.mark.parametrize("roman", ["i", "ii"])
def test_quoted_fifth_level_sibling_substitution_preserves_parent(roman: str) -> None:
    effect = replace(
        _effect(),
        effect_type="substituted",
        affected_provisions=f"s. 1(1)(a)({roman})(a)(b)",
    )
    quoted_payload = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P5><Pnumber>a</Pnumber><P5para><Text>New a.</Text></P5para></P5>
          <P5><Pnumber>b</Pnumber><P5para><Text>New b.</Text></P5para></P5>
        </BlockAmendment>
    """)
    base = parse_uk_statute_ir_bytes(f"""
        <Legislation xmlns="{_LEG_NS}"><Body>
          <P1><Pnumber>1</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
            <P3><Pnumber>a</Pnumber><P3para><P4><Pnumber>{roman}</Pnumber><P4para>
              <Text>Parent text.</Text>
              <P5><Pnumber>a</Pnumber><P5para><Text>Old a.</Text></P5para></P5>
              <P5><Pnumber>b</Pnumber><P5para><Text>Old b.</Text></P5para></P5>
            </P4para></P4></P3para></P3>
          </P2para></P2></P1para></P1>
        </Body></Legislation>
    """.encode(), statute_id="ukpga/1970/9")

    parent_path = (("section", "1"), ("subsection", "1"), ("paragraph", "a"), ("subparagraph", roman))
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(effect, quoted_payload, lowering_rejections_out=lowering)
    assert [op.target.path for op in ops] == [
        (*parent_path, ("item", "a")), (*parent_path, ("item", "b")),
    ]
    assert all(op.action is StructuralAction.REPLACE for op in ops)
    (decision,) = [row for row in lowering if row["rule_id"] == UK_ADJACENT_LETTER_ROMAN_TARGET_RULE_ID]
    assert decision["reason_code"] == "nested_fifth_level_items"
    assert decision["source_target_ref"] == effect.affected_provisions
    assert not is_blocking_compile_record(decision)
    replayed = replay_uk_ops(base, ops, allow_oracle_alignment=False)
    parent = tree_ops.resolve_required(replayed.body, parent_path)
    assert parent.text == "Parent text."
    assert [(child.kind, child.label, child.text) for child in parent.children] == [
        (IRNodeKind.ITEM, "a", "New a."),
        (IRNodeKind.ITEM, "b", "New b."),
    ]


def test_schedule_sibling_substitution_does_not_take_nested_p5_with_same_label() -> None:
    effect = replace(
        _effect(),
        effect_type="substituted",
        affected_provisions="Sch. 1 para. 2(1)(a)(b)",
    )
    quoted_payload = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P3><Pnumber>a</Pnumber><P3para>
            <Text>New outer a.</Text>
            <P4><Pnumber>i</Pnumber><P4para>
              <P5><Pnumber>a</Pnumber><P5para><Text>Nested a.</Text></P5para></P5>
              <P5><Pnumber>b</Pnumber><P5para><Text>Nested b.</Text></P5para></P5>
            </P4para></P4>
          </P3para></P3>
          <P3><Pnumber>b</Pnumber><P3para><Text>New outer b.</Text></P3para></P3>
        </BlockAmendment>
    """)
    base = parse_uk_statute_ir_bytes(f"""
        <Legislation xmlns="{_LEG_NS}"><Schedules><Schedule><Number>SCHEDULE 1</Number>
          <ScheduleBody><P1><Pnumber>2</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
            <P3><Pnumber>a</Pnumber><P3para><Text>Old outer a.</Text></P3para></P3>
            <P3><Pnumber>b</Pnumber><P3para><Text>Old outer b.</Text></P3para></P3>
          </P2para></P2></P1para></P1></ScheduleBody>
        </Schedule></Schedules></Legislation>
    """.encode(), statute_id="ukpga/1970/9")
    ops = compile_effect_to_ir_ops(effect, quoted_payload)
    replayed = replay_uk_ops(base, ops, allow_oracle_alignment=False)
    (schedule,) = replayed.supplements
    parent = tree_ops.resolve_required(schedule, (("paragraph", "2"), ("subparagraph", "1")))
    assert [(child.label, child.text) for child in parent.children] == [
        ("a", "New outer a."), ("b", "New outer b."),
    ]
    assert parent.children[0].children[0].children[1].text == "Nested b."


def test_quoted_p5_substitution_binds_the_numbered_ancestor_chain() -> None:
    effect = replace(_effect(), effect_type="substituted", affected_provisions="s. 1(1)(a)(ii)(b)")
    quote = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P3><Pnumber>a</Pnumber><P3para>
            <P4><Pnumber>i</Pnumber><P4para>
              <P5><Pnumber>b</Pnumber><P5para><Text>Wrong branch.</Text></P5para></P5>
            </P4para></P4>
            <P4><Pnumber>ii</Pnumber><P4para>
              <P5><Pnumber>b</Pnumber><P5para><Text>Owned wording.</Text></P5para></P5>
            </P4para></P4>
          </P3para></P3>
        </BlockAmendment>
    """)
    owned = tuple(quote.iter("{*}P5"))[1]
    for source in (quote, owned):
        (op,) = compile_effect_to_ir_ops(effect, source)
        assert op.payload is not None
        assert op.payload.text == "Owned wording."


@pytest.mark.parametrize("duplicate_child", [False, True])
def test_quoted_p5_binds_before_compact_schedule_shorthand_splits(duplicate_child: bool) -> None:
    effect = replace(_effect(), effect_type="substituted", affected_provisions="Sch. 1 para. 2(a)(ii)(b)")
    extra_payload = (
        "<P5><Pnumber>b</Pnumber><P5para><Text>Competing b.</Text></P5para></P5>"
        if duplicate_child else ""
    )
    quote = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P3><Pnumber>a</Pnumber><P3para><P4><Pnumber>ii</Pnumber><P4para>
            <P5><Pnumber>b</Pnumber><P5para><Text>New b.</Text></P5para></P5>
            {extra_payload}
          </P4para></P4></P3para></P3>
        </BlockAmendment>
    """)
    base = parse_uk_statute_ir_bytes(f"""
        <Legislation xmlns="{_LEG_NS}"><Schedules><Schedule><Number>SCHEDULE 1</Number>
          <ScheduleBody><P1><Pnumber>2</Pnumber><P1para>
            <P3><Pnumber>a</Pnumber><P3para><P4><Pnumber>ii</Pnumber><P4para>
              <Text>Parent text.</Text>
              <P5><Pnumber>b</Pnumber><P5para><Text>Old b.</Text></P5para></P5>
              <P5><Pnumber>c</Pnumber><P5para><Text>Sibling text.</Text></P5para></P5>
            </P4para></P4></P3para></P3>
          </P1para></P1></ScheduleBody>
        </Schedule></Schedules></Legislation>
    """.encode(), statute_id="ukpga/1970/9")
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(effect, quote, lowering_rejections_out=lowering)
    parent_path = (("paragraph", "2"), ("item", "a"), ("item", "ii"))
    (decision,) = [row for row in lowering if row["rule_id"] == UK_ADJACENT_LETTER_ROMAN_TARGET_RULE_ID]
    if duplicate_child:
        assert ops == []
        assert decision["reason_code"] == "conflicting_quoted_target_interpretations"
        assert is_blocking_compile_record(decision)
    else:
        (op,) = ops
        assert op.target.path == (("schedule", "1"), *parent_path, ("item", "b"))
        assert decision["reason_code"] == "quoted_fifth_level_item"
        assert not any(is_blocking_compile_record(row) for row in lowering)
    replayed = replay_uk_ops(base, ops, allow_oracle_alignment=False)
    (schedule,) = replayed.supplements
    parent = tree_ops.resolve_required(schedule, parent_path)
    assert parent.text == "Parent text."
    assert [(child.label, child.text) for child in parent.children] == [
        ("b", "Old b." if duplicate_child else "New b."), ("c", "Sibling text."),
    ]


def test_quoted_p5_disambiguates_a_consecutive_letter_reference() -> None:
    effect = replace(_effect(), effect_type="substituted", affected_provisions="s. 1(1)(h)(i)(j)")
    quote = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P3><Pnumber>h</Pnumber><P3para><P4><Pnumber>i</Pnumber><P4para>
            <P5><Pnumber>j</Pnumber><P5para><Text>New j.</Text></P5para></P5>
          </P4para></P4></P3para></P3>
        </BlockAmendment>
    """)
    base = parse_uk_statute_ir_bytes(f"""
        <Legislation xmlns="{_LEG_NS}"><Body>
          <P1><Pnumber>1</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
            <P3><Pnumber>h</Pnumber><P3para><P4><Pnumber>i</Pnumber><P4para>
              <Text>Parent text.</Text>
              <P5><Pnumber>j</Pnumber><P5para><Text>Old j.</Text></P5para></P5>
              <P5><Pnumber>k</Pnumber><P5para><Text>Sibling text.</Text></P5para></P5>
            </P4para></P4></P3para></P3>
          </P2para></P2></P1para></P1>
        </Body></Legislation>
    """.encode(), statute_id="ukpga/1970/9")
    ops = compile_effect_to_ir_ops(effect, quote)
    (op,) = ops
    parent_path = (("section", "1"), ("subsection", "1"), ("paragraph", "h"), ("subparagraph", "i"))
    assert op.target.path == (*parent_path, ("item", "j"))
    replayed = replay_uk_ops(base, ops, allow_oracle_alignment=False)
    parent = tree_ops.resolve_required(replayed.body, parent_path)
    assert parent.text == "Parent text."
    assert [(child.label, child.text) for child in parent.children] == [
        ("j", "New j."), ("k", "Sibling text."),
    ]


@pytest.mark.parametrize(("target", "effect_type", "payload_xml"), [
    (
        "Sch. 1 para. 2(1)(b)", "substituted",
        "<P5><Pnumber>b</Pnumber><P5para><Text>For the paragraph substitute the following.</Text></P5para></P5>",
    ),
    (
        "Sch. 1 para. 2(1)(b)", "inserted",
        "<P5><Pnumber>b</Pnumber><P5para><Text>For “old” substitute “new”.</Text></P5para></P5>",
    ),
    (
        "Sch. 1 para. 2(1)(a)(i)", "substituted",
        "<BlockAmendment><P5><Pnumber>i</Pnumber><P5para><Text>Wrong depth.</Text></P5para></P5></BlockAmendment>",
    ),
    (
        "s. 1(1)(a)(ii)(a)", "substituted",
        "<BlockAmendment><P5><Pnumber>b</Pnumber><P5para><Text>Wrong label.</Text></P5para></P5></BlockAmendment>",
    ),
    (
        "s. 1(1)(a)(ii)(b)", "substituted",
        """
        <BlockAmendment><P3><Pnumber>z</Pnumber><P3para>
          <BlockAmendment><P5><Pnumber>b</Pnumber><P5para>
            <Text>Foreign inner quote.</Text>
          </P5para></P5></BlockAmendment>
        </P3para></P3></BlockAmendment>
        """,
    ),
    (
        "s. 1(1)(a)(ii)(b)", "substituted",
        """
        <BlockAmendment>
          <P4><Pnumber>i</Pnumber><P4para><Text>Other branch.</Text></P4para></P4>
          <P5><Pnumber>b</Pnumber><P5para><Text>Wrong flat child.</Text></P5para></P5>
          <P4><Pnumber>ii</Pnumber><P4para><Text>Parent.</Text></P4para></P4>
          <P5><Pnumber>c</Pnumber><P5para><Text>Sibling text.</Text></P5para></P5>
        </BlockAmendment>
        """,
    ),
    (
        "s. 1(1)(a)(ii)(b)", "substituted",
        """
        <BlockAmendment>
          <P3><Pnumber>z</Pnumber><P3para><Text>Other branch.</Text></P3para></P3>
          <P4><Pnumber>i</Pnumber><P4para><Text>First parent.</Text></P4para></P4>
          <P5><Pnumber>c</Pnumber><P5para><Text>Other child.</Text></P5para></P5>
          <P4><Pnumber>ii</Pnumber><P4para><Text>Second parent.</Text></P4para></P4>
          <P5><Pnumber>b</Pnumber><P5para><Text>Wrong flat grandchild.</Text></P5para></P5>
        </BlockAmendment>
        """,
    ),
])
def test_unbound_p5_cannot_become_a_structural_payload(
    target: str, effect_type: str, payload_xml: str,
) -> None:
    effect = replace(_effect(), effect_type=effect_type, affected_provisions=target)
    source = ET.fromstring(f'<Source xmlns="{_LEG_NS}">{payload_xml}</Source>')[0]
    lowering: list[dict[str, Any]] = []
    assert compile_effect_to_ir_ops(effect, source, lowering_rejections_out=lowering) == []
    (refusal,) = [row for row in lowering if row["rule_id"] == "uk_effect_unbound_fifth_level_payload_rejected"]
    assert is_blocking_compile_record(refusal)
    assert refusal["strict_disposition"] == "block"


def test_flat_quoted_p4_substitution_owns_its_trailing_p5_rows() -> None:
    effect = replace(_effect(), effect_type="substituted", affected_provisions="s. 1(1)(a)(ii)")
    source = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P4><Pnumber>ii</Pnumber><P4para><Text>Parent.</Text></P4para></P4>
          <P5><Pnumber>a</Pnumber><P5para><Text>First child.</Text></P5para></P5>
          <P5><Pnumber>b</Pnumber><P5para><Text>Second child.</Text></P5para></P5>
        </BlockAmendment>
    """)
    (op,) = compile_effect_to_ir_ops(effect, source)
    assert op.payload is not None
    assert op.payload.text == "Parent."
    assert [(child.label, child.text) for child in op.payload.children] == [
        ("a", "First child."), ("b", "Second child."),
    ]
    (child_op,) = compile_effect_to_ir_ops(
        replace(effect, affected_provisions="s. 1(1)(a)(ii)(b)"), source,
    )
    assert child_op.payload is not None
    assert child_op.payload.text == "Second child."


@pytest.mark.parametrize("quoted_section", ["1", "9"])
@pytest.mark.parametrize("with_subsection", [True, False])
def test_flat_p5_binding_preserves_the_quoted_section(quoted_section: str, with_subsection: bool) -> None:
    target = "s. 1(1)(a)(ii)(b)" if with_subsection else "s. 1(a)(ii)(b)"
    subsection = "<P2><Pnumber>1</Pnumber></P2>" if with_subsection else ""
    effect = replace(_effect(), effect_type="substituted", affected_provisions=target)
    source = ET.fromstring(f"""
        <BlockAmendment xmlns="{_LEG_NS}">
          <P1><Pnumber>{quoted_section}</Pnumber></P1>
          {subsection}
          <P3><Pnumber>a</Pnumber></P3>
          <P4><Pnumber>ii</Pnumber></P4>
          <P5><Pnumber>b</Pnumber><P5para><Text>Replacement text.</Text></P5para></P5>
        </BlockAmendment>
    """)
    lowering: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(effect, source, lowering_rejections_out=lowering)
    if quoted_section == "1":
        (op,) = ops
        assert op.payload is not None
        assert op.payload.text == "Replacement text."
    else:
        assert ops == []
        rule_id = (
            "uk_effect_unbound_fifth_level_payload_rejected"
            if with_subsection else UK_ADJACENT_LETTER_ROMAN_TARGET_RULE_ID
        )
        (refusal,) = [row for row in lowering if row["rule_id"] == rule_id]
        assert is_blocking_compile_record(refusal)


@requires_uk_archive
def test_archived_fifth_level_substitution_replays_on_its_effective_date(tmp_path: Path) -> None:
    statute_id = "ukpga/2000/22"
    with Farchive(_DB_PATH, readonly=True) as archive:
        enacted = archive.get(f"https://www.legislation.gov.uk/{statute_id}/enacted/data.xml")
        assert enacted is not None
        base = parse_uk_statute_ir_bytes(enacted, statute_id=statute_id)
        effects = {row.effect_id: row for row in load_effects_for_statute_from_archive(statute_id, archive)}
        # The 2007 Act inserts sections 21A–21E in an anchor chain.
        # The 2011 Act substitutes the first leaf under 21E(4)(a)(ii).
        selected_effects = [
            effects["key-20eb8b968e3d8fe33b7e9b8a877180e5"],
            effects["key-490af2bf83fbedd39765f5c738f7992e"],
            effects["key-2445fa65983220c3bf4a7c1d52cd765d"],
            effects["key-7015df8d33046378c473a37281ef866a"],
        ]
        pipeline = UKReplayPipeline(tmp_path)
        lowering: list[dict[str, Any]] = []
        before_ops, effective_ops = (
            pipeline.compile_ops_for_statute(
                statute_id,
                pit_date=as_of,
                archive=archive,
                allow_metadata_backfill=False,
                authority_mode="source_text_only",
                allow_metadata_only_effects=False,
                lowering_rejections_out=lowering,
                preloaded_effects=selected_effects,
            )
            for as_of in ("2012-01-15", "2012-01-16")
        )

    assert not [row for row in lowering if is_blocking_compile_record(row)]
    assert not [row for row in lowering if row.get("strict_disposition") == "block"]
    assert len(effective_ops) == len(before_ops) + 1
    assert all(op.action is StructuralAction.INSERT for op in before_ops)
    (substitution,) = [op for op in effective_ops if op.action is StructuralAction.REPLACE]
    assert substitution.target.path == (
        ("section", "21e"), ("subsection", "4"), ("paragraph", "a"),
        ("subparagraph", "ii"), ("item", "a"),
    )
    assert substitution.source is not None
    assert substitution.source.statute_id == "ukpga/2011/13"
    assert substitution.source.effective == "2012-01-16"
    assert substitution.payload is not None
    assert substitution.payload.kind is IRNodeKind.ITEM
    assert substitution.payload.label == "a"
    assert substitution.payload.text == "a local policing body, or"

    before = replay_uk_ops(base, before_ops, allow_oracle_alignment=False)
    after = replay_uk_ops(base, effective_ops, allow_oracle_alignment=False)
    parent_path = (
        ("part", "Part II"), ("crossheading", ""), ("p1group", ""),
        ("section", "21E"), ("subsection", "4"), ("paragraph", "a"), ("subparagraph", "ii"),
    )
    before_parent = tree_ops.resolve_required(before.body, parent_path)
    after_parent = tree_ops.resolve_required(after.body, parent_path)
    assert [(child.label, child.text) for child in before_parent.children] == [
        ("a", "a police authority, or"),
        ("b", "a chief officer of police,"),
    ]
    assert [(child.label, child.text) for child in after_parent.children] == [
        ("a", "a local policing body, or"),
        ("b", "a chief officer of police,"),
    ]
    assert diff_ir_statute_paths_identity_pruned(before, after) == (
        (("lawvm_root", "body"), *parent_path, ("item", "a")),
    )
