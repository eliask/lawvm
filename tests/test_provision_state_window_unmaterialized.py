"""Temporary-twin window scheduler and fallback guard.

Finnish twin laws can insert the same section twice: a permanent law with a
deferred commencement and a temporary gap-filler for the interim window. Stage 0
classified the apply observation as ``TEMPORAL.WINDOW_UNMATERIALIZED`` and
blocked in-window reads. Stage 1 keeps that as the fallback when proof is
missing, but materializes a temporary ``ProvisionVersion`` when the compiled op,
window bounds, and deferred occupant agree exactly.
"""

from dataclasses import dataclass, replace

import pytest
from typing import Any, cast

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal_scheduler import materialize_temporal_write_windows
from lawvm.finland.process_temporal_postprocessing import (
    _temporal_occupancy_reconciliation_findings,
)
from lawvm.core.ir import LegalOperation
from lawvm.tools.provision_state import build_provision_state_response
from lawvm.tools.timeline_integrity import (
    WINDOW_UNMATERIALIZED_CODE,
    TimelineBreak,
    attach_effective_dates,
    break_governs_as_of,
    timeline_breaks_from_findings,
)


_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]

def _timeline() -> dict[LegalAddress, ProvisionTimeline]:
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="A provision duty.")
    version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2019-12-01",
        content=content,
        source=OperationSource(
            statute_id="2019/1",
            title="Amending Act",
            enacted="2019-12-01",
            effective="2020-01-01",
            raw_text="Section 1 is replaced with a new duty.",
        ),
        content_hash=irnode_content_hash(content),
    )
    return {address: ProvisionTimeline(address=address, versions=[version])}


def _timeline_with_deferred_occupant() -> dict[LegalAddress, ProvisionTimeline]:
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Permanent provision duty.")
    version = ProvisionVersion(
        effective="2021-07-01",
        enacted="2020-12-01",
        content=content,
        source=OperationSource(
            statute_id="2020/901",
            title="Permanent Amending Act",
            enacted="2020-12-01",
            effective="2021-07-01",
            raw_text="Section 1 is inserted permanently.",
        ),
        content_hash=irnode_content_hash(content),
    )
    return {address: ProvisionTimeline(address=address, versions=[version])}


def _temporary_window_op() -> LegalOperation:
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Temporary provision duty.")
    return LegalOperation(
        op_id="op_0",
        sequence=12,
        action=StructuralAction.INSERT,
        target=address,
        payload=content,
        source=OperationSource(
            statute_id="2020/900",
            title="Temporary Amending Act",
            enacted="2020-12-01",
            effective="2021-01-01",
            expires="2021-07-01",
            raw_text="Section 1 is temporarily inserted.",
        ),
    )


def _permanent_occupant_op(
    *,
    source_statute: str = "2020/901",
    effective: str = "2021-01-01",
) -> LegalOperation:
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="Permanent provision duty.")
    return LegalOperation(
        op_id="op_perm",
        sequence=11,
        action=StructuralAction.INSERT,
        target=address,
        payload=content,
        source=OperationSource(
            statute_id=source_statute,
            title="Permanent Amending Act",
            enacted="2020-12-01",
            effective=effective,
            raw_text="Section 1 is inserted permanently.",
        ),
    )


def _disjoint_finding(
    *,
    target_label: str = "1",
    incoming_effective: str = "2021-01-01",
    incoming_expires: str = "2021-07-01",
    source_statute: str = "2020/900",
    target_chapter: str = "1",
    occupant_effective: str = "2021-07-01",
    occupant_source_statute: str = "2020/901",
    reconciles: bool = False,
) -> Finding:
    detail = {
        "ctx_label": f"[{source_statute}] INSERT {target_label} §",
        "op_id": "op_0",
        "legacy_action": "INSERT",
        "target_label": target_label,
        "target_chapter": target_chapter,
        "incoming_effective": incoming_effective,
        "incoming_expires": incoming_expires,
        "occupant_effective": occupant_effective,
        "occupant_source_statute": occupant_source_statute,
        "rule_id": "temporally_disjoint_twin_insert",
    }
    if reconciles:
        detail["reconciles_finding"] = "APPLY.OCCUPANCY_POLICY_VIOLATION"
    return Finding(
        kind="APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT",
        role="observation",
        stage="apply",
        source_statute=source_statute,
        detail=detail,
        blocking=False,
    )


