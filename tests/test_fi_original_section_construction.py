"""Source-to-legal contributions at the actual original receiving cut."""

import copy
from collections.abc import Callable
from dataclasses import replace
from types import MappingProxyType

import pytest

from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.ir import IRNode
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.enactment_genesis.whole_work_original_consumption import ConsumedOriginalSection
from lawvm.finland.enactment_genesis.original_section_construction import (
    ConstructedOriginalSection,
    constructed_section_root,
)
from lawvm.finland.enactment_genesis import original_section_construction as construction
from tests.test_fi_original_body_programme import OriginalBodyNative as NativeOriginal, native as native_source_fixture
from lawvm.finland.original_enactment_source_completeness.content_families import (
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
    SourceSpanRole,
)

native = native_source_fixture


def _rich(native: NativeOriginal, eid: str) -> ConstructedOriginalSection:
    row = next(row for row in native.composition.whole_work_original.sections if row.section_eid == eid)
    assert type(row) is ConstructedOriginalSection
    return row


def _replace_section(native: NativeOriginal, section: ConsumedOriginalSection | ConstructedOriginalSection, *, expected_eid: str | None = None):
    receipt = native.composition.whole_work_original
    eid = section.section_eid if expected_eid is None else expected_eid
    return replace(native.composition, whole_work_original=replace(
        receipt, sections=tuple(section if row.section_eid == eid else row for row in receipt.sections)
    ))


def _replace_first_cell(value: IRNode, **changes) -> IRNode:
    subsection = value.children[2]
    table_index = next(index for index, node in enumerate(subsection.children) if node.kind is IRNodeKind.TABLE)
    table = subsection.children[table_index]
    row = table.children[0]
    cell = replace(row.children[0], **changes)
    row = replace(row, children=(cell, *row.children[1:]))
    table = replace(table, children=(row, *table.children[1:]))
    subsection = replace(subsection, children=tuple(table if index == table_index else child for index, child in enumerate(subsection.children)))
    return replace(value, children=(*value.children[:2], subsection))


def _faulty_application(native: NativeOriginal, eid: str, monkeypatch, alter: Callable[[IRNode], IRNode]):
    real = construction.construct_rich_section_ir

    def faulty(frame, subsection_label, source):
        value = real(frame, subsection_label, source)
        return alter(value) if frame.source_eid == eid else value

    monkeypatch.setattr(construction, "construct_rich_section_ir", faulty)
    good = _rich(native, eid)
    return replace(good, content_root=constructed_section_root(good))


def test_native_original_has_nine_source_bound_legal_contributions(native: NativeOriginal):
    receipt = native.composition.whole_work_original
    assert receipt.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert [row.section_eid for row in receipt.sections] == [f"sec_{n}" for n in range(1, 10)]
    assert all(row.section_value is not None for row in receipt.sections)
    plain = native.composition.observation_genesis.elaboration.account.plain_section_content.contributions
    for source in plain:
        row = next(row for row in receipt.sections if row.section_occurrence_id == source.source_section_occurrence_id)
        assert row.section_value is source.section_value
    inline = _rich(native, "sec_1")
    runs = inline.section_value.children[2].children[0].children
    assert [node.kind for node in runs] == [IRNodeKind.CONTENT, IRNodeKind.I, IRNodeKind.CONTENT]
    assert [len(node.text) for node in runs] == [582, 20, 332]
    exclusion = _rich(native, "sec_5").section_value.children[2]
    assert exclusion.children[0].kind is IRNodeKind.INTRO
    assert [item.children[0].text for item in exclusion.children[1:]] == [f"{n})\u2002" for n in range(1, 8)]
    assert all(item.label is None for item in exclusion.children[1:])
    first_table = next(node for node in _rich(native, "sec_6").section_value.children[2].children if node.kind is IRNodeKind.TABLE)
    assert [len(row.children) for row in first_table.children] == [3, 3, 3, 3]
    assert [(r, c) for r, row in enumerate(first_table.children) for c, cell in enumerate(row.children) if not cell.text.strip()] == [(0, 0), (0, 2), (1, 0)]
    assert all(cell.kind is IRNodeKind.CELL for row in first_table.children for cell in row.children)
    assert native.composition.account.checked_finland_base_origin is None
    assert native.composition.account.legal_state_value is None
    assert native.composition.account.base_history_origin is None


