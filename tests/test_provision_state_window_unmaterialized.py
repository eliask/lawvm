"""Temporary-twin window scheduler and fallback guard.

Finnish twin laws can insert the same section twice: a permanent law with a
deferred commencement and a temporary gap-filler for the interim window. Stage 0
classified the apply observation as ``TEMPORAL.WINDOW_UNMATERIALIZED`` and
blocked in-window reads. Stage 1 keeps that as the fallback when proof is
missing, but materializes a temporary ``ProvisionVersion`` when the compiled op,
window bounds, and deferred occupant agree exactly.
"""

from dataclasses import dataclass, replace
from copy import deepcopy

import pytest
from typing import Any, cast

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.temporal_scheduler import materialize_temporal_write_windows
from lawvm.core.timeline import compile_timelines
from lawvm.substrate.canonical_json import JsonValue
from lawvm.finland.process_temporal_postprocessing import (
    _temporal_occupancy_reconciliation_findings,
)
from lawvm.core.ir import LegalOperation
from lawvm.tools.provision_state import build_provision_state_response
from lawvm.tools.certificate_bundle import (
    BundleSelfCheckError,
    _SeamRowWrapper,
    _draft_timeline_evidence,
    _verify_draft_timeline_projection,
    check_seam_row_state_payload,
    seam_payload_derived_state_hash,
)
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


def _version_from_operation(op: LegalOperation) -> ProvisionVersion:
    assert op.source is not None and isinstance(op.payload, IRNode)
    return ProvisionVersion(
        effective=op.source.effective,
        enacted=op.source.enacted,
        expires=op.source.expires,
        variant_kind="temporary" if op.source.expires else "permanent",
        content=op.payload,
        source=op.source,
        operation_sequence=op.sequence,
        applicability=op.applicability,
        content_hash=irnode_content_hash(op.payload),
        replay_origin=ProvisionWriteOrigin.from_operation(
            op, op.target, resolved_effective=op.source.effective,
        ),
    )


def _timeline_with_deferred_occupant(
    occupant: LegalOperation | None = None,
) -> dict[LegalAddress, ProvisionTimeline]:
    occupant = occupant or _permanent_occupant_op()
    return {
        occupant.target: ProvisionTimeline(
            address=occupant.target,
            versions=[_version_from_operation(occupant)],
        ),
    }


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
    effective: str = "2021-07-01",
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
    target_address: LegalAddress | None = None,
) -> Finding:
    if target_address is None:
        path = (("section", target_label),)
        if target_chapter:
            path = (("chapter", target_chapter), *path)
        target_address = LegalAddress(path=path)
    detail: dict[str, JsonValue] = {
        "ctx_label": f"[{source_statute}] INSERT {target_label} §",
        "op_id": "op_0",
        "legacy_action": "INSERT",
        "target_address": legal_address_wire(target_address),
        "incoming_effective": incoming_effective,
        "incoming_expires": incoming_expires,
        "occupant_effective": occupant_effective,
        "occupant_source_statute": occupant_source_statute,
        "occupant_op_id": "op_perm",
        "occupant_address": legal_address_wire(target_address),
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
    target_address: LegalAddress | None = None,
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
            "target_address": legal_address_wire(
                target_address or LegalAddress(path=(("chapter", "1"), ("section", target_label)))
            ),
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


def test_only_the_installed_window_consumes_its_original_occupancy_break() -> None:
    breaks = timeline_breaks_from_findings(
        [
            _occupancy_violation_finding(),
            _disjoint_finding(target_chapter="1", reconciles=True),
        ]
    )
    assert [item.scope for item in breaks] == ["address", "window"]
    assert breaks[1].diagnostic_code == WINDOW_UNMATERIALIZED_CODE
    refusal = materialize_temporal_write_windows(_timeline(), [], breaks)
    assert refusal.unresolved_breaks == breaks
    restored = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(),
        [_permanent_occupant_op(), _temporary_window_op()],
        breaks,
    )
    assert restored.unresolved_breaks == ()
    assert len(restored.deltas) == 1


