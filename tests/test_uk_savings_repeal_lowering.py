"""Source-owned UK savings-qualified repeal admission regressions."""

from dataclasses import replace
from pathlib import Path
from typing import Any

from lxml import etree as ET
import pytest

from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.savings_repeal_lowering import (
    UK_SAVINGS_REPEAL_ADMITTED_RULE_ID,
    validate_source_owned_savings_repeal,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.xml_helpers import _text_content

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE
_SCHEDULE_REF = {
    "ref": "schedule-36",
    "uri": "https://www.legislation.gov.uk/id/ukpga/2008/9/schedule/36",
    "text": "Sch. 36",
}

def _effect(*, effect_id: str = "uk-savings-repeal-test") -> UKEffectRecord:
    return UKEffectRecord(
        effect_id=effect_id,
        effect_type="omitted",
        applied=True,
        requires_applied=False,
        modified="2009-04-01",
        affected_uri="/id/ukpga/1970/9",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="1970",
        affected_number="9",
        affected_provisions="s. 19A",
        affecting_uri="/id/ukpga/2008/9",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2008",
        affecting_number="9",
        affecting_provisions="Sch. 36 para. 66",
        affecting_title="Finance Act 2008",
        in_force_dates=[{"date": "2009-04-01", "applied": "true", "prospective": "false"}],
        savings_references=[dict(_SCHEDULE_REF)],
    )

def _source() -> ET._Element:
    return ET.fromstring(
        '<P1 xmlns="http://www.legislation.gov.uk/namespaces/legislation">'
        "66 Omit section 19A (power to call for documents for purposes of enquiries)."
        "</P1>"
    )

def _rule_ids(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row.get("rule_id") or "") for row in rows}

def test_source_owned_savings_omission_admits_only_typed_repeal() -> None:
    diagnostics: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(),
        _source(),
        lowering_rejections_out=diagnostics,
    )

    assert len(ops) == 1
    assert ops[0].action is StructuralAction.REPEAL
    assert ops[0].payload is None
    assert ops[0].source is not None
    assert ops[0].source.statute_id == "ukpga/2008/9"
    assert UK_SAVINGS_REPEAL_ADMITTED_RULE_ID in _rule_ids(diagnostics)
    admitted = next(
        row for row in diagnostics if row.get("rule_id") == UK_SAVINGS_REPEAL_ADMITTED_RULE_ID
    )
    assert admitted["savings_references"] == [_SCHEDULE_REF]
    assert admitted["operation_kinds"] == ("repeal",)
    assert admitted["strict_disposition"] == "proceed"
    assert admitted["quirks_disposition"] == "apply"
    assert all(
        row.get("rule_id") != "uk_effect_savings_references_qualified_repeal_blocked"
        for row in diagnostics
    )

def test_source_owned_savings_omission_remains_explicit_in_strict_profile(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    diagnostics: list[dict[str, Any]] = []
    ops = compile_effect_to_ir_ops(
        _effect(effect_id="uk-savings-repeal-strict-test"),
        _source(),
        lowering_rejections_out=diagnostics,
    )
    assert len(ops) == 1
    admitted = next(
        row for row in diagnostics if row.get("rule_id") == UK_SAVINGS_REPEAL_ADMITTED_RULE_ID
    )
    assert admitted["strict_disposition"] == "proceed"
    assert admitted["quirks_disposition"] == "apply"

def test_source_owned_savings_admission_rejects_widening_operation() -> None:
    source = OperationSource(
        statute_id="ukpga/2008/9",
        title="Finance Act 2008",
        effective="2009-04-01",
    )
    widening = LegalOperation(
        op_id="widening",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "19A"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="19A", text="replacement"),
        source=source,
    )
    result = validate_source_owned_savings_repeal(
        _effect(),
        [widening],
        extracted_el=_source(),
        extracted_text="66 Omit section 19A.",
    )
    assert result.applicable is True
    assert result.admitted is False
    assert result.reason_code == "replacement_payload_or_widening_carrier_present"

def test_source_owned_savings_admission_rejects_schedule_structural_repeal() -> None:
    source = OperationSource(
        statute_id="ukpga/2008/9",
        title="Finance Act 2008",
        effective="2009-04-01",
    )
    schedule_repeal = LegalOperation(
        op_id="schedule-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "2"),),
            root="supplements",
        ),
        source=source,
    )
    result = validate_source_owned_savings_repeal(
        _effect(),
        [schedule_repeal],
        extracted_el=_source(),
        extracted_text="66 Omit schedule 2.",
    )
    assert result.applicable is True
    assert result.admitted is False
    assert result.reason_code == "schedule_structural_repeal_requires_savings_scope"