def _occupancy_violation_finding(
    *,
    target_label: str = "1",
    source_statute: str = "2020/900",
) -> Finding:
    return Finding(
        kind="APPLY.OCCUPANCY_POLICY_VIOLATION",
        role="observation",
        stage="apply",
        source_statute=source_statute,
        detail={
            "ctx_label": f"[{source_statute}] INSERT 1 luku {target_label} §",
            "op_id": "op_0",
            "legacy_action": "INSERT",
            "target_label": target_label,
            "target_chapter": "1",
            "current_occupancy": "substantive",
            "allowed_from": ("absent", "scaffold", "tombstone"),
            "primary_expected_from": ("absent",),
            "strict_disposition": "record",
        },
        blocking=False,
    )


def _window_break() -> TimelineBreak:
    (item,) = timeline_breaks_from_findings([_disjoint_finding()])
    return item


# --- classifier ------------------------------------------------------------


def test_disjoint_insert_is_classified_window_scoped_and_self_evidencing() -> None:
    breaks = timeline_breaks_from_findings([_disjoint_finding()])
    assert len(breaks) == 1
    item = breaks[0]
    assert item.scope == "window"
    assert item.diagnostic_code == WINDOW_UNMATERIALIZED_CODE
    # The temporary act whose window is unmaterialized.
    assert item.amendment_id == "2020/900"
    assert item.target_section == "1"
    assert item.window_start == "2021-01-01"
    assert item.window_end == "2021-07-01"
    assert item.occupant_source_statute == "2020/901"
    assert item.occupant_effective == "2021-07-01"
    assert item.rule_id == "temporally_disjoint_twin_insert"
    # Wire form carries the full window so a consumer needs no source access.
    wire = item.to_wire()
    assert wire["window"] == {
        "start": "2021-01-01",
        "end": "2021-07-01",
        "bounds": "start_inclusive_end_exclusive",
        "source_statute": "2020/900",
        "occupant_source_statute": "2020/901",
        "occupant_effective": "2021-07-01",
        "rule_id": "temporally_disjoint_twin_insert",
    }


def test_window_break_governs_only_inside_half_open_interval() -> None:
    item = _window_break()
    assert break_governs_as_of(item, "2020-12-31") is False  # day before
    assert break_governs_as_of(item, "2021-01-01") is True  # start (inclusive)
    assert break_governs_as_of(item, "2021-03-15") is True  # interior
    assert break_governs_as_of(item, "2021-06-30") is True  # last in-force day
    assert break_governs_as_of(item, "2021-07-01") is False  # exclusive cutoff = twin commencement


def test_window_break_with_missing_bound_is_conservatively_governing() -> None:
    (item,) = timeline_breaks_from_findings(
        [_disjoint_finding(incoming_expires="")]
    )
    assert break_governs_as_of(item, "2099-01-01") is True


def test_attach_effective_dates_preserves_window_start() -> None:
    breaks = attach_effective_dates(
        timeline_breaks_from_findings([_disjoint_finding()]),
        [{"statute_id": "2020/900", "effective_date": "9999-12-31"}],
    )
    # The window start is already seeded as effective; lineage must not stomp it.
    assert breaks[0].effective == "2021-01-01"


def test_reconciled_window_finding_consumes_matching_occupancy_break() -> None:
    breaks = timeline_breaks_from_findings(
        [
            _occupancy_violation_finding(),
            _disjoint_finding(target_chapter="1", reconciles=True),
        ]
    )
    assert [item.scope for item in breaks] == ["window"]
    assert breaks[0].diagnostic_code == WINDOW_UNMATERIALIZED_CODE


def test_post_temporal_reconciliation_emits_bounded_window_observation() -> None:
    findings = [_occupancy_violation_finding()]
    notes = _temporal_occupancy_reconciliation_findings(
        [_permanent_occupant_op(), _temporary_window_op()],
        findings,
        amendment_id="2020/900",
    )
    assert len(notes) == 1
    assert notes[0].kind == "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
    assert notes[0].detail["target_label"] == "1"
    assert notes[0].detail["incoming_effective"] == "2021-01-01"
    assert notes[0].detail["incoming_expires"] == "2021-07-01"
    assert notes[0].detail["occupant_source_statute"] == "2020/901"
    assert notes[0].detail["rule_id"] == "temporally_bounded_overlay_insert"
    assert notes[0].detail["reconciles_finding"] == "APPLY.OCCUPANCY_POLICY_VIOLATION"


