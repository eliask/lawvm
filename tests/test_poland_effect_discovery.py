from __future__ import annotations

import json
from pathlib import Path

from lawvm.core.ir import LegalAddress
from lawvm.poland.constitutional_effects import (
    PLConstitutionalEffectDisposition,
    PLConstitutionalEffectKind,
    discover_poland_constitutional_relations,
    parse_poland_constitutional_effect,
)
from lawvm.poland.constitutional_lowering import (
    PLConstitutionalLoweringDisposition,
    PLConstitutionalResolutionWitness,
    lower_poland_constitutional_effect_event,
)
from lawvm.poland.corrections import discover_poland_source_corrections
from lawvm.poland.sources import PolandActMetadata, parse_poland_act_metadata_bytes


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def _metadata(*, act_type: str, references: dict[str, object]) -> PolandActMetadata:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["type"] = act_type
    payload["references"] = references
    return parse_poland_act_metadata_bytes(json.dumps(payload).encode("utf-8"))


def test_correction_discovery_requires_typed_target_relation() -> None:
    candidate = _metadata(
        act_type="Sprostowanie",
        references={"Sprostowania": [{"id": "DU/2000/718", "art": "art. 2"}]},
    )
    report = discover_poland_source_corrections((candidate,))

    assert len(report.candidates) == 1
    assert report.candidates[0].target_publication_id == "DU/2000/718"
    assert report.to_jsonable()["replay_authorized"] is False

    unresolved = discover_poland_source_corrections(
        (_metadata(act_type="Sprostowanie", references={}),)
    )
    assert unresolved.residuals[0].rule_id == "POLAND.CORRECTION.TARGET_UNRESOLVED"


def test_constitutional_relation_is_discovery_not_effect_authority() -> None:
    metadata = _metadata(
        act_type="Ustawa",
        references={"Orzeczenie TK": [{"id": "TK/2024/1", "date": "2024-02-01"}]},
    )
    report = discover_poland_constitutional_relations((metadata,))

    assert report.relation_count == 1
    assert report.candidates[0].judgment_id == "TK/2024/1"
    assert report.to_jsonable()["replay_authorized"] is False


def test_constitutional_effect_parser_keeps_dated_loss_of_force_evidence() -> None:
    result = parse_poland_constitutional_effect(
        judgment_id="TK/2024/1",
        publication_id="DU/2024/100",
        target_work_id="DU/2000/718",
        source_text="Trybunał orzekł, że przepis traci moc obowiązującą z dniem 1 stycznia 2025 r.",
    )

    assert result.disposition is PLConstitutionalEffectDisposition.PROVED
    assert result.effect is not None
    assert result.effect.decision_kind is PLConstitutionalEffectKind.LOSS_OF_FORCE
    assert result.effect.loss_of_force_date == "2025-01-01"
    assert result.effect.replay_authorized is False


def test_constitutional_effect_parser_keeps_delayed_loss_pending() -> None:
    result = parse_poland_constitutional_effect(
        judgment_id="TK/2024/2",
        publication_id="DU/2024/101",
        target_work_id="DU/2000/718",
        source_text="Utratę mocy odracza się o 6 miesięcy.",
    )

    assert result.disposition is PLConstitutionalEffectDisposition.PENDING
    assert result.effect is not None
    assert result.effect.decision_kind is PLConstitutionalEffectKind.DELAYED_LOSS_OF_FORCE
    assert result.effect.loss_of_force_date == ""


def test_constitutional_effect_parser_does_not_promote_unrelated_dates() -> None:
    result = parse_poland_constitutional_effect(
        judgment_id="TK/2024/3",
        publication_id="DU/2024/102",
        target_work_id="DU/2000/718",
        source_text="Wyrok wydano 1 stycznia 2025 r.",
    )

    assert result.disposition is PLConstitutionalEffectDisposition.RESIDUAL
    assert result.residual is not None
    assert result.residual.rule_id == "POLAND.CONSTITUTIONAL.EFFECT_MARKER_MISSING"