def test_rich_source_commitment_projection_is_complete_for_every_family(native: NativeOriginal):
    """The explicit root projection keeps every source field, unchanged.

    ``dataclasses.asdict`` here is an independent field census of the
    carriers; a carrier field the projection omits fails this test, so the
    ``section_content.v4`` root cannot drift silently.
    """
    from dataclasses import asdict

    rich = [row for row in native.composition.whole_work_original.sections if type(row) is ConstructedOriginalSection]
    families = {type(row.source.contribution).__name__ for row in rich}
    assert families == {
        "InlinePreservedParagraphContribution",
        "ExclusionListContribution",
        "OperativeTableContribution",
    }
    for row in rich:
        assert construction._rich_section_source_projection(row.source) == asdict(row.source)


@pytest.mark.parametrize("mutation", ("text", "kind", "attrs", "empty_label"))
def test_actual_body_checks_actual_application_before_accepting_resealed_commitment(native: NativeOriginal, mutation, monkeypatch):
    good = _rich(native, "sec_6")
    healthy_value = good.section_value
    changes = {
        "text": {"text": "invented empty-cell content"},
        "kind": {"kind": IRNodeKind.HEADER_CELL},
        "attrs": {"attrs": {"invented_legal_field": "hidden"}},
        "empty_label": {"label": ""},
    }[mutation]
    proposed = _faulty_application(native, "sec_6", monkeypatch, lambda value: _replace_first_cell(value, **changes))
    if mutation in {"attrs", "empty_label"}:
        assert structural_subtree_hash(healthy_value) == structural_subtree_hash(proposed.section_value)
        assert good.content_root == proposed.content_root
    forged = _replace_section(native, proposed)
    issues = body.check_finland_body_fragment_composition(native.request, forged)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in issues


def test_rich_guard_is_live_at_actual_body_receiver(native: NativeOriginal, monkeypatch):
    from lawvm.finland.enactment_genesis import fragment_programme_checked_reference as citation

    # Attrs share the structural root, so the source mapping guard is the
    # deciding premise. A changed content root also meets the new C2 join.
    proposed = _faulty_application(native, "sec_6", monkeypatch, lambda value: _replace_first_cell(value, attrs={"invented_legal_field": "hidden"}))
    forged = _replace_section(native, proposed)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)
    rejected = citation.assemble_fragment_programme_checked_reference(native.request, forged.observation_genesis, forged)
    assert rejected.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    monkeypatch.setattr(original, "check_constructed_original_section", lambda *args, **kwargs: True)
    monkeypatch.setattr(original, "_receive_constructed_original_value", lambda source, candidate, **kwargs: (candidate.section_value, structural_subtree_hash(candidate.section_value)))
    assert body.check_finland_body_fragment_composition(native.request, forged) == ()
    unsafe = citation.assemble_fragment_programme_checked_reference(native.request, forged.observation_genesis, forged)
    assert unsafe.outcome is citation.FragmentProgrammeCitationOutcome.CITED


def test_changed_rich_value_cannot_reuse_the_previous_programme(native: NativeOriginal, monkeypatch):
    proposed = _faulty_application(native, "sec_6", monkeypatch, lambda value: _replace_first_cell(value, text="invented empty-cell content"))
    forged = _replace_section(native, proposed)
    monkeypatch.setattr(original, "check_constructed_original_section", lambda *args, **kwargs: True)
    monkeypatch.setattr(original, "_receive_constructed_original_value", lambda source, candidate, **kwargs: (candidate.section_value, structural_subtree_hash(candidate.section_value)))
    issues = body.check_finland_body_fragment_composition(native.request, forged)
    assert body.FragmentCompositionCheckViolation.CUT2_CHECK_FAILED in issues
    assert body.FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE in issues


@pytest.mark.parametrize("mutation", ("bool_coordinate", "int_checked", "foreign_occurrence"))
def test_actual_body_checks_source_evidence_species_and_occurrence(native: NativeOriginal, mutation):
    good = _rich(native, "sec_6")
    evidence = good.contribution
    assert type(evidence) is OperativeTableContribution
    if mutation == "int_checked":
        evidence = replace(evidence, checked=1)
    else:
        cell = evidence.cells[0]
        cell = replace(cell, row_index=False) if mutation == "bool_coordinate" else replace(cell, cell_occurrence_id=evidence.cells[2].cell_occurrence_id)
        evidence = replace(evidence, cells=(cell, *evidence.cells[1:]))
    proposed = replace(good, source=replace(good.source, contribution=evidence))
    proposed = replace(proposed, content_root=constructed_section_root(proposed))
    if mutation in {"bool_coordinate", "int_checked"}:
        assert evidence == good.contribution  # Python equality alone loses this distinction.
    issues = body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed))
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in issues