def test_source_owned_savings_admission_allows_named_nested_schedule_paragraph() -> None:
    """A savings-qualified repeal of one named schedule paragraph is bounded.

    The conservative savings frontier is for a whole schedule container.  A
    source row that names one paragraph has an exact leaf boundary, just like a
    body-section repeal; admitting it must not widen to the containing schedule.
    """
    source = OperationSource(
        statute_id="ukpga/2008/9",
        title="Finance Act 2008",
        effective="2009-04-01",
    )
    paragraph_repeal = LegalOperation(
        op_id="nested-schedule-paragraph-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("schedule", "14"), ("paragraph", "19")),
            root="supplements",
        ),
        source=source,
    )
    result = validate_source_owned_savings_repeal(
        _effect(),
        [paragraph_repeal],
        extracted_el=_source(),
        extracted_text="3 Omit paragraph 19.",
    )
    assert result.applicable is True
    assert result.admitted is True
    assert result.reason_code == "source_bound_typed_repeal_operation"
    assert result.operation_kinds == ("repeal",)

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2008_9_savings_omission_is_source_owned() -> None:
    effect_id = "key-4b5f0893f0e1c7f20fa2665fc3d5de94"
    with Farchive(_DB_PATH, readonly=True) as archive:
        effect = next(
            row
            for row in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if row.effect_id == effect_id
        )
        diagnostics: list[dict[str, Any]] = []
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=diagnostics,
        )
        try:
            ops = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                payload_extracted_el=selection.payload_element,
                source_root=selection.source_context.root,
                source_authority_layer=selection.source_context.authority_layer,
                lowering_rejections_out=diagnostics,
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
        assert len(ops) == 1
        assert ops[0].action is StructuralAction.REPEAL
        assert UK_SAVINGS_REPEAL_ADMITTED_RULE_ID in _rule_ids(diagnostics)
        assert not any(
            row.get("rule_id") == "uk_effect_savings_references_qualified_repeal_blocked"
            for row in diagnostics
        )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2012_schedule_savings_repeals_remain_withheld() -> None:
    """The real repeal-table schedule rows must not erase saved schedules."""

    effect_ids = {
        "key-4dbc6a4d297f7b922871945f45fb22d2",  # Medicines Act Sch. 2
        "key-9847997e10d08115ac09f9477d71ed9f",  # Medicines Act Sch. 1A
    }
    with Farchive(_DB_PATH, readonly=True) as archive:
        rows = load_effects_for_statute_from_archive("ukpga/1968/67", archive)
        selected = [row for row in rows if row.effect_id in effect_ids]
        assert {row.effect_id for row in selected} == effect_ids
        for effect in selected:
            diagnostics: list[dict[str, Any]] = []
            selection = select_source_for_effect(
                effect=effect,
                archive=archive,
                applicability_mode="effective_date_plus_feed_applied",
                extraction_cache={},
                enacted_extraction_cache={},
                effect_diagnostics_out=diagnostics,
            )
            try:
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    payload_extracted_el=selection.payload_element,
                    source_root=selection.source_context.root,
                    source_authority_layer=selection.source_context.authority_layer,
                    lowering_rejections_out=diagnostics,
                )
            finally:
                evict_source_root_caches(selection.source_context.root)
            assert ops == []
            blocked = [
                row
                for row in diagnostics
                if row.get("rule_id")
                == "uk_effect_savings_references_qualified_repeal_blocked"
            ]
            assert len(blocked) == 1
            assert (
                blocked[0].get("source_owned_admission_reason_code")
                == "schedule_structural_repeal_requires_savings_scope"
            )

