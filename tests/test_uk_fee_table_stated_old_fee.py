"""Fee-table substitutions replace only the old fee the source states.

A fees order lists, per enactment, the new fee and (where different) the old
fee.  Replay replaces the stated old fee in the target.  When that fee is not
in the target text, or the row states no old fee, no other fee-shaped token
(``£n``, ``NIL``, ``sixpence`` ...) stands in for it: the patch is a blocking
text miss and the target text is unchanged (root AGENTS.md §1.1).
"""

from typing import Any

import pytest
from lxml import etree as ET

from lawvm.corpus_store import resolve_farchive_path

from lawvm.core.ir import IRNode, IRStatute, StructuralAction
from lawvm.core.semantic_types import IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_HTML_NS = "http://www.w3.org/1999/xhtml"


def _fees_order_source(old_fee: str) -> ET._Element:
    return ET.fromstring(
        f"""
        <Legislation xmlns="{_LEG_NS}"><Secondary><Body>
          <P1 id="article-2"><Pnumber>2</Pnumber><P1para><Text>The fees in
          column (4) of the Schedule are payable.</Text></P1para></P1>
        </Body><Schedules><Schedule id="schedule"><ScheduleBody><Tabular>
          <table xmlns="{_HTML_NS}"><tbody>
            <tr><td>(1)</td><td>(2)</td><td>(3)</td><td>(4)</td><td>(5)</td></tr>
            <tr><td>Enactment specifying fees</td><td></td>
                <td>Matter or case for which fee is payable</td>
                <td>Fee payable</td><td>Old fee (where different)</td></tr>
            <tr><td>1855 c. 81</td><td>Places of Worship Registration Act 1855</td>
                <td></td><td></td><td></td></tr>
            <tr><td></td><td>Section 5</td>
                <td>Certification of place of meeting for religious worship</td>
                <td>£28.00</td><td>{old_fee}</td></tr>
          </tbody></table>
        </Tabular></ScheduleBody></Schedule></Schedules></Secondary></Legislation>
        """
    )


def _effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_test_fee_table_stated_old_fee",
        effect_type="word substituted",
        applied=True,
        requires_applied=True,
        modified="2003-04-01",
        affected_uri="/id/ukpga/1855/81/section/5",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1855",
        affected_number="81",
        affected_provisions="s. 5",
        affecting_uri="/id/uksi/2002/3076/schedule",
        affecting_class="UnitedKingdomStatutoryInstrument",
        affecting_year="2002",
        affecting_number="3076",
        affecting_provisions="Sch.",
        affecting_title="Registration of Births, Deaths and Marriages (Fees) Order 2002",
        in_force_dates=[],
    )


def _compile_fee_op(old_fee: str) -> Any:
    source_root = _fees_order_source(old_fee)
    schedule = source_root.find(f".//{{{_LEG_NS}}}Schedule")
    ops = compile_effect_to_ir_ops(
        _effect(), schedule, sequence=0, lowering_rejections_out=[], source_root=source_root
    )
    assert [op.action for op in ops] == [StructuralAction.TEXT_PATCH]
    assert ops[0].target.path == (("section", "5"),)
    return ops[0]