def test_same_text_unique_source_occurrence_swap_is_not_legal_binding(native: NativeOriginal, monkeypatch):
    good = _rich(native, "sec_6")
    assert type(good.contribution) is OperativeTableContribution
    cells = list(good.contribution.cells)
    left, right = cells[0], cells[2]
    assert left.raw_text == right.raw_text and not left.raw_text.strip()
    cells[0] = replace(left, cell_occurrence_id=right.cell_occurrence_id, content_occurrence_id=right.content_occurrence_id)
    cells[2] = replace(right, cell_occurrence_id=left.cell_occurrence_id, content_occurrence_id=left.content_occurrence_id)
    assert len({cell.cell_occurrence_id for cell in cells}) == len(cells)
    evidence = replace(good.contribution, cells=tuple(cells))
    proposed = replace(good, source=replace(good.source, contribution=evidence))
    proposed = replace(proposed, content_root=constructed_section_root(proposed))
    assert proposed.section_value == good.section_value and proposed.content_root != good.content_root
    forged = _replace_section(native, proposed)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)
    monkeypatch.setattr(original, "check_constructed_original_section", lambda *args, **kwargs: True)
    monkeypatch.setattr(original, "_receive_constructed_original_value", lambda source, candidate, **kwargs: (candidate.section_value, structural_subtree_hash(candidate.section_value)))
    assert body.check_finland_body_fragment_composition(native.request, forged) == ()


def test_modern_body_receiver_does_not_rebuild_rich_candidate(native: NativeOriginal, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the receiver invoked the candidate converter")
    monkeypatch.setattr(original, "construct_original_section", forbidden)
    assert body.check_finland_body_fragment_composition(native.request, native.composition) == ()


@pytest.mark.parametrize("mutation", ("inline_tail", "list_intro", "item_label", "item_order", "empty_cell", "table_position"))
def test_actual_body_preserves_rich_internal_structure(native: NativeOriginal, mutation, monkeypatch):
    eid = "sec_1" if mutation == "inline_tail" else "sec_5" if mutation.startswith(("list", "item")) else "sec_6"
    good = _rich(native, eid)
    value = good.section_value
    subsection = value.children[2]
    if mutation == "inline_tail":
        paragraph = subsection.children[0]
        paragraph = replace(paragraph, children=(*paragraph.children[:2], replace(paragraph.children[2], text="altered tail")))
        subsection = replace(subsection, children=(paragraph,))
    elif mutation == "list_intro":
        subsection = replace(subsection, children=(replace(subsection.children[0], text="positive rather than negated list"), *subsection.children[1:]))
    elif mutation == "item_label":
        item = subsection.children[1]
        item = replace(item, children=(replace(item.children[0], text="2)\u2002"), item.children[1]))
        subsection = replace(subsection, children=(subsection.children[0], item, *subsection.children[2:]))
    elif mutation == "item_order":
        subsection = replace(subsection, children=(subsection.children[0], subsection.children[2], subsection.children[1], *subsection.children[3:]))
    elif mutation == "empty_cell":
        table = subsection.children[1]
        row = table.children[0]
        assert not row.children[0].text.strip()
        table = replace(table, children=(replace(row, children=row.children[1:]), *table.children[1:]))
        subsection = replace(subsection, children=(subsection.children[0], table))
    else:
        subsection = replace(subsection, children=tuple(reversed(subsection.children)))
    altered = replace(value, children=(*value.children[:2], subsection))
    proposed = _faulty_application(native, eid, monkeypatch, lambda _value: altered)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed))


