import json

import pytest
from datetime import UTC, datetime

from lawvm.core.pipeline_capture import (
    PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID,
    AmendmentCapture,
    CaptureStore,
)

_TEST_FIXED_NOW = datetime(2026, 8, 20, 14, 30, 45, 123456, tzinfo=UTC)
def _test_fixed_clock():
    return _TEST_FIXED_NOW


def _insert_raw_row(
    store: CaptureStore,
    *,
    statute_id: str = "1958/370",
    amendment_id: str = "2017/794",
    payload: object,
) -> None:
    store._conn.execute(
        "INSERT OR REPLACE INTO pipeline_captures VALUES (?, ?, ?, ?)",
        (statute_id, amendment_id, json.dumps(payload), "test"),
    )
    store._conn.commit()


def test_capture_store_load_orders_amendments_numerically(tmp_path) -> None:
    db_path = tmp_path / "pipeline_gold.db"
    store = CaptureStore(str(db_path), clock=_test_fixed_clock)
    store.save_batch([
        AmendmentCapture(statute_id="1958/370", amendment_id="2017/1000"),
        AmendmentCapture(statute_id="1958/370", amendment_id="2017/794"),
        AmendmentCapture(statute_id="1958/370", amendment_id="2016/12"),
    ])

    loaded = store.load("1958/370")

    assert [capture.amendment_id for capture in loaded] == [
        "2016/12",
        "2017/794",
        "2017/1000",
    ]


@pytest.mark.parametrize("payload", [[], "not-an-object", None])
def test_capture_store_rejects_non_mapping_json_rows(tmp_path, payload) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_test_fixed_clock)
    _insert_raw_row(store, payload=payload)

    with pytest.raises(TypeError, match=PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID):
        store.load("1958/370")


def test_capture_store_rejects_unknown_fields_instead_of_filtering(tmp_path) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_test_fixed_clock)
    _insert_raw_row(
        store,
        payload={
            "statute_id": "1958/370",
            "amendment_id": "2017/794",
            "unknown_future_field": "must-not-disappear",
        },
    )

    with pytest.raises(ValueError, match=PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID):
        store.load_amendment("1958/370", "2017/794")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("citation_match", "true"),
        ("peg_ops", {"action": "replace"}),
        ("body_section_labels", [1]),
        ("body_has_omissions", {"1": "false"}),
    ],
)
def test_capture_store_rejects_malformed_typed_fields(
    tmp_path, field: str, value: object
) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_test_fixed_clock)
    _insert_raw_row(
        store,
        payload={
            "statute_id": "1958/370",
            "amendment_id": "2017/794",
            field: value,
        },
    )

    with pytest.raises(TypeError, match=PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID):
        store.load("1958/370")


def test_capture_store_accepts_minimal_canonical_json_row(tmp_path) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_test_fixed_clock)
    _insert_raw_row(
        store,
        payload={"statute_id": "1958/370", "amendment_id": "2017/794"},
    )

    loaded = store.load("1958/370")

    assert len(loaded) == 1
    assert loaded[0].preamble_raw == ""
    assert loaded[0].citation_match is True


def test_capture_store_stats_has_fixed_counter_shape(tmp_path) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_test_fixed_clock)
    store.save_batch(
        [
            AmendmentCapture(statute_id="1958/370", amendment_id="2017/794"),
            AmendmentCapture(statute_id="1958/370", amendment_id="2017/1000"),
            AmendmentCapture(statute_id="1734/3", amendment_id="1929/237"),
        ]
    )

    stats = store.stats()

    assert stats == {"total_amendments": 3, "statutes": 2}
    assert set(stats) == {"total_amendments", "statutes"}
    assert all(type(value) is int for value in stats.values())


_FIXED_NOW = datetime(2026, 8, 20, 14, 30, 45, 123456, tzinfo=UTC)


def _fixed_clock() -> datetime:
    return _FIXED_NOW


def test_capture_store_saved_at_uses_injected_clock(tmp_path) -> None:
    store = CaptureStore(str(tmp_path / "pipeline_gold.db"), clock=_fixed_clock)
    store.save(AmendmentCapture(statute_id="1958/370", amendment_id="2017/794"))

    row = store._conn.execute(
        "SELECT captured_at FROM pipeline_captures WHERE statute_id = ? AND amendment_id = ?",
        ("1958/370", "2017/794"),
    ).fetchone()

    assert row is not None
    assert row[0] == _FIXED_NOW.isoformat(timespec="microseconds")