def test_post_temporal_reconciliation_emits_bounded_window_observation() -> None:
    findings = [_occupancy_violation_finding()]
    notes = _temporal_occupancy_reconciliation_findings(
        [_permanent_occupant_op(), _temporary_window_op()],
        findings,
        amendment_id="2020/900",
    )
    assert len(notes) == 1
    assert notes[0].kind == "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
    assert notes[0].detail["target_address"] == findings[0].detail["target_address"]
    assert notes[0].detail["incoming_effective"] == "2021-01-01"
    assert notes[0].detail["incoming_expires"] == "2021-07-01"
    assert notes[0].detail["occupant_source_statute"] == "2020/901"
    assert notes[0].detail["occupant_op_id"] == "op_perm"
    assert notes[0].detail["rule_id"] == "temporally_disjoint_twin_insert"
    assert notes[0].detail["reconciles_finding"] == "APPLY.OCCUPANCY_POLICY_VIOLATION"


@pytest.mark.parametrize("qualifier", ["ordinal", "root", "part", "subsection", "case"])
def test_prior_occupant_on_a_different_address_cannot_prove_a_window(qualifier: str) -> None:
    prior = _permanent_occupant_op()
    address = prior.target
    if qualifier == "ordinal":
        address = replace(address, ordinals=((1, 2),))
    elif qualifier == "root":
        address = replace(address, root="supplements")
    elif qualifier == "part":
        address = LegalAddress(path=(("part", "I"), *address.path))
    elif qualifier == "subsection":
        address = LegalAddress(path=(*address.path, ("subsection", "1")))
    else:
        observed = _occupancy_violation_finding(target_label="1A")
        lowercase = LegalAddress(path=(("chapter", "1"), ("section", "1a")))
        assert _temporal_occupancy_reconciliation_findings(
            [replace(prior, target=lowercase), replace(_temporary_window_op(), target=lowercase)],
            [observed],
            amendment_id="2020/900",
        ) == ()
        return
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
    breaks = timeline_breaks_from_findings([observed, other, *notes])
    assert [item.scope for item in breaks] == ["address", "address", "window"]
    scheduled = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(), ops, breaks,
    )
    assert len(scheduled.deltas) == 1
    assert [item.op_id for item in scheduled.unresolved_breaks] == ["elsewhere"]


@pytest.mark.parametrize("alteration", ["chapter", "operation", "missing_chapter"])
def test_wrong_window_owner_cannot_install_a_temporary_version(alteration: str) -> None:
    observed = _disjoint_finding()
    detail = dict(observed.detail)
    if alteration == "missing_chapter":
        del detail["target_address"]
        detail["target_label"] = "1"
    elif alteration == "chapter":
        detail["target_address"] = legal_address_wire(
            LegalAddress(path=(("chapter", "2"), ("section", "1")))
        )
    else:
        detail["op_id"] = "elsewhere"
    breaks = timeline_breaks_from_findings([replace(observed, detail=detail)])
    result = materialize_temporal_write_windows(
        _timeline_with_deferred_occupant(), [_permanent_occupant_op(), _temporary_window_op()], breaks,
    )
    assert result.deltas == ()
    assert result.unresolved_breaks == breaks