@pytest.mark.parametrize("mutation", ("missing", "duplicate", "legacy_downgrade", "revision", "parent", "source_order", "source_subject"))
def test_actual_body_uses_original_population_and_mode(native: NativeOriginal, mutation):
    receipt = native.composition.whole_work_original
    rows = receipt.sections
    if mutation == "missing":
        rows = rows[1:]
    elif mutation == "duplicate":
        rows = (rows[0], *rows)
    elif mutation == "legacy_downgrade":
        historical = original.consume_whole_work_original(native.composition.observation_genesis, content_profile_id="fi_original_section_source_projection_v3")
        rows = historical.sections
        assert rows[0].section_value is None
    else:
        changes = {
            "revision": {"revision_id": "foreign-revision"},
            "parent": {"placement_parent_occurrence_id": "foreign-compartment"},
            "source_order": {"source_order": 1},
            "source_subject": {"source_subject_root": "foreign-source-subject"},
        }[mutation]
        assert type(rows[0]) is ConstructedOriginalSection
        changed = replace(rows[0], **changes)
        changed = replace(changed, content_root=constructed_section_root(changed))
        rows = (changed, *rows[1:])
    forged = replace(native.composition, whole_work_original=replace(receipt, sections=rows))
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)


@pytest.mark.parametrize("slot", ("source_text", "checked_flag"))
def test_actual_receiver_refuses_hostile_protocols_before_reading(native: NativeOriginal, slot):
    class Hostile:
        def __eq__(self, other):
            raise AssertionError("unqualified equality protocol invoked")

        def __bool__(self):
            raise AssertionError("unqualified truth protocol invoked")

        def __iter__(self):
            raise AssertionError("unqualified iteration protocol invoked")

    good = _rich(native, "sec_1")
    assert type(good.contribution) is InlinePreservedParagraphContribution
    if slot == "source_text":
        spans = good.contribution.spans
        source = replace(good.contribution, spans=(replace(spans[0], text=Hostile()), *spans[1:]))
        proposed = replace(good, source=replace(good.source, contribution=source))
    else:
        proposed = replace(good, source=replace(good.source, contribution=replace(good.contribution, checked=Hostile())))
    # The malformed transported candidate retains an old commitment. The
    # receiver must reject species before properties, equality or rehashing.
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed))


def test_actual_body_requires_registered_source_enum_members(native: NativeOriginal, monkeypatch):
    good = _rich(native, "sec_1")
    assert type(good.contribution) is InlinePreservedParagraphContribution
    first = good.contribution.spans[0]
    counterfeit = str.__new__(SourceSpanRole, first.role.value)
    object.__setattr__(counterfeit, "_value_", "foreign_role")
    evidence = replace(good.contribution, spans=(replace(first, role=counterfeit), *good.contribution.spans[1:]))
    proposed = replace(good, source=replace(good.source, contribution=evidence))
    proposed = replace(proposed, content_root=constructed_section_root(proposed))
    assert evidence == good.contribution and proposed.content_root == good.content_root
    forged = _replace_section(native, proposed)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)
    monkeypatch.setattr(original, "check_constructed_original_section", lambda *args, **kwargs: True)
    monkeypatch.setattr(original, "_receive_constructed_original_value", lambda source, candidate, **kwargs: (candidate.section_value, structural_subtree_hash(candidate.section_value)))
    assert body.check_finland_body_fragment_composition(native.request, forged) == ()


@pytest.mark.parametrize("mutation", ("frame_bool", "subsection_int", "frame_source", "frame_text"))
def test_actual_body_admits_the_complete_source_frame_before_deriving(native: NativeOriginal, mutation):
    good = _rich(native, "sec_1")
    assert type(good.contribution) is InlinePreservedParagraphContribution
    source = good.source
    if mutation == "subsection_int":
        source = replace(source, subsection_label=1)
    else:
        changes = {
            "frame_bool": {"number": True},
            "frame_source": {"num_occurrence_id": "foreign-frame-occurrence"},
            "frame_text": {"heading_text": "invented heading"},
        }[mutation]
        source = replace(source, frame=replace(source.frame, **changes))
    proposed = replace(good, source=source)
    if mutation != "subsection_int":
        proposed = replace(proposed, content_root=constructed_section_root(proposed))
    if mutation == "frame_bool":
        assert source == good.source
    issues = body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed))
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in issues