@pytest.mark.parametrize("qualifier", ["ordinal", "root", "part", "subsection"])
def test_prior_occupant_on_a_different_address_cannot_prove_a_window(qualifier: str) -> None:
    prior = _permanent_occupant_op()
    address = prior.target
    if qualifier == "ordinal":
        address = replace(address, ordinals=((1, 2),))
    elif qualifier == "root":
        address = replace(address, root="supplements")
    elif qualifier == "part":
        address = LegalAddress(path=(("part", "I"), *address.path))
    else:
        address = LegalAddress(path=(*address.path, ("subsection", "1")))
    qualified = replace(prior, target=address)
    assert _temporal_occupancy_reconciliation_findings(
        [qualified, _temporary_window_op()], [_occupancy_violation_finding()], amendment_id="2020/900",
    ) == ()
    assert _temporal_occupancy_reconciliation_findings(
        [qualified, replace(_temporary_window_op(), target=address)],
        [_occupancy_violation_finding()], amendment_id="2020/900",
    ) == ()


def test_window_reconciles_only_the_observed_operation() -> None:
    observed = _occupancy_violation_finding()
    other = replace(observed, detail={**observed.detail, "op_id": "elsewhere"})
    ops = [_permanent_occupant_op(), _temporary_window_op()]
    assert _temporal_occupancy_reconciliation_findings(
        ops, [other], amendment_id="2020/900",
    ) == ()
    notes = _temporal_occupancy_reconciliation_findings(
        ops, [observed, other], amendment_id="2020/900",
    )
    assert [item.scope for item in timeline_breaks_from_findings([observed, other, *notes])] == ["address", "window"]


@pytest.mark.parametrize("alteration", ["chapter", "operation", "missing_chapter"])
def test_wrong_window_owner_cannot_install_a_temporary_version(alteration: str) -> None:
    observed = _disjoint_finding()
    detail = dict(observed.detail)
    if alteration == "missing_chapter":
        del detail["target_chapter"]
    elif alteration == "chapter":
        detail["target_chapter"] = "2"
    else:
        detail["op_id"] = "elsewhere"
    breaks = timeline_breaks_from_findings([replace(observed, detail=detail)])
    result = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(), [_temporary_window_op()], breaks,
    )
    assert result.deltas == ()
    assert result.unresolved_breaks == breaks


@pytest.mark.parametrize("chapter", ["2", "", None])
def test_other_or_missing_chapter_never_reconciles_from_display_text(chapter: str | None) -> None:
    original = _occupancy_violation_finding()
    detail = dict(original.detail)
    if chapter is None:
        del detail["target_chapter"]
    else:
        detail["target_chapter"] = chapter
    finding = replace(original, detail=detail)
    notes = _temporal_occupancy_reconciliation_findings(
        [_permanent_occupant_op(), _temporary_window_op()], [finding], amendment_id="2020/900",
    )
    assert notes == ()
    issue, = timeline_breaks_from_findings([finding])
    assert issue.target_chapter == (chapter or "")


# --- seam blocking ---------------------------------------------------------


def test_in_window_query_on_target_address_is_blocked() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
        timeline_breaks=(_window_break(),),
    )
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["timeline_broken_at"] == {
        "amendment_id": "2020/900",
        "diagnostic_code": WINDOW_UNMATERIALIZED_CODE,
    }
    block = payload["timeline_integrity"]
    assert block["blocking"] is True
    assert block["broken_at"]["window"]["start"] == "2021-01-01"
    assert block["broken_at"]["window"]["end"] == "2021-07-01"
    # Content withheld: neither presence nor absence is asserted in the window.
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["hashes"]["content_hash"] == ""


def test_temporal_scheduler_materializes_proved_window() -> None:
    scheduled = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(),
        [_temporary_window_op()],
        [_window_break()],
    )
    assert scheduled.unresolved_breaks == ()
    assert len(scheduled.deltas) == 1

    payload = build_provision_state_response(
        timelines=scheduled.timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
        timeline_breaks=cast(Any, scheduled.unresolved_breaks),
        temporal_schedule_deltas=scheduled.deltas,
    )
    assert payload["provision_status"] == "selected"
    assert payload["version"]["variant_kind"] == "temporary"
    assert payload["text"]["rendered"] == "Temporary provision duty."
    assert "timeline_integrity" not in payload
    assert payload["temporal_schedule"]["scheduler"] == "temporal_write_interval_stage_1"
    assert payload["temporal_schedule"]["deltas"][0]["interval"]["source_work_id"] == "2020/900"