def _replay(op: Any, section_text: str) -> tuple[str, list[CompileAdjudication]]:
    base = IRStatute(
        statute_id="ukpga/1855/81",
        title="Places of Worship Registration Act 1855",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    attrs={"eId": "section-5"},
                    text=section_text,
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor: Any = UKReplayExecutor(base, adjudications_out=adjudications)
    executor.apply_op(op)
    return executor.statute.body.children[0].text, adjudications


_TEXT_MISS_KIND = "uk_replay_text_match_synthetic_selector_gap"
_SECTION_TEXT = "The registrar shall be paid £10.00 for certifying, and NIL for a copy."


def test_stated_old_fee_present_is_replaced() -> None:
    op = _compile_fee_op("£10.00")
    assert op.text_patch.selector.match_text == "TEXT_FEE_SUM_£10.00"
    assert op.text_patch.replacement == "£28.00"

    text, adjudications = _replay(op, _SECTION_TEXT)

    assert text == "The registrar shall be paid £28.00 for certifying, and NIL for a copy."
    assert adjudications == []


def test_stated_old_fee_absent_is_text_miss_not_any_fee() -> None:
    op = _compile_fee_op("£12.50")

    text, adjudications = _replay(op, _SECTION_TEXT)

    assert text == _SECTION_TEXT
    assert [(row.kind, row.detail.get("blocking")) for row in adjudications] == [
        (_TEXT_MISS_KIND, True)
    ]


def test_row_without_old_fee_is_text_miss_not_any_fee() -> None:
    op = _compile_fee_op("")
    assert op.text_patch.selector.match_text == "TEXT_FEE_SUM_ANY"

    text, adjudications = _replay(op, _SECTION_TEXT)

    assert text == _SECTION_TEXT
    assert [(row.kind, row.detail.get("blocking")) for row in adjudications] == [
        (_TEXT_MISS_KIND, True)
    ]


# --- Real enactment --------------------------------------------------------

_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_real_fees_order_replaces_only_stated_old_fees() -> None:
    # uksi/2002/3076 Schedule, rows for the Births and Deaths Registration Act
    # 1953 s. 33(1): (i) NIL, (ii) £3.50, both with no old fee stated;
    # (iii) £5.50, old fee £5.00; (iv) £7.00, old fee £6.50; (v) £5.50, old
    # fee £5.00.  The two rows without an old fee must not rewrite every fee in
    # the subsection; the stated old fees are replaced where they occur.
    from farchive import Farchive

    with Farchive(str(_UK_ARCHIVE), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/1953/20", archive)
        }
        effect = effects["key-5c2d0206c57782ea203a550bea91d0dd"]
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=[],
            )
        finally:
            evict_source_root_caches(selection.source_context.root)

    assert [
        (op.text_patch.selector.match_text, op.text_patch.replacement)
        for op in ops
        if op.text_patch is not None
    ] == [
        ("TEXT_FEE_SUM_ANY", "NIL"),
        ("TEXT_FEE_SUM_ANY", "£3.50"),
        ("TEXT_FEE_SUM_£5.00", "£5.50"),
        ("TEXT_FEE_SUM_£6.50", "£7.00"),
        ("TEXT_FEE_SUM_£5.00", "£5.50"),
    ]
    # The feed targets one paragraph per table row.  Each live paragraph below
    # carries the fee that row amends plus a second, unrelated fee.
    live_texts = {
        "i": "first certificate, £2.00, or a search fee of £1.00",
        "ii": "other registrar certificate £3.50, or a search fee of £1.00",
        "iii": "superintendent registrar £5.00, or a search fee of £1.00",
        "iv": "Registrar General from a certified copy £6.50, or a search fee of £1.00",
        "v": "Registrar General from other records £5.00, or a search fee of £1.00",
    }
    base = IRStatute(
        statute_id="ukpga/1953/20",
        title="Births and Deaths Registration Act 1953",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="33",
                    attrs={"eId": "section-33"},
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            attrs={"eId": "section-33-1"},
                            children=tuple(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label=label,
                                    attrs={"eId": f"section-33-1-{label}"},
                                    text=text,
                                )
                                for label, text in live_texts.items()
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    executor: Any = UKReplayExecutor(base, adjudications_out=adjudications)
    for op in ops:
        executor.apply_op(op)

    paragraphs = {
        node.label: node.text for node in executor.statute.body.children[0].children[0].children
    }
    assert paragraphs == {
        # No old fee stated: no fee-shaped token stands in, so both stay.
        "i": "first certificate, £2.00, or a search fee of £1.00",
        "ii": "other registrar certificate £3.50, or a search fee of £1.00",
        # Stated old fee replaced; the unrelated fee is untouched.
        "iii": "superintendent registrar £5.50, or a search fee of £1.00",
        "iv": "Registrar General from a certified copy £7.00, or a search fee of £1.00",
        "v": "Registrar General from other records £5.50, or a search fee of £1.00",
    }
    # Row (i) states no old fee and its new fee is absent: a blocking text miss.
    # Row (ii)'s new fee is already the live fee, which replay records as an
    # already-rewritten observation.
    assert [(row.kind, row.detail.get("blocking")) for row in adjudications] == [
        (_TEXT_MISS_KIND, True),
        ("uk_replay_text_match_already_rewritten", False),
    ]