@pytest.mark.parametrize("slot", ("source", "source_frame", "source_body", "source_spans", "span_text", "frame_number"))
def test_actual_body_refuses_missing_graph_slots(native: NativeOriginal, slot):
    good = _rich(native, "sec_1")
    assert type(good.contribution) is InlinePreservedParagraphContribution
    proposed = copy.copy(good)
    if slot == "source":
        object.__delattr__(proposed, "source")
    elif slot in {"source_frame", "source_body"}:
        source = copy.copy(good.source)
        object.__delattr__(source, "frame" if slot == "source_frame" else "contribution")
        proposed = replace(good, source=source)
    elif slot == "source_spans":
        evidence = copy.copy(good.contribution)
        object.__delattr__(evidence, "spans")
        proposed = replace(good, source=replace(good.source, contribution=evidence))
    elif slot == "span_text":
        first = copy.copy(good.contribution.spans[0])
        object.__delattr__(first, "text")
        proposed = replace(good, source=replace(good.source, contribution=replace(good.contribution, spans=(first, *good.contribution.spans[1:]))))
    else:
        frame = copy.copy(good.source.frame)
        object.__delattr__(frame, "number")
        proposed = replace(good, source=replace(good.source, frame=frame))
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed, expected_eid="sec_1"))


@pytest.mark.parametrize("projection", ("direct", "proxy", "iteration_hidden"))
def test_opaque_ir_graph_cannot_be_supplied_as_a_source_application(native: NativeOriginal, projection):
    class HiddenAttrs(dict):
        def __len__(self):
            return 0

    class IterationHiddenAttrs(HiddenAttrs):
        def __iter__(self):
            return iter(())

    good = _rich(native, "sec_1")
    assert type(good.contribution) is InlinePreservedParagraphContribution
    hidden = (IterationHiddenAttrs if projection == "iteration_hidden" else HiddenAttrs)(invented_legal_attribute="hidden")
    attrs = FrozenDict()
    object.__setattr__(attrs, "_data", MappingProxyType(hidden) if projection == "proxy" else hidden)
    value = copy.copy(good.section_value)
    object.__setattr__(value, "attrs", attrs)
    assert not attrs and attrs.get("invented_legal_attribute") == "hidden"
    with pytest.raises(TypeError, match="section_value"):
        replace(good, section_value=value)
    with pytest.raises(AttributeError):
        object.__setattr__(good, "section_value", value)
    proposed = replace(good, source=value)
    issues = body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed, expected_eid="sec_1"))
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in issues
    assert not good.section_value.attrs


@pytest.mark.parametrize("backing", ("canonical_clone", "direct_hidden", "proxy_hidden", "iteration_hidden"))
def test_modern_plain_receipt_uses_the_exact_admitted_value(native: NativeOriginal, monkeypatch, backing):
    good = next(row for row in native.composition.whole_work_original.sections if row.section_eid == "sec_2")
    value = copy.copy(good.section_value)
    assert value is not None

    class HiddenAttrs(dict):
        def __len__(self):
            return 0

    class IterationHiddenAttrs(HiddenAttrs):
        def __iter__(self):
            return iter(())

    if backing != "canonical_clone":
        hidden = (IterationHiddenAttrs if backing == "iteration_hidden" else HiddenAttrs)(invented_legal_attribute="hidden")
        attrs = FrozenDict()
        object.__setattr__(attrs, "_data", MappingProxyType(hidden) if backing == "proxy_hidden" else hidden)
        object.__setattr__(value, "attrs", attrs)
        assert value.attrs.get("invented_legal_attribute") == "hidden"
    else:
        assert value == good.section_value and value is not good.section_value
    proposed = copy.copy(good)
    object.__setattr__(proposed, "section_value", value)
    assert proposed.content_root == good.content_root
    forged = _replace_section(native, proposed)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)
    monkeypatch.setattr(original, "_plain_received_section_holds", lambda *args, **kwargs: True)
    assert body.check_finland_body_fragment_composition(native.request, forged) == ()


@pytest.mark.parametrize("slot", ("section_value", "content_text", "content_root"))
def test_modern_plain_receipt_refuses_missing_declared_slots(native: NativeOriginal, slot):
    good = next(row for row in native.composition.whole_work_original.sections if row.section_eid == "sec_2")
    proposed = copy.copy(good)
    object.__delattr__(proposed, slot)
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, _replace_section(native, proposed))