def test_dated_constitutional_effect_lowers_only_with_explicit_scope() -> None:
    parsed = parse_poland_constitutional_effect(
        judgment_id="TK/2024/4",
        publication_id="DU/2024/103",
        target_work_id="DU/2000/718",
        source_text="Trybunał orzekł, że przepis traci moc obowiązującą z dniem 1 stycznia 2025 r.",
    )
    assert parsed.effect is not None
    address = LegalAddress(path=(("section", "5"),))
    lowered = lower_poland_constitutional_effect_event(
        parsed.effect,
        event_id="TK/2024/4:loss",
        exact_addresses=(address,),
    )

    assert lowered.disposition is PLConstitutionalLoweringDisposition.LOWERED
    assert lowered.event is not None
    assert lowered.event.kind == "expire"
    assert lowered.event.expires == "2025-01-01"
    assert lowered.event.scope.target_statute == "DU/2000/718"
    assert lowered.to_jsonable()["replay_authorized"] is False

    unscoped = lower_poland_constitutional_effect_event(
        parsed.effect,
        event_id="TK/2024/4:loss-unscoped",
    )
    assert unscoped.disposition is PLConstitutionalLoweringDisposition.RESIDUAL
    assert unscoped.residual is not None
    assert unscoped.residual.rule_id == "POLAND.CONSTITUTIONAL.LOWER.EXPLICIT_SCOPE_REQUIRED"


def test_delayed_constitutional_effect_stays_pending_in_lowering() -> None:
    parsed = parse_poland_constitutional_effect(
        judgment_id="TK/2024/5",
        publication_id="DU/2024/104",
        target_work_id="DU/2000/718",
        source_text="Utratę mocy odracza się o 6 miesięcy.",
    )
    assert parsed.effect is not None
    lowered = lower_poland_constitutional_effect_event(
        parsed.effect,
        event_id="TK/2024/5:loss",
        operation_id="DU/2024/104:op:1",
    )
    assert lowered.disposition is PLConstitutionalLoweringDisposition.RESIDUAL
    assert lowered.residual is not None
    assert lowered.residual.rule_id == "POLAND.CONSTITUTIONAL.LOWER.DELAYED_OR_PENDING"


def test_delayed_constitutional_effect_lowers_only_with_matching_resolution_witness() -> None:
    parsed = parse_poland_constitutional_effect(
        judgment_id="TK/2024/6",
        publication_id="DU/2024/105",
        target_work_id="DU/2000/718",
        source_text="Utratę mocy odracza się o 6 miesięcy.",
    )
    assert parsed.effect is not None
    witness = PLConstitutionalResolutionWitness(
        judgment_id="TK/2024/6",
        loss_of_force_date="2025-06-01",
        authority_locator="https://ppiop.rcl.gov.pl/tk/TK/2024/6/resolution",
        witness_sha256="a" * 64,
        witness_text="Resolution records the authoritative loss-of-force date.",
    )
    lowered = lower_poland_constitutional_effect_event(
        parsed.effect,
        event_id="TK/2024/6:loss",
        operation_id="DU/2024/105:op:1",
        resolution_witness=witness,
    )
    assert lowered.disposition is PLConstitutionalLoweringDisposition.LOWERED
    assert lowered.event is not None
    assert lowered.event.expires == "2025-06-01"
    assert lowered.resolution_witness == witness
    assert lowered.to_jsonable()["replay_authorized"] is False

    mismatch = PLConstitutionalResolutionWitness(
        judgment_id="TK/2024/other",
        loss_of_force_date="2025-06-01",
        authority_locator="https://ppiop.rcl.gov.pl/tk/TK/2024/other/resolution",
        witness_sha256="b" * 64,
        witness_text="Wrong judgment witness.",
    )
    rejected = lower_poland_constitutional_effect_event(
        parsed.effect,
        event_id="TK/2024/6:loss-mismatch",
        operation_id="DU/2024/105:op:1",
        resolution_witness=mismatch,
    )
    assert rejected.disposition is PLConstitutionalLoweringDisposition.RESIDUAL
    assert rejected.residual is not None
    assert rejected.residual.rule_id == "POLAND.CONSTITUTIONAL.LOWER.RESOLUTION_ID_MISMATCH"