@pytest.mark.parametrize("kind", ["unknown_source", "temporary_only", "finite_occupant", "two_permanent_occupants"])
def test_window_requires_an_identified_deferred_permanent_occupant(kind: str) -> None:
    timelines = _timeline_with_deferred_occupant()
    (address, timeline), = timelines.items()
    window = _window_break()
    if kind == "unknown_source":
        window = replace(window, occupant_source_statute="")
    elif kind == "temporary_only":
        timelines[address] = replace(timeline, versions=[replace(timeline.versions[0], variant_kind="temporary")])
    elif kind == "finite_occupant":
        timelines[address] = replace(timeline, versions=[replace(timeline.versions[0], expires="2021-07-20")])
    else:
        rival = replace(timeline.versions[0], content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Other"))
        timelines[address] = replace(timeline, versions=[*timeline.versions, rival])
    result = materialize_temporal_write_windows(timelines, [_temporary_window_op()], [window])
    assert result.deltas == ()
    assert result.unresolved_breaks == (window,)


def test_temporal_scheduler_keeps_break_when_payload_is_missing() -> None:
    scheduled = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(),
        [],
        [_window_break()],
    )
    assert scheduled.deltas == ()
    assert scheduled.unresolved_breaks == (_window_break(),)


def test_window_blocks_start_day_and_last_in_force_day() -> None:
    for as_of in ("2021-01-01", "2021-06-30"):
        payload = build_provision_state_response(
            timelines=_timeline(),
            statute_id="2000/1",
            jurisdiction="fi",
            provision="chapter:1/section:1",
            as_of=as_of,
            timeline_breaks=(_window_break(),),
        )
        assert payload["provision_status"] == "timeline_unverified", as_of


def test_outside_window_is_byte_identical_to_no_break_baseline() -> None:
    clean = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-07-01",  # exclusive cutoff: twin commencement day, not blocked
    )
    # A window break is a localized claim: outside the window it must not even
    # leave a (non-blocking) warning marker — unlike statute/address breaks.
    for as_of in ("2020-12-31", "2021-07-01", "2030-01-01"):
        with_break = build_provision_state_response(
            timelines=_timeline(),
            statute_id="2000/1",
            jurisdiction="fi",
            provision="chapter:1/section:1",
            as_of=as_of,
            timeline_breaks=(_window_break(),),
        )
        baseline = build_provision_state_response(
            timelines=_timeline(),
            statute_id="2000/1",
            jurisdiction="fi",
            provision="chapter:1/section:1",
            as_of=as_of,
        )
        assert with_break == baseline, as_of
        assert "timeline_integrity" not in with_break, as_of
    # sanity: the clean baseline is itself a normal selected/absent answer
    assert "timeline_integrity" not in clean


def test_window_break_does_not_affect_other_address() -> None:
    # Window targets section "1"; query a different section -> byte-identical.
    other_break = timeline_breaks_from_findings(
        [_disjoint_finding(target_label="99")]
    )
    with_break = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",  # inside the window, but wrong address
        timeline_breaks=tuple(other_break),
    )
    baseline = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
    )
    assert with_break == baseline


def test_window_break_flag_off_restores_prior_behavior(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_ENABLE_TIMELINE_INTEGRITY_SURFACING", "0")
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
        timeline_breaks=(_window_break(),),
    )
    assert payload["provision_status"] == "selected"
    assert "timeline_broken_at" not in payload


# --- live-corpus canary ----------------------------------------------------

_FINLEX_CORPUS_AVAILABLE = (
    _FINLEX_ARCHIVE
).exists()


@pytest.fixture(scope="module")
def live_2010_1326_runtime():
    from lawvm.provision_state import compile_provision_state_runtime

    return compile_provision_state_runtime(statute_id="2010/1326")