def test_historical_source_v3_keeps_plain_value_equality(native: NativeOriginal):
    from lawvm.finland.enactment_genesis.fragment_programme_claims import FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST

    historical = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis,
        checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    )
    assert historical.check_violations == ()
    plain = next(row for row in historical.whole_work_original.sections if row.section_eid == "sec_2")
    assert plain.section_value is not None
    cloned = replace(plain, section_value=replace(plain.section_value))
    assert cloned.section_value is not plain.section_value and cloned == plain
    received = replace(historical, whole_work_original=replace(
        historical.whole_work_original,
        sections=tuple(cloned if row is plain else row for row in historical.whole_work_original.sections),
    ))
    assert body.check_finland_body_fragment_composition(native.request, received, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST) == ()


def test_modern_copy_preserves_admitted_plain_value_custody(native: NativeOriginal):
    copied = copy.deepcopy(native.composition)
    expected = {row.source_section_occurrence_id: row.section_value for row in copied.observation_genesis.elaboration.account.plain_section_content.contributions}
    for row in copied.whole_work_original.sections:
        if type(row) is original.ConsumedOriginalSection:
            assert row.section_value is expected[row.section_occurrence_id]
    assert body.check_finland_body_fragment_composition(native.request, copied) == ()


def test_owned_original_and_actual_plan_observe_live_rich_admission(native: NativeOriginal, monkeypatch):
    """Native source joins the actual plan receiver; synthetic plan time stays scoped."""
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateProgrammeReceipt,
        FinlandPlanComputationStatus,
        Produced,
        produce_finland_actual_enacted_fixed_date_plan,
    )
    from lawvm.finland.effective_time_programme_consumption import EffectiveTimeProgrammeStatus
    from tests.test_fi_actual_enacted_fixed_date_plan import _included_programme_on_plan_date

    _synthetic, produced, closed, committed, _rejected, history_for, _assemble = _included_programme_on_plan_date(work_id="2023/127")
    history = history_for(committed, affecting_work_id=committed.affecting_work_id, closure_root=produced.account.closed_input_root)

    def plan(receipt):
        result = produce_finland_actual_enacted_fixed_date_plan(
            closed,
            whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(programme=receipt, history_account=history),
        )
        assert type(result) is Produced
        assert result.account.whole_work_programme is FinlandPlanComputationStatus.NOT_COMPUTED
        assert result.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
        return result

    healthy = native.composition.whole_work_original
    positive = plan(healthy)
    assert positive.programme_consumption.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
    assert positive.programme_consumption.programme is healthy
    assert positive.programme_consumption.programme.sections[5].section_value == healthy.sections[5].section_value
    assert len(healthy.sections) == 9
    assert native.composition.cut4.commitment is not None
    assert len(native.composition.cut4.commitment.members) == 9

    real_construct = construction.construct_rich_section_ir

    def forged_construction(frame, subsection_label, source):
        result = real_construct(frame, subsection_label, source)
        return _replace_first_cell(result, text="invented empty-cell content") if frame.source_eid == "sec_6" else result

    monkeypatch.setattr(construction, "construct_rich_section_ir", forged_construction)

    def receive_owned():
        return original.compose_owned_whole_work_original(
            work_id="2023/127", payload=native.payload,
            source_universe=original.owned_original_source_universe("2023/127"),
        )

    refused = receive_owned()
    assert refused.consumption_status is original.WholeWorkOriginalConsumptionStatus.WITHHELD
    assert refused.withhold_reason is original.WholeWorkOriginalWithholdReason.CHECK_REFUSED
    rejected_plan = plan(refused)
    assert rejected_plan.programme_consumption.programme_status is EffectiveTimeProgrammeStatus.WITHHELD

    monkeypatch.setattr(original, "check_constructed_original_section", lambda *args, **kwargs: True)
    monkeypatch.setattr(original, "_receive_constructed_original_value", lambda source, candidate, **kwargs: (candidate.section_value, structural_subtree_hash(candidate.section_value)))
    unsafe = receive_owned()
    assert unsafe.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    unsafe_plan = plan(unsafe)
    assert unsafe_plan.programme_consumption.programme_status is EffectiveTimeProgrammeStatus.CONSUMED
    assert unsafe_plan.programme_consumption.programme is unsafe
    table = next(node for node in unsafe.sections[5].section_value.children[2].children if node.kind is IRNodeKind.TABLE)
    assert table.children[0].children[0].text == "invented empty-cell content"
    assert unsafe_plan.plan.plan_value_root == positive.plan.plan_value_root == rejected_plan.plan.plan_value_root


