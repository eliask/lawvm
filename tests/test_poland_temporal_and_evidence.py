import json

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.certificates import (
    PLCertificateDisposition,
    build_poland_replay_certificate,
)
from lawvm.poland.commencement import (
    PLCommencementKind,
    parse_poland_commencement_clause,
    resolve_publication_relative_date,
)
from lawvm.poland.temporal_evidence import (
    PLTemporalEvidenceDisposition,
    build_poland_temporal_evidence,
)
from lawvm.poland.temporal_lowering import (
    PLTemporalEffectLoweringDisposition,
    PLTemporalLoweringDisposition,
    lower_poland_commencement_event,
    lower_poland_temporal_effect_events,
)
from lawvm.poland.temporal_effects import parse_poland_temporal_effect
from lawvm.poland.compare import (
    PLCheckpointStructuralDisposition,
    PLComparisonDisposition,
    compare_poland_checkpoint,
    compare_poland_checkpoint_structural,
    compare_poland_checkpoint_structural_archive,
)
from lawvm.poland.structural_source import build_poland_structural_ir, parse_poland_structure_bytes
from lawvm.poland.replay import replay_poland_operations

def test_polish_fixed_and_relative_commencement_are_typed() -> None:
    fixed = parse_poland_commencement_clause("wchodzi w życie z dniem 1 stycznia 2025 r.")
    assert fixed.rule is not None
    assert fixed.rule.kind is PLCommencementKind.FIXED_DATE
    assert fixed.rule.fixed_date == "2025-01-01"

    relative = parse_poland_commencement_clause("wchodzi w życie po upływie 14 dni od dnia ogłoszenia")
    assert relative.rule is not None
    assert relative.rule.kind is PLCommencementKind.PUBLICATION_RELATIVE_DAYS
    assert resolve_publication_relative_date(relative.rule, "2025-01-01") == "2025-01-15"

    months = parse_poland_commencement_clause(
        "wchodzi w życie po upływie 1 miesiąca od dnia ogłoszenia"
    )
    assert months.rule is not None
    assert months.rule.kind is PLCommencementKind.PUBLICATION_RELATIVE_MONTHS
    assert resolve_publication_relative_date(months.rule, "2025-01-31") == "2025-02-28"


def test_unparsed_commencement_is_a_residual() -> None:
    result = parse_poland_commencement_clause("z chwilą spełnienia warunku zewnętrznego")
    assert result.rule is None
    assert result.residual is not None
    assert "z chwilą" in result.residual.source_text


def test_dates_without_lifecycle_context_are_not_commencement_facts() -> None:
    result = parse_poland_commencement_clause(
        "rozporządzenie z dnia 1 stycznia 2025 r. otrzymuje brzmienie"
    )
    assert result.rule is None
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.COMMENCEMENT.CONTEXT_MISSING"


def test_external_event_is_not_downgraded_to_publication_day() -> None:
    result = parse_poland_commencement_clause(
        "wchodzi w życie z dniem ogłoszenia komunikatu ministra"
    )
    assert result.rule is not None
    assert result.rule.kind is PLCommencementKind.EXTERNAL_EVENT


def test_poland_commencement_lowers_to_shared_temporal_event() -> None:
    fixed = parse_poland_commencement_clause("wchodzi w życie z dniem 1 stycznia 2025 r.")
    assert fixed.rule is not None
    lowered = lower_poland_commencement_event(
        fixed.rule,
        source_work_id="DU/2025/1",
        event_id="DU/2025/1:commencement",
        operation_id="DU/2025/1:op:1",
    )

    assert lowered.disposition is PLTemporalLoweringDisposition.LOWERED
    assert lowered.event is not None
    assert lowered.event.effective == "2025-01-01"
    assert lowered.event.activation_rule is not None
    assert lowered.event.activation_rule.effective_date == "2025-01-01"
    assert lowered.event.target_operation is not None
    assert lowered.to_jsonable()["replay_authorized"] is False


def test_publication_relative_temporal_lowering_requires_witnessed_date() -> None:
    relative = parse_poland_commencement_clause(
        "wchodzi w życie po upływie 1 miesiąca od dnia ogłoszenia"
    )
    assert relative.rule is not None
    pending = lower_poland_commencement_event(
        relative.rule,
        source_work_id="DU/2025/2",
        event_id="DU/2025/2:commencement",
    )
    assert pending.disposition is PLTemporalLoweringDisposition.RESIDUAL
    assert pending.residual is not None
    assert pending.residual.rule_id == "POLAND.TEMPORAL.LOWER.PUBLICATION_DATE_REQUIRED"

    resolved = lower_poland_commencement_event(
        relative.rule,
        source_work_id="DU/2025/2",
        event_id="DU/2025/2:commencement",
        publication_date="2025-01-31",
        group_id="DU/2025/2:group",
    )
    assert resolved.event is not None
    assert resolved.event.effective == "2025-02-28"


