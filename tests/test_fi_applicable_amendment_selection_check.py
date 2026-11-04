"""Checked-selector witnesses for ApplicableAmendmentSelection.

Positive: the real production selection re-derives cleanly and the live
``resolve_applicable_amendment_records`` consumer passes it through.
Hostile: forged selections disagree with named codes, and a forged producer
output is refused at the live consumer boundary.
"""

from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.filter_result import RejectedItem
from lawvm.finland import amendment_selection
from lawvm.finland.amendment_selection import (
    ApplicableAmendmentSelection,
    ApplicableAmendmentSelectionCheckAgreement,
    ApplicableAmendmentSelectionCheckDisagreement,
    ApplicableAmendmentSelectionCheckRefusal,
    AmendmentSelectionCandidate,
    check_finland_applicable_amendment_selection,
    resolve_applicable_amendment_records,
    select_applicable_amendments,
)

_PARENT = "2023/127"
_MODE = "legal_pit"


def _real_selection() -> ApplicableAmendmentSelection:
    return select_applicable_amendments(_PARENT, _MODE)


def test_real_production_selection_agrees() -> None:
    outcome = check_finland_applicable_amendment_selection(
        _real_selection(), parent_id=_PARENT, mode=_MODE
    )
    assert type(outcome) is ApplicableAmendmentSelectionCheckAgreement
    assert outcome.accepted_count + outcome.rejected_count >= 1
    assert outcome.check_root


def test_live_consumer_passes_real_selection() -> None:
    resolution = resolve_applicable_amendment_records(_PARENT, _MODE)
    assert isinstance(resolution.records, list)


def _check(selection: ApplicableAmendmentSelection) -> tuple[str, ...]:
    outcome = check_finland_applicable_amendment_selection(
        selection, parent_id=_PARENT, mode=_MODE
    )
    assert type(outcome) is ApplicableAmendmentSelectionCheckDisagreement
    return outcome.codes


def test_dropped_duplicate_and_invented_records_disagree() -> None:
    selection = _real_selection()
    assert selection.records, "fixture requires a nonempty accepted lane"

    dropped = replace(selection, records=selection.records[:-1])
    assert "accepted_set_mismatch" in _check(dropped)

    duplicated = replace(
        selection, records=selection.records + (selection.records[-1],)
    )
    assert "duplicate_record" in _check(duplicated)

    invented = dict(selection.records[0])
    invented["statute_id"] = "9999/999"
    forged = replace(selection, records=selection.records + (invented,))
    codes = _check(forged)
    assert "accepted_set_mismatch" in codes
    assert "invented_record" in codes


def test_wrong_cutoff_ordering_and_scope_disagree() -> None:
    import datetime as dt

    selection = _real_selection()

    wrong_cutoff = replace(
        selection,
        cutoff_date=(selection.cutoff_date or dt.date(2000, 1, 1))
        + dt.timedelta(days=1),
    )
    assert "cutoff_mismatch" in _check(wrong_cutoff)

    if len(selection.records) > 1:
        reordered = replace(
            selection,
            records=(selection.records[-1],) + selection.records[:-1],
        )
        assert "ordering_mismatch" in _check(reordered)

    forged_out = selection.out_of_scope + (
        RejectedItem(
            item=AmendmentSelectionCandidate(
                amendment_id="9999/999",
                effective_date=None,
                effective_date_step="",
                issue_date=None,
                title="forged",
            ),
            reason="forged",
            reason_code="fi_amendment_selection_out_of_scope",
            blocking=False,
        ),
    )
    out_forged = replace(selection, out_of_scope=forged_out)
    codes = _check(out_forged)
    assert "rejected_set_mismatch" in codes
    assert "invented_out_of_scope" in codes


def _real_candidate() -> AmendmentSelectionCandidate:
    from lawvm.finland.amendment_selection import (
        _get_corpus_store,
        _read_amendment_candidates,
    )

    candidates, _ = _read_amendment_candidates(
        _PARENT, _get_corpus_store(), apply_source_corrections=True
    )
    assert candidates, "fixture requires a nonempty candidate population"
    return candidates[0]


def test_forged_rejected_lane_fields_disagree_full_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review CS-REJECTED-01: same id/reason_code, forged reason/blocking/item.

    The residuals_out ledger projects reason, blocking, and the item's
    correction evidence — every field is now re-derived, so each forgery
    disagrees and the live consumer refuses.
    """
    real = _real_candidate()
    base = _real_selection()

    tampered_item = replace(real, title="FORGED TITLE")
    for item, blocking, reason, expected_code in (
        (tampered_item, False, "amendment candidate is later than the selected cutoff / oracle version boundary, so it is out of scope for this replay plan", "rejected_item_mismatch"),
        (real, True, "amendment candidate is later than the selected cutoff / oracle version boundary, so it is out of scope for this replay plan", "rejected_blocking_mismatch"),
        (real, False, "invented reason text", "rejected_reason_mismatch"),
    ):
        forged = replace(
            base,
            out_of_scope=(
                RejectedItem(
                    item=item,
                    reason=reason,
                    reason_code="fi_amendment_selection_out_of_scope",
                    blocking=blocking,
                ),
            ),
        )
        codes = _check(forged)
        assert expected_code in codes, (expected_code, codes)
        monkeypatch.setattr(
            amendment_selection,
            "select_applicable_amendments",
            lambda *a, _f=forged, **k: _f,
        )
        with pytest.raises(ApplicableAmendmentSelectionCheckRefusal):
            resolve_applicable_amendment_records(_PARENT, _MODE)


def test_hostile_producer_output_refused_at_live_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forged = replace(
        _real_selection(),
        records=(),
    )
    monkeypatch.setattr(
        amendment_selection, "select_applicable_amendments", lambda *a, **k: forged
    )
    with pytest.raises(ApplicableAmendmentSelectionCheckRefusal):
        resolve_applicable_amendment_records(_PARENT, _MODE)


def test_wrong_type_rejected() -> None:
    with pytest.raises(TypeError):
        check_finland_applicable_amendment_selection(
            cast(ApplicableAmendmentSelection, object()),
            parent_id=_PARENT,
            mode=_MODE,
        )