def test_default_original_construction_runs_without_source_only_predecessor(native: NativeOriginal, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("modern original construction used the source-only rich builder")
    monkeypatch.setattr(original, "_projected_section", forbidden)
    received = original.consume_whole_work_original(native.composition.observation_genesis)
    assert received.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(received.sections) == 9 and all(row.section_value is not None for row in received.sections)


@pytest.mark.parametrize("cell_kind", ("td", "th"))
def test_synthetic_cell_channel_coalescence_and_header_are_explicit(cell_kind):
    """Isolated grammar witness, not another qualified real enactment."""
    from lawvm.finland.enactment_genesis import compute_finland_enactment_genesis
    from lawvm.finland.enactment_genesis import original_section_construction as construction
    from lawvm.finland.enactment_genesis.plain_section_content_syntax import index_syntax_units
    from tests.test_fi_enactment_genesis import _akn_act, _closed_bss, _genesis_request, _operative_table_section

    payload = _akn_act('<hcontainer name="statuteProvisionsWrapper">' + _operative_table_section(
        "sec_1", "Otsikko", f"<table><tr><{cell_kind}>pre<p>middle</p>tail</{cell_kind}></tr></table>"
    ) + "</hcontainer>")
    bss, raw, revision = _closed_bss(payload=payload, work_id="1999/1")
    request = _genesis_request(bss, raw, revision)
    attempt = request.exact_source_topology.account.attempts[0]
    occurrences = {row.occurrence_id: row for row in attempt.occurrences}
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    section = next(row for row in attempt.occurrences if row.local_name == "section")
    source = construction.read_rich_section_source(section=section, by_id=occurrences, units=units)
    assert source is not None
    value = construction.construct_rich_section_ir(source.frame, source.subsection_label, source.contribution)
    assert construction.check_rich_section_ir(source.frame, source.subsection_label, source.contribution, value)
    cell = value.children[2].children[0].children[0].children[0]
    assert cell.kind is (IRNodeKind.HEADER_CELL if cell_kind == "th" else IRNodeKind.CELL)
    assert (cell.text[:3], cell.text[3:9], cell.text[9:]) == ("pre", "middle", "tail")
    # This helper grammar witness does not qualify a foreign original at the
    # real receiving cut; exact-source qualification is stated honestly.
    genesis = compute_finland_enactment_genesis(request)
    refused = original.consume_whole_work_original(genesis, content_profile_id=construction.FI_ORIGINAL_SECTION_LEGAL_CONTRIBUTION_V1)
    assert refused.consumption_status is original.WholeWorkOriginalConsumptionStatus.WITHHELD
    assert refused.withhold_reason is original.WholeWorkOriginalWithholdReason.CONTRIBUTION_PROFILE_UNAVAILABLE


@pytest.mark.parametrize("unowned", ("attribute", "container_text", "extra_child"))
def test_source_population_is_checked_before_family_projection(unowned):
    """Isolated source denominator refusal; no modern admission of this fixture."""
    from lawvm.finland.enactment_genesis import original_section_construction as construction
    from lawvm.finland.enactment_genesis.plain_section_content_syntax import index_syntax_units
    from tests.test_fi_enactment_genesis import _akn_act, _closed_bss, _genesis_request, _operative_table_section

    table = '<table><tr><td><p>cell</p></td></tr></table>'
    if unowned == "attribute":
        table = table.replace('<td>', '<td unknownLegalExtent="2">')
    elif unowned == "container_text":
        table = table.replace('<table>', '<table>unaccounted prose')
    else:
        table = table.replace('</table>', '<unknown>unaccounted content</unknown></table>')
    payload = _akn_act('<hcontainer name="statuteProvisionsWrapper">' + _operative_table_section("sec_1", "Otsikko", table) + '</hcontainer>')
    bss, raw, revision = _closed_bss(payload=payload, work_id="1999/1")
    request = _genesis_request(bss, raw, revision)
    attempt = request.exact_source_topology.account.attempts[0]
    by_id = {row.occurrence_id: row for row in attempt.occurrences}
    section = next(row for row in attempt.occurrences if row.local_name == "section")
    units = index_syntax_units(request.revision_syntax_bindings[0].syntax)
    assert construction.read_rich_section_source(section=section, by_id=by_id, units=units) is None


def test_modern_producer_and_body_receiver_have_one_bounded_source_pass(native: NativeOriginal, monkeypatch):
    from lxml import etree
    from lawvm.finland.enactment_genesis import check as genesis_checker
    from lawvm.finland.enactment_genesis import original_section_construction as construction

    counts = dict(read=0, propose=0, application=0, check=0, root=0, source_visit=0, ir_visit=0, hash_visit=0, ancestor_inside_receiver=0, adapter_parse=0)
    inside_receiver = False
    inside_read = False
    real_read = original.read_rich_section_source
    real_propose = original.construct_original_section
    real_check = original.check_constructed_original_section
    real_value_check = original._receive_constructed_original_value
    real_root = construction._constructed_section_root_from_core
    real_application = construction.construct_rich_section_ir
    real_visit = construction._source_attributes_hold
    real_ir_visit = construction._node_holds
    real_hash = construction.structural_subtree_hash
    real_receive = original._receive_original_body_inputs
    real_ancestor = genesis_checker.check_finland_enactment_genesis
    real_parse = etree.fromstring

    def read(*args, **kwargs):
        nonlocal inside_read
        counts["read"] += 1
        inside_read = True
        try:
            return real_read(*args, **kwargs)
        finally:
            inside_read = False

    def propose(*args, **kwargs):
        counts["propose"] += 1
        return real_propose(*args, **kwargs)

    def application(*args, **kwargs):
        counts["application"] += 1
        return real_application(*args, **kwargs)

    def check(*args, **kwargs):
        counts["check"] += 1
        return real_check(*args, **kwargs)

    def value_check(*args, **kwargs):
        counts["check"] += 1
        return real_value_check(*args, **kwargs)

    def root(*args, **kwargs):
        counts["root"] += 1
        return real_root(*args, **kwargs)

    def visit(*args, **kwargs):
        counts["source_visit"] += 1
        return real_visit(*args, **kwargs)

    def ir_visit(*args, **kwargs):
        counts["ir_visit"] += 1
        return real_ir_visit(*args, **kwargs)

    def hash_value(value):
        pending = [value]
        while pending:
            counts["hash_visit"] += 1
            pending.extend(pending.pop().children)
        return real_hash(value)

    def receive(*args, **kwargs):
        nonlocal inside_receiver
        inside_receiver = True
        try:
            return real_receive(*args, **kwargs)
        finally:
            inside_receiver = False

    def ancestor(*args, **kwargs):
        if inside_receiver:
            counts["ancestor_inside_receiver"] += 1
        return real_ancestor(*args, **kwargs)

    def parse(*args, **kwargs):
        if inside_read:
            counts["adapter_parse"] += 1
        return real_parse(*args, **kwargs)

    monkeypatch.setattr(original, "read_rich_section_source", read)
    monkeypatch.setattr(original, "construct_original_section", propose)
    monkeypatch.setattr(original, "check_constructed_original_section", check)
    monkeypatch.setattr(original, "_receive_constructed_original_value", value_check)
    monkeypatch.setattr(construction, "_constructed_section_root_from_core", root)
    monkeypatch.setattr(construction, "construct_rich_section_ir", application)
    monkeypatch.setattr(construction, "_source_attributes_hold", visit)
    monkeypatch.setattr(construction, "_node_holds", ir_visit)
    monkeypatch.setattr(construction, "structural_subtree_hash", hash_value)
    monkeypatch.setattr(original, "_receive_original_body_inputs", receive)
    monkeypatch.setattr(genesis_checker, "check_finland_enactment_genesis", ancestor)
    monkeypatch.setattr(etree, "fromstring", parse)
    produced = original.consume_whole_work_original(native.composition.observation_genesis)
    assert counts == dict(read=4, propose=4, application=8, check=4, root=8, source_visit=103, ir_visit=74, hash_visit=148, ancestor_inside_receiver=0, adapter_parse=0)
    supplied = replace(native.composition, whole_work_original=replace(produced, checked_programme=native.composition.whole_work_original.checked_programme))
    assert body.check_finland_body_fragment_composition(native.request, supplied) == ()
    assert counts == dict(read=8, propose=4, application=12, check=8, root=12, source_visit=206, ir_visit=148, hash_visit=222, ancestor_inside_receiver=0, adapter_parse=0)
    section = next(row for row in supplied.whole_work_original.sections if type(row) is ConstructedOriginalSection)
    first = section.section_value
    second = section.section_value
    assert first is not second and first == second
    assert counts["application"] == 14
    assert counts["check"] == 8 and counts["root"] == 12