def test_external_commencement_lowers_to_pending_condition() -> None:
    external = parse_poland_commencement_clause(
        "wchodzi w życie z dniem ogłoszenia komunikatu ministra"
    )
    assert external.rule is not None
    lowered = lower_poland_commencement_event(
        external.rule,
        source_work_id="DU/2025/3",
        event_id="DU/2025/3:commencement",
    )

    assert lowered.event is not None
    assert lowered.event.effective == ""
    assert lowered.event.activation_rule is not None
    assert lowered.event.activation_rule.condition_ref == "komunikatu"


def test_advanced_temporal_effects_lower_with_explicit_operation_scope() -> None:
    retroactive = parse_poland_temporal_effect(
        "przepisy mają moc z mocą wsteczną od dnia 1 stycznia 2025 r."
    )
    assert retroactive.effect is not None
    lowered_retroactive = lower_poland_temporal_effect_events(
        retroactive.effect,
        source_work_id="DU/2025/4",
        event_id="DU/2025/4:retroactive",
        operation_id="DU/2025/4:op:1",
    )
    assert lowered_retroactive.disposition is PLTemporalEffectLoweringDisposition.LOWERED
    assert len(lowered_retroactive.events) == 1
    assert lowered_retroactive.events[0].kind == "commence"
    assert lowered_retroactive.events[0].effective == "2025-01-01"
    assert lowered_retroactive.events[0].target_operation is not None

    interval = parse_poland_temporal_effect(
        "przepis stosuje się w okresie od dnia 2025-01-01 do dnia 2025-12-31"
    )
    assert interval.effect is not None
    lowered_interval = lower_poland_temporal_effect_events(
        interval.effect,
        source_work_id="DU/2025/4",
        event_id="DU/2025/4:interval",
        group_id="DU/2025/4:group",
    )
    assert lowered_interval.disposition is PLTemporalEffectLoweringDisposition.LOWERED
    assert [event.kind for event in lowered_interval.events] == ["commence", "expire"]
    assert lowered_interval.events[1].expires == "2026-01-01"


def test_advanced_savings_effect_remains_typed_residual() -> None:
    savings = parse_poland_temporal_effect(
        "Do postępowań wszczętych przed dniem wejścia w życie ustawy stosuje się przepisy dotychczasowe."
    )
    assert savings.effect is not None
    lowered = lower_poland_temporal_effect_events(
        savings.effect,
        source_work_id="DU/2025/5",
        event_id="DU/2025/5:savings",
        operation_id="DU/2025/5:op:1",
    )
    assert lowered.disposition is PLTemporalEffectLoweringDisposition.RESIDUAL
    assert lowered.residual is not None
    assert lowered.residual.rule_id == (
        "POLAND.TEMPORAL_EFFECT.LOWER.SAVINGS_REQUIRES_TRANSITION_CARRIER"
    )


def test_temporal_evidence_keeps_metadata_as_non_authorizing_candidate() -> None:
    evidence = build_poland_temporal_evidence(
        "wchodzi w życie z dniem 1 stycznia 2025 r.",
        metadata_candidate_date="2025-02-01",
    )
    assert evidence.disposition is PLTemporalEvidenceDisposition.PROVED
    assert evidence.effective_date == "2025-01-01"
    assert evidence.metadata_candidate_date == "2025-02-01"
    assert evidence.findings[0].rule_id == "POLAND.TEMPORAL.METADATA_CANDIDATE_DISAGREES"
    assert evidence.to_jsonable()["replay_authorized"] is False


def test_temporal_evidence_external_event_remains_pending() -> None:
    evidence = build_poland_temporal_evidence(
        "wchodzi w życie z dniem ogłoszenia komunikatu ministra",
        metadata_candidate_date="2025-01-01",
    )
    assert evidence.disposition is PLTemporalEvidenceDisposition.PENDING
    assert evidence.effective_date == ""
    assert evidence.pending_condition == "komunikatu"


def test_checkpoint_comparison_does_not_repair_actual_state() -> None:
    actual = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="a"),))
    expected = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="b"),))
    comparison = compare_poland_checkpoint(
        actual,
        expected,
        checkpoint_id="DU/2025/1",
        legal_as_of="2025-01-01",
    )
    assert comparison.disposition is PLComparisonDisposition.DIVERGENCE
    assert actual.children[0].text == "a"
    assert comparison.replay_authorized is False