@dataclass(frozen=True, slots=True)
class _LiveTwinWindowCase:
    """Named legal-time witness for one live temporary-twin query."""

    provision: str
    as_of: str
    window_source: str
    target_section: str
    window_start: str
    window_end: str
    occupant_source: str
    occupant_effective: str


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _LiveTwinWindowCase(
                provision="section:78c",
                as_of="2023-03-01",
                window_source="2022/1282",
                target_section="78c",
                window_start="2023-01-01",
                window_end="2023-07-01",
                occupant_source="2022/1281",
                occupant_effective="2023-07-01",
            ),
            id="section-78c-2023-03-01",
        ),
        pytest.param(
            _LiveTwinWindowCase(
                provision="section:51a",
                as_of="2024-01-01",
                window_source="2023/117",
                target_section="51a",
                window_start="2023-09-01",
                window_end="2024-11-01",
                occupant_source="2023/116",
                occupant_effective="2024-11-01",
            ),
            id="section-51a-2024-01-01",
        ),
        pytest.param(
            _LiveTwinWindowCase(
                provision="section:51b",
                as_of="2024-01-01",
                window_source="2023/117",
                target_section="51b",
                window_start="2023-09-01",
                window_end="2024-11-01",
                occupant_source="2023/116",
                occupant_effective="2024-11-01",
            ),
            id="section-51b-2024-01-01",
        ),
    ],
)
def test_live_twin_window_query_withholds_unmaterialized_content(
    live_2010_1326_runtime,
    case: _LiveTwinWindowCase,
) -> None:
    payload = live_2010_1326_runtime.resolve(
        provision=case.provision,
        as_of=case.as_of,
        query_type="in_force",
    )
    # The source effect and expiry event identify the temporary window, but no
    # authorized LegalOperation carries its payload. Keep the exact blocker and
    # withhold both version content and scheduler output.
    assert payload["provision_status"] == "timeline_unverified", (
        case.provision,
        case.as_of,
    )
    assert payload["version"] is None
    assert payload["source"] is None
    assert "temporal_schedule" not in payload
    assert payload["timeline_broken_at"] == {
        "amendment_id": case.window_source,
        "diagnostic_code": WINDOW_UNMATERIALIZED_CODE,
    }
    block = payload["timeline_integrity"]
    assert block["timeline_status"] == "timeline_broken"
    assert block["blocking"] is True
    broken_at = block["broken_at"]
    assert broken_at == {
        "amendment_id": case.window_source,
        "diagnostic_code": WINDOW_UNMATERIALIZED_CODE,
        "scope": "window",
        "target_unit_kind": "section",
        "target_section": case.target_section,
        "target_chapter": "",
        "effective": case.window_start,
        "reason": "temporally_disjoint_twin_insert",
        "window": {
            "start": case.window_start,
            "end": case.window_end,
            "bounds": "start_inclusive_end_exclusive",
            "source_statute": case.window_source,
            "occupant_source_statute": case.occupant_source,
            "occupant_effective": case.occupant_effective,
            "rule_id": "temporally_disjoint_twin_insert",
        },
    }
    assert block["breaks"] == [broken_at]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_live_78c_twin_window_boundaries(live_2010_1326_runtime) -> None:
    cases = [
        ("2022-12-31", "absent", None, None, False),
        ("2023-01-01", "timeline_unverified", None, "2022/1282", False),
        ("2023-06-30", "timeline_unverified", None, "2022/1282", False),
        ("2023-07-01", "selected", "permanent", "2022/1281", False),
    ]
    for as_of, status, variant_kind, source_statute, has_schedule in cases:
        payload = live_2010_1326_runtime.resolve(
            provision="section:78c",
            as_of=as_of,
            query_type="in_force",
        )
        assert payload["provision_status"] == status, as_of
        if variant_kind is None:
            assert payload["version"] is None
            assert payload["source"] is None
        else:
            assert payload["version"]["variant_kind"] == variant_kind, as_of
            assert payload["source"]["statute_id"] == source_statute, as_of
        assert ("temporal_schedule" in payload) is has_schedule, as_of
        if status == "timeline_unverified":
            assert payload["timeline_broken_at"] == {
                "amendment_id": "2022/1282",
                "diagnostic_code": WINDOW_UNMATERIALIZED_CODE,
            }, as_of
            assert payload["timeline_integrity"]["blocking"] is True, as_of
            assert payload["timeline_integrity"]["broken_at"]["scope"] == "window", as_of
        else:
            assert "timeline_integrity" not in payload, as_of


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_live_twin_window_is_scoped_off_window_and_off_address(live_2010_1326_runtime) -> None:
    # current date: well outside every window -> not blocked
    after = live_2010_1326_runtime.resolve(
        provision="section:78c",
        as_of="2026-06-11",
        query_type="in_force",
    )
    assert after["provision_status"] != "timeline_unverified"
    assert "timeline_integrity" not in after

    # an unaffected address of the same statute -> not blocked
    other = live_2010_1326_runtime.resolve(
        provision="section:22",
        as_of="2023-03-01",
        query_type="in_force",
    )
    assert other["provision_status"] != "timeline_unverified"
    assert "timeline_integrity" not in other