@pytest.mark.parametrize("chapter", ["2", "", None])
def test_other_or_missing_chapter_never_reconciles_from_display_text(chapter: str | None) -> None:
    original = _occupancy_violation_finding()
    detail = dict(original.detail)
    if chapter is None:
        del detail["target_address"]
        detail["target_label"] = "1"
    else:
        path = (("section", "1"),)
        if chapter:
            path = (("chapter", chapter), *path)
        detail["target_address"] = legal_address_wire(LegalAddress(path=path))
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
    base = IRStatute(
        statute_id="2000/1",
        title="Test statute",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.CHAPTER, label="1"),)),
    )
    occupant = replace(_permanent_occupant_op(), group_id="permanent")
    commencement = TemporalEvent(
        event_id="permanent:commence",
        group_id="permanent",
        kind="commence",
        effective="2021-07-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2021-07-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    issues = []
    timelines = compile_timelines(
        base, [occupant], base_date="2020-01-01",
        temporal_events=(commencement,), issue_sink=issues,
    )
    assert issues == []
    scheduled = materialize_temporal_write_windows(
        timelines,
        [occupant, _temporary_window_op()],
        [_window_break()],
        include_identity=True,
    )
    assert scheduled.unresolved_breaks == ()
    assert len(scheduled.deltas) == 1

    payload = build_provision_state_response(
        timelines=scheduled.timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
        spec_version="0.5",
        timeline_breaks=cast(Any, scheduled.unresolved_breaks),
        temporal_schedule_deltas=scheduled.deltas,
    )
    assert payload["provision_status"] == "selected"
    assert payload["version"]["variant_kind"] == "temporary"
    assert payload["text"]["rendered"] == "Temporary provision duty."
    assert "timeline_integrity" not in payload
    assert payload["temporal_schedule"]["scheduler"] == "temporal_write_interval_stage_1"
    delta = payload["temporal_schedule"]["deltas"][0]
    assert delta["interval"]["source_work_id"] == "2020/900"
    assert delta["interval"]["target_address"] == legal_address_wire(occupant.target)
    assert delta["interval"]["op_id"] == "op_0"
    assert delta["occupant_op_id"] == "op_perm"
    check_seam_row_state_payload(payload)
    historical = _scheduled_response(
        materialize_temporal_write_windows(timelines, [occupant, _temporary_window_op()], [_window_break()]),
        "2021-03-15",
    )
    assert historical["spec_version"] == "0.4"
    assert historical["text"] == payload["text"]
    historical_delta, = historical["temporal_schedule"]["deltas"]
    assert historical_delta["interval"]["target_address"] == "chapter:1/section:1"
    assert "occupant_op_id" not in historical_delta
    owner = _disjoint_finding()
    finding = {
        "diagnostic_code": owner.kind,
        "source_refs": ["fi.finlex.alkup.2020.900"],
        "detail": owner.detail,
        "timeline_source_work_id": owner.source_statute,
        "timeline_schedule_delta": deepcopy(delta),
    }
    evidence = _draft_timeline_evidence((finding,))
    row = _SeamRowWrapper(payload, {}, "confirmed", "chapter:1/section:1", ("2021-03-15", "2021-07-01"))
    _verify_draft_timeline_projection(row, evidence)
    invalid = deepcopy(payload)
    invalid["temporal_schedule"]["deltas"][0]["occupant_op_id"] = "another_occupant"
    with pytest.raises(BundleSelfCheckError, match="exact bundle-local materialization"):
        _verify_draft_timeline_projection(replace(row, payload=invalid), evidence)
    omitted = {key: value for key, value in payload.items() if key != "temporal_schedule"}
    with pytest.raises(BundleSelfCheckError, match="exact bundle-local materialization"):
        _verify_draft_timeline_projection(replace(row, payload=omitted), evidence)
    invalid["temporal_schedule"]["deltas"][0]["interval"]["target_address"]["ordinals"] = [[1, 2]]
    with pytest.raises(BundleSelfCheckError, match="target must equal the exact resolved section"):
        check_seam_row_state_payload(invalid)
    assert _scheduled_response(scheduled, "2020-12-31")["provision_status"] == "absent"
    assert _scheduled_response(scheduled, "2021-06-30")["text"]["rendered"] == "Temporary provision duty."
    assert _scheduled_response(scheduled, "2021-07-01")["text"]["rendered"] == "Permanent provision duty."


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
    result = materialize_temporal_write_windows(
        timelines, [_permanent_occupant_op(), _temporary_window_op()], [window],
    )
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


@pytest.mark.parametrize("mismatch", ["source", "enacted", "scope", "payload", "duplicate"])
def test_existing_competing_temporary_version_preserves_original_break(mismatch: str) -> None:
    occupant = _permanent_occupant_op()
    incoming = _temporary_window_op()
    timelines = _timeline_with_deferred_occupant(occupant)
    current = timelines[incoming.target]
    exact = _version_from_operation(incoming)
    if mismatch == "source":
        assert exact.source is not None
        prior = (replace(exact, source=replace(exact.source, raw_text="Unbound witness.")),)
    elif mismatch == "enacted":
        prior = (replace(exact, enacted="2021-02-01"),)
    elif mismatch == "scope":
        prior = (replace(exact, applicability=[ScopePredicate("territory", frozenset({"islands"}))]),)
    elif mismatch == "payload":
        other = IRNode(kind=IRNodeKind.SECTION, label="1", text="Other temporary duty.")
        prior = (replace(exact, content=other, content_hash=irnode_content_hash(other)),)
    else:
        prior = (exact, exact)
    timelines[incoming.target] = replace(current, versions=(*current.versions, *prior))
    breaks = timeline_breaks_from_findings(
        [_occupancy_violation_finding(), _disjoint_finding(reconciles=True)],
    )
    scheduled = materialize_temporal_write_windows(timelines, (occupant, incoming), breaks)
    assert scheduled.deltas == ()
    assert scheduled.timelines == timelines
    assert _scheduled_response(scheduled, "2021-03-15")["provision_status"] == "timeline_unverified"
    # The unproved reclassification never consumes the original.
    outside = _scheduled_response(scheduled, "2021-07-02")
    assert outside["provision_status"] == "timeline_unverified"
    assert outside["timeline_broken_at"]["diagnostic_code"] == "APPLY.OCCUPANCY_POLICY_VIOLATION"


def _scheduled_response(scheduled, as_of: str) -> dict[str, Any]:
    return build_provision_state_response(
        timelines=scheduled.timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of=as_of,
        timeline_breaks=cast(tuple[TimelineBreak, ...], scheduled.unresolved_breaks),
        temporal_schedule_deltas=scheduled.deltas,
    )


def test_preinstalled_exact_window_verifies_once_and_retains_its_source() -> None:
    occupant = _permanent_occupant_op()
    incoming = _temporary_window_op()
    timelines = _timeline_with_deferred_occupant(occupant)
    current = timelines[incoming.target]
    timelines[incoming.target] = replace(
        current, versions=(_version_from_operation(incoming), *current.versions),
    )
    breaks = timeline_breaks_from_findings(
        [_occupancy_violation_finding(), _disjoint_finding(reconciles=True)],
    )
    scheduled = materialize_temporal_write_windows(
        timelines, (occupant, incoming), (*breaks, *breaks),
    )
    assert scheduled.timelines == timelines
    assert scheduled.unresolved_breaks == ()
    assert len(scheduled.deltas) == 1
    inside = _scheduled_response(scheduled, "2021-03-15")
    assert inside["provision_status"] == "selected"
    assert inside["text"]["rendered"] == "Temporary provision duty."
    assert inside["source"]["statute_id"] == "2020/900"
    assert inside["temporal_schedule"]["deltas"][0]["interval"]["op_id"] == incoming.op_id
    after = _scheduled_response(scheduled, "2021-07-01")
    assert after["text"]["rendered"] == "Permanent provision duty."
    assert "temporal_schedule" not in after


@pytest.mark.parametrize(
    ("member", "value"),
    (
        ("occupant_op_id", "wrong-prior-operation"),
        ("occupant_source_statute", "2020/999"),
        ("incoming_expires", "2021-01-01"),
        ("incoming_expires", "2021-06-01"),
        ("incoming_expires", "2021-02-30"),
    ),
)
def test_unproved_reclassification_does_not_clear_post_window_reader(
    member: str, value: str,
) -> None:
    original = _occupancy_violation_finding()
    window = _disjoint_finding(reconciles=True)
    window = replace(window, detail={**window.detail, member: value})
    ops = [_permanent_occupant_op(), _temporary_window_op()]
    findings = timeline_breaks_from_findings((original, window))
    scheduled = materialize_temporal_write_windows(_timeline_with_deferred_occupant(), ops, findings)
    payload = _scheduled_response(scheduled, "2021-07-02")
    assert scheduled.deltas == ()
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["version"] is None
    assert payload["timeline_broken_at"]["diagnostic_code"] == "APPLY.OCCUPANCY_POLICY_VIOLATION"


def test_competing_window_findings_refuse_without_installing_either() -> None:
    original = _occupancy_violation_finding()
    window = _disjoint_finding(reconciles=True)
    rival = replace(window, detail={**window.detail, "op_id": "second_operation"})
    ops = [_permanent_occupant_op(), _temporary_window_op()]
    findings = timeline_breaks_from_findings((original, window, rival))
    initial = _timeline_with_deferred_occupant()
    for order in (findings, tuple(reversed(findings))):
        scheduled = materialize_temporal_write_windows(initial, ops, order)
        assert scheduled.deltas == ()
        assert scheduled.timelines == initial
        assert {item.op_id for item in scheduled.unresolved_breaks} == {"op_0", "second_operation"}


def test_distinct_breaks_retain_exact_scope_and_op_ids_at_the_seam() -> None:
    chapter, timeline = next(iter(_timeline().items()))
    exact = replace(chapter, root="supplements", ordinals=((1, 2),))
    first = _disjoint_finding(target_address=exact)
    other = replace(first, detail={**first.detail, "op_id": "second_operation"})
    findings = timeline_breaks_from_findings((first, other))
    evidence = [
        {
            "diagnostic_code": finding.kind,
            "source_refs": ["fi.finlex.alkup.2020.900"],
            "detail": finding.detail,
            "timeline_source_work_id": finding.source_statute,
        }
        for finding in (first, other)
    ]
    observed = []
    for order in (findings, (*reversed(findings), findings[0])):
        payload = build_provision_state_response(
            timelines={exact: replace(timeline, address=exact)},
            statute_id="2000/1",
            jurisdiction="fi",
            provision="section:1",
            as_of="2021-03-15",
            spec_version="0.5",
            timeline_breaks=order,
        )
        assert payload["spec_version"] == "0.5"
        assert payload["provision_status"] == "timeline_unverified"
        assert payload["text"]["available"] is False
        assert payload["resolved_address"]["root"] == "supplements"
        assert payload["resolved_address"]["ordinals"] == [[1, 2]]
        projected = payload["timeline_integrity"]["breaks"]
        assert [item["op_id"] for item in projected] == ["op_0", "second_operation"]
        assert all(item["target_address"] == legal_address_wire(exact) for item in projected)
        assert all(item["window"]["occupant_op_id"] == "op_perm" for item in projected)
        check_seam_row_state_payload(payload)
        assert _draft_timeline_evidence(evidence).breaks == findings
        observed.append(payload)
    assert observed[0] == observed[1]

    forged = deepcopy(observed[0])
    forged["timeline_integrity"]["breaks"][1]["op_id"] = "third_operation"
    forged["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(forged)
    check_seam_row_state_payload(forged)
    row = _SeamRowWrapper(forged, {}, "blocked", str(exact), ("2021-03-15", "2021-07-01"))
    with pytest.raises(BundleSelfCheckError, match="universe cannot bind an ordinal"):
        _verify_draft_timeline_projection(row, _draft_timeline_evidence(evidence))

    forged["timeline_integrity"]["breaks"][1]["target_address"]["ordinals"] = [[1, 1]]
    forged["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(forged)
    with pytest.raises(BundleSelfCheckError, match="target_address does not govern resolved_address"):
        check_seam_row_state_payload(forged)


def test_distinct_permanent_operation_disallows_a_false_window() -> None:
    occupant = _permanent_occupant_op()
    rival = _permanent_occupant_op(source_statute="2020/998")
    rival = replace(rival, op_id="rival")
    incoming = _temporary_window_op()
    timelines = _timeline_with_deferred_occupant(occupant)
    scheduled = materialize_temporal_write_windows(
        timelines, [occupant, rival, incoming], (_window_break(),),
    )
    assert scheduled.timelines == timelines
    assert scheduled.unresolved_breaks == (_window_break(),)
    assert scheduled.deltas == ()


@pytest.mark.parametrize("tag", ["root", "chapter", "part", "compartment", "ordinary", "ordinal"])
def test_typed_break_leaves_distinct_live_address_selected(tag: str) -> None:
    chapter, timeline = next(iter(_timeline().items()))
    body = LegalAddress(path=(("section", "1"),))
    if tag == "root":
        broken = body
        other = chapter
    elif tag == "chapter":
        broken = chapter
        other = body
    elif tag == "part":
        broken = LegalAddress(path=(("part", "I"), *chapter.path))
        other = chapter
    elif tag == "compartment":
        broken = replace(chapter, root="supplements")
        other = chapter
    elif tag == "ordinal":
        broken = replace(chapter, ordinals=((1, 2),))
        other = chapter
    else:
        broken = LegalAddress(path=(("chapter", "2"), ("section", "1")))
        other = chapter
    original = _occupancy_violation_finding(target_address=broken)
    issue, = timeline_breaks_from_findings((original,))
    assert issue.target_address == broken
    payload = build_provision_state_response(
        timelines={other: replace(timeline, address=other)},
        statute_id="2000/1",
        jurisdiction="fi",
        provision=str(other),
        as_of="2021-03-15",
        timeline_breaks=(issue,),
    )
    assert payload["provision_status"] == "selected"
    assert payload["text"]["rendered"] == "A provision duty."


def test_opaque_legacy_section_does_not_acquire_a_root_scope() -> None:
    legacy = _occupancy_violation_finding()
    legacy = replace(
        legacy,
        detail={
            **{k: v for k, v in legacy.detail.items() if k != "target_address"},
            "target_label": "1",
        },
    )
    issue, = timeline_breaks_from_findings((legacy,))
    assert issue.target_address is None
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-03-15",
        timeline_breaks=(issue,),
    )
    assert payload["provision_status"] == "timeline_unverified"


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