def test_structural_checkpoint_comparison_is_exact_and_one_way() -> None:
    structure = json.dumps(
        [
            {
                "id": "part_1",
                "type": "part",
                "children": [
                    {"id": "para_1", "type": "para", "name": "1", "children": []}
                ],
            }
        ]
    ).encode()
    actual_document = parse_poland_structure_bytes(
        structure,
        publication_id="DU/2025/6",
        structure_locator="pl://checkpoint/structure",
        html_bytes=b"<div id='para_1'>Actual</div>",
    )
    actual = build_poland_structural_ir(actual_document).root

    matched = compare_poland_checkpoint_structural(
        actual,
        checkpoint_id="DU/2025/7",
        legal_as_of="2025-06-01",
        publication_id="DU/2025/6",
        structure_locator="pl://checkpoint/structure",
        structure_bytes=structure,
        html_bytes=b"<div id='para_1'>Actual</div>",
    )
    assert matched.disposition is PLCheckpointStructuralDisposition.MATCH
    assert matched.comparison is not None
    assert matched.comparison.replay_authorized is False
    assert actual.children[0].children[0].text == "Actual"

    diverged = compare_poland_checkpoint_structural(
        actual,
        checkpoint_id="DU/2025/7",
        legal_as_of="2025-06-01",
        publication_id="DU/2025/6",
        structure_locator="pl://checkpoint/structure",
        structure_bytes=structure,
        html_bytes=b"<div id='para_1'>Checkpoint differs</div>",
    )
    assert diverged.disposition is PLCheckpointStructuralDisposition.DIVERGENCE
    assert diverged.comparison is not None
    assert diverged.comparison.differing_paths

    ambiguous = compare_poland_checkpoint_structural(
        actual, checkpoint_id="DU/2025/7", legal_as_of="2025-06-01", publication_id="DU/2025/6",
        structure_locator="pl://checkpoint/structure", structure_bytes=structure,
        html_bytes=b"<div id='para_1'>Actual</div><div id='para_1'>Another version</div>",
    )
    assert ambiguous.disposition is PLCheckpointStructuralDisposition.RESIDUAL
    assert ambiguous.comparison is None and ambiguous.residual is not None
    assert ambiguous.residual.rule_id == "POLAND.HTML.AMBIGUOUS_STRUCTURAL_UNIT"
    assert ambiguous.source_digest == actual_document.source_digest
    assert len(ambiguous.findings) == 1

    for wrapped in (
        b"<template><div id='para_1'>Actual</div></template>",
        b"<div id='para_1'><template>Actual</template></div>",
        b"<div id='para_1'><select><option>Actual</option></select></div>",
        b"<div id='para_1'><h3>Actual</h3></div>",
        b"<div id='para_1'><span>Actual</span><div class='part'><h3>Only in the table</h3></div></div>",
    ):
        outside = compare_poland_checkpoint_structural(
            actual, checkpoint_id="DU/2025/7", legal_as_of="2025-06-01", publication_id="DU/2025/6",
            structure_locator="pl://checkpoint/structure",
            structure_bytes=structure.replace(b'"name": "1"', b'"name": "1", "title": "Only in the table"'),
            html_bytes=wrapped,
        )
        assert outside.disposition is PLCheckpointStructuralDisposition.RESIDUAL
        assert outside.comparison is None and outside.residual is not None
        assert outside.residual.rule_id == "POLAND.HTML.STRUCTURAL_UNIT_OUTSIDE_BODY"
        assert "Actual" in outside.residual.snippet


def test_structural_checkpoint_archive_adapter_conserves_missing_source() -> None:
    class Archive:
        def __init__(self, payloads: dict[str, bytes]) -> None:
            self.payloads = payloads

        def get(self, locator: str) -> bytes | None:
            return self.payloads.get(locator)

    actual = IRNode(kind=IRNodeKind.BODY)
    result = compare_poland_checkpoint_structural_archive(
        actual,
        Archive({}),
        checkpoint_id="DU/2025/8",
        legal_as_of="2025-07-01",
        publication_id="DU/2025/8",
        structure_locator="pl://checkpoint/missing-structure",
    )
    assert result.disposition is PLCheckpointStructuralDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.CHECKPOINT.STRUCTURE_BYTES_MISSING"
    assert result.legal_as_of == "2025-07-01"


def test_structural_checkpoint_farchive_adapter_reads_explicit_manifestation(tmp_path) -> None:
    from farchive import Farchive

    structure_locator = "pl://checkpoint/DU/2025/9/struct"
    structure = json.dumps(
        [{"id": "para_1", "type": "para", "name": "1", "children": []}]
    ).encode()
    archive_path = tmp_path / "checkpoint.farchive"
    with Farchive(archive_path) as archive:
        archive.store(structure_locator, structure, metadata={"replay_authorized": "false"})
    actual = build_poland_structural_ir(
        parse_poland_structure_bytes(
            structure,
            publication_id="DU/2025/9",
            structure_locator=structure_locator,
        )
    ).root

    from lawvm.poland.compare import compare_poland_checkpoint_structural_farchive

    result = compare_poland_checkpoint_structural_farchive(
        actual,
        archive_path,
        checkpoint_id="DU/2025/9",
        legal_as_of="2025-08-01",
        publication_id="DU/2025/9",
        structure_locator=structure_locator,
    )
    assert result.disposition is PLCheckpointStructuralDisposition.MATCH


def test_replay_certificate_keeps_residual_count() -> None:
    state = IRNode(kind=IRNodeKind.BODY)
    replay = replay_poland_operations(state, [])
    certificate = build_poland_replay_certificate(
        replay,
        source_work_id="DU/2025/1",
        target_work_id="DU/2000/2",
    )
    assert certificate.disposition is PLCertificateDisposition.CANDIDATE
    assert certificate.residual_count == 0
    assert certificate.replay_authorized is False