@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK farchive is not available")
def test_real_2020_17_savings_qualified_nested_schedule_omissions_replay() -> None:
    """The four IP-completion omissions remove only their named paragraphs.

    The enacted 2020 Act contains these schedule paragraphs; its current XML
    omits them.  Their source rows carry a Schedule 27 savings reference, but
    the operation boundary is the explicitly named paragraph, not the whole
    schedule.  Replay therefore admits the typed leaf repeals while retaining
    the savings reference as an audit observation.
    """
    from farchive import Farchive

    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor

    expected = {
        "key-56aa51567cb5ff76cf2d98264f85bdbe": (
            ("schedule", "14"),
            ("schedule-14-paragraph-20",),
        ),
        "key-bc1632bc2552f042beb7852f546f9575": (
            ("schedule", "14"),
            ("schedule-14-paragraph-19",),
        ),
        "key-88b3764ad47896863f4574c65a627c91": (
            ("schedule", "15"),
            (
                "schedule-15-paragraph-21",
                "schedule-15-paragraph-22",
                "schedule-15-paragraph-23",
            ),
        ),
        "key-144309efbd55247d70f159d9aae63823": (
            ("schedule", "22"),
            (
                "schedule-22-paragraph-16",
                "schedule-22-paragraph-17",
                "schedule-22-paragraph-18",
                "schedule-22-paragraph-19",
            ),
        ),
    }
    enacted_url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
    with Farchive(str(_DB_PATH), readonly=True) as archive:
        effects = {
            effect.effect_id: effect
            for effect in load_effects_for_statute_from_archive("ukpga/2020/17", archive)
        }
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            "ukpga/2020/17",
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir
        executor = UKReplayExecutor(base)
        selections = []
        try:
            for effect_id, (schedule_path, _) in expected.items():
                effect = effects[effect_id]
                selection = select_source_for_effect(
                    effect=effect,
                    archive=archive,
                    applicability_mode="effective_date_plus_feed_applied",
                    extraction_cache={},
                    enacted_extraction_cache={},
                    effect_diagnostics_out=[],
                )
                selections.append(selection)
                records: list[dict[str, object]] = []
                ops = compile_effect_to_ir_ops(
                    effect,
                    selection.extracted_el,
                    source_root=selection.source_context.root,
                    source_authority_layer=selection.source_context.authority_layer,
                    lowering_rejections_out=records,
                    allow_payload_identity_synthesis=False,
                )
                assert ops
                assert all(op.target.path[0] == schedule_path for op in ops)
                assert all(op.action is StructuralAction.REPEAL for op in ops)
                assert not [row for row in records if row.get("blocking")]
                assert any(
                    row.get("rule_id") == UK_SAVINGS_REPEAL_ADMITTED_RULE_ID
                    for row in records
                )
                for op in ops:
                    executor.apply_op(op)
        finally:
            for selection in selections:
                evict_source_root_caches(selection.source_context.root)

        remaining_ids: set[str] = set()
        stack = [*executor.statute.supplements]
        while stack:
            node = stack.pop()
            node_id = str(node.attrs.get("id") or "")
            if node_id:
                remaining_ids.add(node_id)
            stack.extend(reversed(node.children))
        expected_removed_ids = {
            node_id
            for _, node_ids in expected.values()
            for node_id in node_ids
        }
        assert not remaining_ids.intersection(expected_removed_ids)


@pytest.mark.parametrize("kind", ["chapter", "part", "division", "crossheading"])
def test_a_cited_saving_can_preserve_a_group_despite_its_exact_address(kind: str) -> None:
    # A citation carried as a URI is still an express saving, even if the
    # source lacks a schedule reference or the feed uses another action label.
    effect = replace(_effect(), effect_type="revoked", savings_references=[{"uri": "/id/uksi/2009/404/article/3"}])
    op = LegalOperation(op_id="repeal", sequence=0, action=StructuralAction.REPEAL,
                        target=LegalAddress(path=(("schedule", "3"), (kind, "2")), root="supplements"))
    admission = validate_source_owned_savings_repeal(effect, [op], extracted_el=None, extracted_text=None)
    assert admission.applicable and not admission.admitted
    assert admission.reason_code == "container_repeal_requires_savings_scope"
    assert str(op.target) in admission.reason


@pytest.mark.skipif(not _DB_PATH.exists(), reason="UK archive unavailable")
@pytest.mark.parametrize("profile", ["", "uk_ingestion_v1"])
def test_compiled_chapter_repeal_preserves_the_expressly_saved_pension_chapter(
    monkeypatch: pytest.MonkeyPatch, profile: str,
) -> None:
    from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
    from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", profile)
    work = "ukpga/2003/1"
    locator = f"https://www.legislation.gov.uk/{work}/enacted/data.xml"
    with Farchive(_DB_PATH, readonly=True) as archive:
        source = archive.get("https://www.legislation.gov.uk/ukpga/2004/12/enacted/data.xml")
        assert source is not None
        paragraph = ET.fromstring(source).find(".//*[@id='schedule-36-paragraph-43']")
        assert paragraph is not None
        saving = _text_content(paragraph)
        assert "Chapter 9 of Part 9 of ITEPA 2003" in saving
        assert "continues to have effect until such date as the Treasury may by order appoint" in saving
        effect, = (
            row for row in load_effects_for_statute_from_archive(work, archive)
            if row.effect_id == "key-a680cbce1c87d2790d21ace769596b2b"
        )
        original = archive.get(locator)
        assert original is not None
        prior = load_enacted_base(work, original, archive, source_path=locator).base_ir
        findings: list[dict[str, Any]] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            work, pit_date="2006-04-06", archive=archive,
            preloaded_effects=[effect], lowering_rejections_out=findings,
        )
        result = replay_uk_ops_conserved(prior, ops, allow_oracle_alignment=False)
    assert len(result.applied_ops) == 0
    assert len(ops) == 0
    assert result.statute is prior
    refusal, = (row for row in findings if row.get("blocking"))
    assert refusal["source_owned_admission_reason_code"] == "container_repeal_requires_savings_scope"
    assert refusal["savings_references"] == effect.savings_references
    assert refusal["strict_disposition"] == "block"
