from __future__ import annotations

from lawvm.core.temporal import TemporalEventBindingMode
from tests.corpus_pin_helpers import replay_xml_for_test


def test_1987_320_2000_722_qualified_commencement_is_typed_in_real_replay() -> None:
    """A historical qualified law-wide subject supplies the typed PIT date."""

    replay = replay_xml_for_test("1987/320", mode="legal_pit", quiet=True)
    events = tuple(
        event
        for event in replay.products.temporal_events
        if event.source is not None and event.source.statute_id == "2000/722"
    )

    assert len(events) == 1
    event = events[0]
    assert event.event_id == "fi-temporal:finland-johto:2000/722:commence"
    assert event.kind == "commence"
    assert event.effective == "2001-01-01"
    assert event.binding_mode is TemporalEventBindingMode.OPERATION_GROUP
    assert event.source is not None
    assert event.source.effective == "2001-01-01"
    assert event.source.raw_text == (
        "Tämä eduskunnan päätös tulee voimaan 1 päivänä tammikuuta 2001."
    )
    assert event.activation_rule is not None
    assert event.activation_rule.kind == "fixed_date"
    assert event.activation_rule.effective_date == "2001-01-01"
