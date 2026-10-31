"""PIT materialization filter tests for temporary amendments.

Verifies that the temporal activation pipeline correctly excludes
expired temporary nodes when materializing at a point in time, and
includes them when materializing within their validity window.

The test constructs a synthetic statute, compiles timelines directly
(bypassing the grafter), and asserts that materialize_pit returns
the expected structure at various dates. Executable expiry comes from
explicit TemporalEvent carriers. Execution-semantic events also carry
typed enacted provenance; a sourceless event remains unbound and is
withheld from replay.

This is the acceptance test for the temporal activation wire-up
described in the task: explicit TemporalEvent.expires flows through
compile_timelines → ProvisionVersion.expires → _eligible() → absent from PIT
output when as_of > expires.
"""

from typing import Any, cast

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
)
from lawvm.core.branch_authority import BranchContext, PROPOSAL_AUTHORITY, UNKNOWN_STATUS
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline import (
    compile_timelines,
    compile_timelines_ex,
    materialize_pit,
    select_active_version_ex,
)
from lawvm.core.timeline import select_background_version
from lawvm.core.timeline import select_temporary_version
from lawvm.core.timeline_results import TimelineIssue
from lawvm.core.timeline_plan import TimelineCompilationPlan
from lawvm.core.timeline_selection import eligible

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _section(label: str, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _subsection(label: str, text: str = "") -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _statute(label: str, body: IRNode) -> IRStatute:
    return IRStatute(statute_id=label, title=label, body=body)


def _enacted_event_source(statute_id: str) -> OperationSource:
    """Provide the explicit enacted-lane provenance required for execution."""
    return OperationSource(statute_id=f"{statute_id}:source")


def _temporal_event_batch(
    *,
    group_id: str,
    statute_id: str,
    effective: str,
    expires: str = "",
) -> tuple[TemporalEvent, ...]:
    events = [
        TemporalEvent(
            event_id=f"{group_id}:commence",
            group_id=group_id,
            kind="commence",
            scope=TemporalScope(target_statute=statute_id),
            effective=effective,
            activation_rule=ActivationRule(kind="fixed_date", effective_date=effective),
            source=_enacted_event_source(statute_id),
        )
    ]
    if expires:
        events.append(
            TemporalEvent(
                event_id=f"{group_id}:expire",
                group_id=group_id,
                kind="expire",
                scope=TemporalScope(target_statute=statute_id),
                expires=expires,
                source=_enacted_event_source(statute_id),
            )
        )
    return tuple(events)


def _section_text(statute: IRStatute, chapter: str, section: str) -> str:
    """Read a nested chapter/section text helper for this test file."""
    chapter_node = next(
        c for c in statute.body.children if c.kind == IRNodeKind.CHAPTER and c.label == chapter
    )
    section_node = next(
        c for c in chapter_node.children if c.kind == IRNodeKind.SECTION and c.label == section
    )
    return section_node.text


def test_select_active_version_rejects_empty_as_of() -> None:
    timeline = ProvisionTimeline(
        address=LegalAddress(path=(("section", "1"),)),
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
            ),
        ],
    )

    # Empty as_of is rejected by the exact-date validator
    # ("as_of must be an exact YYYY-MM-DD date").
    with pytest.raises(Exception, match="as_of must be"):
        select_active_version_ex(timeline, "")


def test_timeline_selection_rejects_malformed_as_of_queries() -> None:
    timeline = ProvisionTimeline(
        address=LegalAddress(path=(("section", "1"),)),
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
            ),
        ],
    )

    for malformed in (" 2021-01-01 ", "2021-1-1", "not-a-date"):
        with pytest.raises(ValueError, match="as_of must be an exact YYYY-MM-DD date"):
            select_active_version_ex(timeline, malformed)

    with pytest.raises(ValueError, match="as_of must be a real calendar date"):
        select_active_version_ex(timeline, "2021-02-29")


def test_select_active_version_ex_single_permanent_version_selected() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2019-12-01",
        variant_kind="permanent",
        content=_section("1", "Permanent text"),
    )
    selection = select_active_version_ex(
        ProvisionTimeline(address=addr, versions=[version]),
        "2021-01-01",
    )

    assert selection.selection_status == "selected"
    assert selection.version is version
    assert selection.certificate is not None
    assert selection.certificate.selected_rail == "background"
    assert selection.certificate.candidate_count == 1


def test_select_active_version_ex_single_temporary_version_selected() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2019-12-01",
        expires="2022-01-01",
        variant_kind="temporary",
        content=_section("1", "Temporary text"),
    )
    selection = select_active_version_ex(
        ProvisionTimeline(address=addr, versions=[version]),
        "2021-01-01",
    )

    assert selection.selection_status == "selected"
    assert selection.version is version
    assert selection.certificate is not None
    assert selection.certificate.selected_rail == "overlay"
    assert selection.certificate.candidate_count == 1


def test_select_active_version_ex_single_scoped_version_requires_scope() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2019-12-01",
        variant_kind="permanent",
        applicability=[ScopePredicate("territory", frozenset({"AX"}))],
        content=_section("1", "Scoped text"),
    )
    timeline = ProvisionTimeline(address=addr, versions=[version])

    ambiguous = select_active_version_ex(timeline, "2021-01-01")
    selected = select_active_version_ex(timeline, "2021-01-01", territory="AX")
    absent = select_active_version_ex(timeline, "2021-01-01", territory="FI")

    assert ambiguous.selection_status == "ambiguous_missing_scope"
    assert ambiguous.required_dimensions == ("territory",)
    assert ambiguous.certificate is not None
    assert ambiguous.certificate.candidate_count == 1
    assert selected.selection_status == "selected"
    assert selected.version is version
    assert absent.selection_status == "absent"
    assert absent.certificate is not None
    assert absent.certificate.candidate_count == 1


def test_select_active_version_ex_single_future_tombstone_absent_under_detached_horizon() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    tombstone = ProvisionVersion(
        effective="2026-01-01",
        enacted="2025-12-22",
        variant_kind="permanent",
        content=None,
    )
    selection = select_active_version_ex(
        ProvisionTimeline(address=addr, versions=[tombstone]),
        "9999-12-31",
        expires_as_of="2025-12-22",
    )

    assert selection.selection_status == "absent"
    assert selection.certificate is not None
    assert selection.certificate.candidate_count == 1


def test_select_active_version_ex_keeps_tombstone_on_detached_as_of_coordinate() -> None:
    addr = LegalAddress(path=(("chapter", "2a"),))
    insert = ProvisionVersion(
        effective="2001-01-01",
        enacted="2000-12-28",
        variant_kind="permanent",
        content=IRNode(kind=IRNodeKind.CHAPTER, label="2a", text="inserted"),
        source=OperationSource(statute_id="2000/1282", effective="2001-01-01"),
        operation_sequence=1,
    )
    repeal = ProvisionVersion(
        effective="2023-01-01",
        enacted="2022-12-29",
        variant_kind="permanent",
        content=None,
        source=OperationSource(statute_id="2022/1386", effective="2023-01-01"),
        operation_sequence=2,
    )
    timeline = ProvisionTimeline(address=addr, versions=[insert, repeal])
    on_coordinate = select_active_version_ex(
        timeline,
        "2023-01-01",
        expires_as_of="2022-12-31",
    )
    past_coordinate = select_active_version_ex(
        timeline,
        "9999-12-31",
        expires_as_of="2022-12-31",
    )

    assert on_coordinate.selection_status == "selected"
    assert on_coordinate.version is repeal
    assert past_coordinate.selection_status == "selected"
    assert past_coordinate.version is insert


def test_select_active_version_ex_drops_temporary_that_expires_on_as_of() -> None:
    addr = LegalAddress(path=(("section", "17a"),))
    temporary = ProvisionVersion(
        effective="2003-02-01",
        enacted="2003-01-24",
        expires="2006-01-01",
        variant_kind="temporary",
        content=IRNode(kind=IRNodeKind.SECTION, label="17a", text="temporary fee"),
        source=OperationSource(statute_id="2003/59", effective="2003-02-01"),
    )
    timeline = ProvisionTimeline(address=addr, versions=[temporary])
    on_sunset = select_active_version_ex(
        timeline,
        "2006-01-01",
        expires_as_of="2005-11-11",
    )
    before_sunset = select_active_version_ex(
        timeline,
        "2005-12-31",
        expires_as_of="2005-11-11",
    )

    assert on_sunset.selection_status == "absent"
    assert before_sunset.selection_status == "selected"
    assert before_sunset.version is temporary


def test_timeline_selection_preserves_base_date_sentinel() -> None:
    timeline = ProvisionTimeline(
        address=LegalAddress(path=(("section", "1"),)),
        versions=[
            ProvisionVersion(
                effective="0000-00-00",
                enacted="0000-00-00",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
            ),
        ],
    )

    selected = select_active_version_ex(timeline, "0000-00-00")

    assert selected.selection_status == "selected"
    assert selected.version is not None
    assert selected.version.effective == "0000-00-00"


def test_timeline_selection_rejects_malformed_expires_horizon() -> None:
    timeline = ProvisionTimeline(
        address=LegalAddress(path=(("section", "1"),)),
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                expires="2022-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
            ),
        ],
    )

    with pytest.raises(ValueError, match="expires_as_of must be an exact YYYY-MM-DD date"):
        select_active_version_ex(timeline, "2023-01-01", expires_as_of=" 2022-01-01 ")


def test_timeline_selection_rejects_unknown_query_type() -> None:
    timeline = ProvisionTimeline(
        address=LegalAddress(path=(("section", "1"),)),
        versions=[
            ProvisionVersion(
                effective="2000-01-01",
                enacted="2000-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
            ),
        ],
    )

    for selector in (select_active_version_ex, select_background_version, select_temporary_version):
        with pytest.raises(ValueError, match="query_type must be one of"):
            selector(timeline, "2021-01-01", query_type=cast(Any, "commenced"))


def test_standalone_eligible_rejects_unknown_query_type() -> None:
    version = ProvisionVersion(
        effective="2000-01-01",
        enacted="2000-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
    )

    with pytest.raises(ValueError, match="query_type must be one of"):
        eligible(version, "2021-01-01", cast(Any, "commenced"))


def test_standalone_eligible_rejects_malformed_dates() -> None:
    version = ProvisionVersion(
        effective="2000-01-01",
        enacted="2000-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),
    )

    with pytest.raises(ValueError, match="as_of must be an exact YYYY-MM-DD date"):
        eligible(version, cast(Any, "2021/01/01"), "governing")
    with pytest.raises(ValueError, match="expires_as_of must be an exact YYYY-MM-DD date"):
        eligible(version, "2021-01-01", "governing", expires_as_of="2021/01/01")


def test_standalone_expire_event_expires_existing_section() -> None:
    base = _statute("9999/standalone-expire", _body(_section("1", "Base section")))

    timelines = compile_timelines(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev:standalone-expire",
                kind="expire",
                scope=TemporalScope(
                    target_statute="9999/standalone-expire",
                    exact_addresses=(LegalAddress(path=(("section", "1"),)),),
                ),
                expires="2010-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
        ),
    )

    assert select_active_version_ex(timelines[LegalAddress(path=(("section", "1"),))], "2009-12-31").version is not None
    assert select_active_version_ex(timelines[LegalAddress(path=(("section", "1"),))], "2010-01-01").version is None


def test_standalone_applicability_event_restricts_existing_section() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    base = _statute("9999/standalone-applicability", _body(_section("1", "Base section")))

    timelines = compile_timelines(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev:standalone-applicability",
                kind="set_applicability",
                effective="2010-01-01",
                scope=TemporalScope(
                    target_statute="9999/standalone-applicability",
                    exact_addresses=(addr,),
                    predicates=(
                        ScopePredicate(
                            dimension="territory",
                            includes=frozenset({"AX"}),
                        ),
                    ),
                ),
                source=_enacted_event_source(base.statute_id),
            ),
        ),
    )

    assert select_active_version_ex(timelines[addr], "2009-01-01").selection_status == "selected"
    assert select_active_version_ex(timelines[addr], "2011-01-01").selection_status == "ambiguous_missing_scope"
    assert select_active_version_ex(timelines[addr], "2011-01-01", territory="AX").selection_status == "selected"


def test_standalone_revive_event_restores_expired_section() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    base = _statute("9999/standalone-revive", _body(_section("1", "Base section")))

    timelines = compile_timelines(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev:standalone-expire",
                kind="expire",
                scope=TemporalScope(
                    target_statute="9999/standalone-revive",
                    exact_addresses=(addr,),
                ),
                expires="2005-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
            TemporalEvent(
                event_id="ev:standalone-revive",
                kind="revive",
                scope=TemporalScope(
                    target_statute="9999/standalone-revive",
                    exact_addresses=(addr,),
                ),
                effective="2010-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
        ),
    )

    assert select_active_version_ex(timelines[addr], "2006-01-01").version is None
    revived = select_active_version_ex(timelines[addr], "2011-01-01").version
    assert revived is not None
    assert revived.content is not None
    assert revived.content.text == "Base section"


def test_standalone_commence_event_restores_prior_substantive_content() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    base = _statute("9999/standalone-commence", _body(_section("1", "Base section")))

    timelines = compile_timelines(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev:standalone-expire",
                kind="expire",
                scope=TemporalScope(
                    target_statute="9999/standalone-commence",
                    exact_addresses=(addr,),
                ),
                expires="2005-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
            TemporalEvent(
                event_id="ev:standalone-commence",
                kind="commence",
                scope=TemporalScope(
                    target_statute="9999/standalone-commence",
                    exact_addresses=(addr,),
                ),
                effective="2010-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
        ),
    )

    assert select_active_version_ex(timelines[addr], "2006-01-01").version is None
    commenced = select_active_version_ex(timelines[addr], "2011-01-01").version
    assert commenced is not None
    assert commenced.content is not None
    assert commenced.content.text == "Base section"


def test_standalone_commence_event_does_not_revive_same_day_expiry() -> None:
    addr = LegalAddress(path=(("section", "1"),))
    base = _statute("9999/standalone-same-day-commence", _body(_section("1", "Base section")))

    timelines = compile_timelines(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev:standalone-expire",
                kind="expire",
                scope=TemporalScope(
                    target_statute="9999/standalone-same-day-commence",
                    exact_addresses=(addr,),
                ),
                expires="2010-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
            TemporalEvent(
                event_id="ev:standalone-commence",
                kind="commence",
                scope=TemporalScope(
                    target_statute="9999/standalone-same-day-commence",
                    exact_addresses=(addr,),
                ),
                effective="2010-01-01",
                source=_enacted_event_source(base.statute_id),
            ),
        ),
    )

    assert select_active_version_ex(timelines[addr], "2009-12-31").version is not None
    assert select_active_version_ex(timelines[addr], "2010-01-01").version is None


def test_sourceless_standalone_event_is_withheld_from_replay() -> None:
    """Unbound event inputs stay visible in the plan but cannot mutate state."""
    addr = LegalAddress(path=(("section", "1"),))
    base = _statute("9999/standalone-unbound", _body(_section("1", "Base section")))
    event = TemporalEvent(
        event_id="ev:standalone-unbound-expire",
        kind="expire",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(addr,),
        ),
        expires="2010-01-01",
    )
    compiled = compile_timelines_ex(
        base,
        [],
        base_date="2000-01-01",
        temporal_events=(event,),
        include_plan=True,
    )
    timelines = compiled.timelines

    active = select_active_version_ex(timelines[addr], "2010-01-01")
    assert active.version is not None
    assert type(compiled.timeline_plan) is TimelineCompilationPlan
    plan_event = compiled.timeline_plan.events[0]
    assert plan_event.event_id == event.event_id
    assert plan_event.standalone is True
    assert plan_event.selected is False
    assert plan_event.excluded_authority_context is True


def test_compile_timelines_exact_target_applies_update() -> None:
    """Exact targets apply their update in PIT materialization."""
    base = _statute(
        "9999/exact-default",
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="3", text="Base section"),),
            ),
        ),
    )
    op = LegalOperation(
        op_id="replace_sparse",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("chapter", "1"), ("section", "3"))),
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="Updated section"),
        group_id="g:sparse-default",
        source=OperationSource(
            statute_id="2020/1",
            enacted="2010-01-01",
            effective="2010-01-01",
        ),
    )
    events = _temporal_event_batch(
        group_id="g:sparse-default",
        statute_id=base.statute_id,
        effective="2010-01-01",
    )
    timelines = compile_timelines(base, [op], base_date="2000-01-01", temporal_events=events)
    pit = materialize_pit(timelines, "2010-12-31", base=base)
    assert _section_text(pit, "1", "3") == "Updated section"


def test_compile_timelines_default_authority_excludes_proposal_lane() -> None:
    """Proposal operations and their temporal events cannot mutate default PIT state."""

    base = _statute(
        "9999/proposal-default-off",
        _body(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base section")),
    )
    branch_context = BranchContext(
        authority_layer=PROPOSAL_AUTHORITY,
        legal_status=UNKNOWN_STATUS,
        branch_id="proposal:9999:1",
        scenario_id="if_enacted_as_introduced",
    )
    branch_source = OperationSource(
        statute_id="proposal/9999/1",
        authority_layer=PROPOSAL_AUTHORITY,
        legal_status=UNKNOWN_STATUS,
        branch_id=branch_context.branch_id,
        scenario_id=branch_context.scenario_id,
    )
    addr = LegalAddress(path=(("section", "1"),))
    op = LegalOperation(
        op_id="proposal-replace-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=addr,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Proposal text"),
        group_id="g:proposal",
        source=branch_source,
    )
    event = TemporalEvent(
        event_id="ev:proposal",
        group_id="g:proposal",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id),
        effective="2010-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2010-01-01"),
        source=branch_source,
    )
    issues: list[TimelineIssue] = []

    timelines = compile_timelines(
        base,
        [op],
        base_date="2000-01-01",
        temporal_events=(event,),
        issue_sink=issues,
    )

    active = select_active_version_ex(timelines[addr], "2011-01-01").version
    assert active is not None
    assert active.content is not None
    assert active.content.text == "Base section"
    assert [issue.kind for issue in issues] == [
        "excluded_authority_context",
        "excluded_authority_context",
    ]


def test_compile_timelines_explicit_branch_authority_overlays_proposal_lane() -> None:
    """An explicit branch context can compile current law plus matching proposal ops."""

    base = _statute(
        "9999/proposal-branch-on",
        _body(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base section")),
    )
    branch_context = BranchContext(
        authority_layer=PROPOSAL_AUTHORITY,
        legal_status=UNKNOWN_STATUS,
        branch_id="proposal:9999:1",
        scenario_id="if_enacted_as_introduced",
    )
    branch_source = OperationSource(
        statute_id="proposal/9999/1",
        authority_layer=PROPOSAL_AUTHORITY,
        legal_status=UNKNOWN_STATUS,
        branch_id=branch_context.branch_id,
        scenario_id=branch_context.scenario_id,
    )
    addr = LegalAddress(path=(("section", "1"),))
    op = LegalOperation(
        op_id="proposal-replace-1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=addr,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Proposal text"),
        group_id="g:proposal",
        source=branch_source,
    )
    event = TemporalEvent(
        event_id="ev:proposal",
        group_id="g:proposal",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id),
        effective="2010-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2010-01-01"),
        source=branch_source,
    )
    issues: list[TimelineIssue] = []

    timelines = compile_timelines(
        base,
        [op],
        base_date="2000-01-01",
        temporal_events=(event,),
        issue_sink=issues,
        authority_context=branch_context,
    )

    active = select_active_version_ex(timelines[addr], "2011-01-01").version
    assert active is not None
    assert active.content is not None
    assert active.content.text == "Proposal text"
    assert issues == []


def test_compile_timelines_sparse_target_stays_base_without_exact_match() -> None:
    """Sparse targets do not apply without an exact base address."""
    base = _statute(
        "9999/sparse-off",
        _body(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="3", text="Base section"),),
            ),
        ),
    )
    op = LegalOperation(
        op_id="replace_sparse",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "3"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="Updated section"),
        group_id="g:sparse-off",
        source=OperationSource(
            statute_id="2020/1",
            enacted="2010-01-01",
            effective="2010-01-01",
        ),
    )
    events = _temporal_event_batch(
        group_id="g:sparse-off",
        statute_id=base.statute_id,
        effective="2010-01-01",
    )
    timelines = compile_timelines(base, [op], base_date="2000-01-01", temporal_events=events)
    pit = materialize_pit(timelines, "2010-12-31", base=base)
    assert _section_text(pit, "1", "3") == "Base section"


# ---------------------------------------------------------------------------
# Core scenario: one temporary INSERT, present / absent at PIT
# ---------------------------------------------------------------------------


class TestTemporaryInsertPITFilter:
    """A temporary INSERT disappears from PIT output after its expiry date."""

    def _build(self) -> tuple[IRStatute, list[LegalOperation], tuple[TemporalEvent, ...]]:
        """Build base statute and the temporary insert op."""
        base = _statute(
            "9999/1",
            _body(
                _section("1", "Permanent text of section 1"),
                _section("2", "Permanent text of section 2"),
            ),
        )
        # Temporary INSERT of section 3, valid 2020-05-01 to 2022-12-31
        op = LegalOperation(
            op_id="insert_s3_temp",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "3"),)),
            payload=_section("3", "Temporary text of section 3"),
            group_id="g:insert-s3-temp",
            source=OperationSource(
                statute_id="2020/101",
                enacted="2020-05-01",
                effective="2020-05-01",
                expires="2022-12-31",
            ),
        )
        events = _temporal_event_batch(
            group_id="g:insert-s3-temp",
            statute_id=base.statute_id,
            effective="2020-05-01",
            expires="2022-12-31",
        )
        return base, [op], events

    def test_absent_before_effective(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2019-12-31", base=base)
        labels = [c.label for c in pit.body.children]
        assert "3" not in labels

    def test_present_on_effective_date(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2020-05-01", base=base)
        labels = [c.label for c in pit.body.children]
        assert "3" in labels
        s3_text = next(c.text for c in pit.body.children if c.label == "3")
        assert "Temporary text of section 3" in s3_text

    def test_present_mid_window(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2021-01-01", base=base)
        labels = [c.label for c in pit.body.children]
        assert "3" in labels

    def test_present_day_before_expiry(self) -> None:
        """The section is present on the day immediately before expiry.

        Note: the timeline uses exclusive expiry semantics (expires > as_of in
        _eligible()), so a version with expires="2022-12-31" is absent on
        "2022-12-31" and present on "2022-12-30".
        """
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2022-12-30", base=base)
        labels = [c.label for c in pit.body.children]
        assert "3" in labels

    def test_absent_after_expiry(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2023-01-01", base=base)
        labels = [c.label for c in pit.body.children]
        assert "3" not in labels

    def test_permanent_sections_unaffected(self) -> None:
        """Sections 1 and 2 are present at all dates."""
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        for date in ("2019-01-01", "2021-06-01", "2024-01-01"):
            pit = materialize_pit(timelines, date, base=base)
            labels = [c.label for c in pit.body.children]
            assert "1" in labels, f"section 1 missing at {date}"
            assert "2" in labels, f"section 2 missing at {date}"


# ---------------------------------------------------------------------------
# Subsection-level temporary INSERT
# ---------------------------------------------------------------------------


class TestTemporarySubsectionPITFilter:
    """Temporary INSERT at subsection level respects expiry at PIT materialization."""

    def _build(self) -> tuple[IRStatute, list[LegalOperation], tuple[TemporalEvent, ...]]:
        base = _statute(
            "9999/2",
            _body(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    text="",
                    children=(
                        _subsection("1", "Paragraph 1 of section 5"),
                        _subsection("2", "Paragraph 2 of section 5"),
                    ),
                ),
            ),
        )
        # Temporary insert of subsection 3 in section 5
        op = LegalOperation(
            op_id="insert_s5_mom3_temp",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "5"), ("subsection", "3"))),
            payload=_subsection("3", "Temporary paragraph 3"),
            group_id="g:insert-s5-sub3-temp",
            source=OperationSource(
                statute_id="2020/202",
                enacted="2020-01-01",
                effective="2020-01-01",
                expires="2022-12-31",
            ),
        )
        events = _temporal_event_batch(
            group_id="g:insert-s5-sub3-temp",
            statute_id=base.statute_id,
            effective="2020-01-01",
            expires="2022-12-31",
        )
        return base, [op], events

    def test_present_during_window(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2021-01-01", base=base)
        s5 = next((c for c in pit.body.children if c.label == "5"), None)
        assert s5 is not None
        sub_labels = [c.label for c in s5.children]
        assert "3" in sub_labels

    def test_absent_after_expiry(self) -> None:
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2023-01-01", base=base)
        s5 = next((c for c in pit.body.children if c.label == "5"), None)
        assert s5 is not None
        sub_labels = [c.label for c in s5.children]
        assert "3" not in sub_labels


# ---------------------------------------------------------------------------
# Dual-date horizon: expires_as_of splitting from effective as_of
# ---------------------------------------------------------------------------


class TestSplitExpiresAsOf:
    """materialize_pit expires_as_of splits effective and expiry horizons.

    The primary use case is official_consolidation mode:
    - effective horizon = "9999-12-31" (include ALL amendments regardless of
      effective date)
    - expiry horizon = oracle PIT date (temporary sections active at snapshot
      date are correctly included/excluded)
    """

    def _build(self) -> tuple[IRStatute, list[LegalOperation], tuple[TemporalEvent, ...]]:
        """Base statute + temporary section with expires="2022-12-31"."""
        base = _statute(
            "9999/3",
            _body(
                _section("1", "Permanent section"),
            ),
        )
        op = LegalOperation(
            op_id="insert_s2_temp",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=_section("2", "Temporary section"),
            group_id="g:insert-s2-temp",
            source=OperationSource(
                statute_id="2020/500",
                enacted="2020-01-01",
                effective="2020-01-01",
                expires="2022-12-31",
            ),
        )
        events = _temporal_event_batch(
            group_id="g:insert-s2-temp",
            statute_id=base.statute_id,
            effective="2020-01-01",
            expires="2022-12-31",
        )
        return base, [op], events

    def test_expires_as_of_within_window_includes_section(self) -> None:
        """With expires_as_of inside the validity window, section IS present."""
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        # effective as_of="9999-12-31" would normally include everything;
        # expires_as_of="2021-11-19" is before expiry, so section is still active.
        pit = materialize_pit(timelines, "9999-12-31", base=base, expires_as_of="2021-11-19")
        labels = [c.label for c in pit.body.children]
        assert "2" in labels, "temporary section should be present when expires_as_of < expires"

    def test_expires_as_of_after_expiry_excludes_section(self) -> None:
        """With expires_as_of past the expiry date, section is NOT present."""
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        # expires_as_of="2023-01-01" is after expires="2022-12-31", so expired.
        pit = materialize_pit(timelines, "9999-12-31", base=base, expires_as_of="2023-01-01")
        labels = [c.label for c in pit.body.children]
        assert "2" not in labels, "temporary section should be absent when expires_as_of > expires"

    def test_expires_as_of_empty_falls_back_to_as_of(self) -> None:
        """When expires_as_of is empty, expiry check uses as_of."""
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        # as_of="2021-01-01" is within window and expires_as_of="" → fallback to as_of.
        pit_present = materialize_pit(timelines, "2021-01-01", base=base, expires_as_of="")
        assert "2" in [c.label for c in pit_present.body.children]
        # as_of="2023-01-01" is after expiry and expires_as_of="" → fallback to as_of.
        pit_absent = materialize_pit(timelines, "2023-01-01", base=base, expires_as_of="")
        assert "2" not in [c.label for c in pit_absent.body.children]

    def test_permanent_section_unaffected_by_expires_as_of(self) -> None:
        """Permanent sections are not affected by any expires_as_of value."""
        base, ops, temporal_events = self._build()
        timelines = compile_timelines(base, ops, base_date="2010-01-01", temporal_events=temporal_events)
        for expires_as_of in ("2019-01-01", "2021-06-01", "2025-01-01"):
            pit = materialize_pit(timelines, "9999-12-31", base=base, expires_as_of=expires_as_of)
            assert "1" in [c.label for c in pit.body.children], (
                f"permanent section 1 missing with expires_as_of={expires_as_of}"
            )


def test_decoupled_expiry_horizon_keeps_permanent_background_over_future_repeal_placeholder() -> None:
    """An inactive future repeal placeholder should not erase a permanent background.

    Finland's official_consolidation replay uses an open-ended effective horizon with a
    separate expiry horizon.  That means a future repeal placeholder may be
    present in the timeline without yet being active at the oracle snapshot.
    The selector must still surface the permanent background in that case.
    """
    addr = LegalAddress(path=(("section", "29h"),))
    permanent = ProvisionVersion(
        effective="2024-12-30",
        enacted="2024-12-19",
        expires="",
        variant_kind="permanent",
        content=_section("29h", "Permanent text"),
    )
    repeal_placeholder = ProvisionVersion(
        effective="2026-01-01",
        enacted="2025-12-22",
        expires="2026-01-01",
        variant_kind="temporary",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="29h",
            attrs={"lawvm_repeal_placeholder": "1"},
        ),
    )
    timeline = ProvisionTimeline(address=addr, versions=[permanent, repeal_placeholder])

    bg = select_background_version(timeline, "9999-12-31", expires_as_of="2026-01-01")
    active = select_active_version_ex(timeline, "9999-12-31", expires_as_of="2026-01-01")

    assert bg is not None
    assert bg.content is not None
    assert bg.content.label == "29h"
    assert active.selection_status == "selected"
    assert active.version is not None
    assert active.version.content is not None
    assert active.version.content.label == "29h"


def test_decoupled_expiry_horizon_ignores_future_permanent_tombstone() -> None:
    """Detached-horizon materialization must ignore future permanent tombstones."""
    addr = LegalAddress(path=(("section", "29h"),))
    permanent = ProvisionVersion(
        effective="2024-12-30",
        enacted="2024-12-19",
        expires="",
        variant_kind="permanent",
        content=_section("29h", "Permanent text"),
    )
    repeal_tombstone = ProvisionVersion(
        effective="2026-01-01",
        enacted="2025-12-22",
        expires="",
        variant_kind="permanent",
        content=None,
    )
    timeline = ProvisionTimeline(address=addr, versions=[permanent, repeal_tombstone])

    bg = select_background_version(timeline, "9999-12-31", expires_as_of="2025-12-22")
    active = select_active_version_ex(timeline, "9999-12-31", expires_as_of="2025-12-22")

    assert bg is not None
    assert bg.content is not None
    assert bg.content.label == "29h"
    assert active.selection_status == "selected"
    assert active.version is not None
    assert active.version.content is not None
    assert active.version.content.label == "29h"


def test_decoupled_expiry_horizon_applies_same_day_permanent_tombstone() -> None:
    """Detached-horizon materialization must honor same-day permanent repeals."""
    addr = LegalAddress(path=(("section", "29h"),))
    permanent = ProvisionVersion(
        effective="2024-12-30",
        enacted="2024-12-19",
        expires="",
        variant_kind="permanent",
        content=_section("29h", "Permanent text"),
    )
    repeal_tombstone = ProvisionVersion(
        effective="2026-01-01",
        enacted="2025-12-22",
        expires="",
        variant_kind="permanent",
        content=None,
    )
    timeline = ProvisionTimeline(address=addr, versions=[permanent, repeal_tombstone])

    bg = select_background_version(timeline, "9999-12-31", expires_as_of="2026-01-01")
    active = select_active_version_ex(timeline, "9999-12-31", expires_as_of="2026-01-01")

    assert bg is not None
    assert bg.content is None
    assert active.selection_status == "selected"
    assert active.version is not None
    assert active.version.content is None


def test_plain_horizon_keeps_permanent_background_over_future_repeal_placeholder() -> None:
    """Ordinary PIT queries must ignore future temporary placeholders."""
    addr = LegalAddress(path=(("section", "29h"),))
    permanent = ProvisionVersion(
        effective="2024-12-30",
        enacted="2024-12-19",
        expires="",
        variant_kind="permanent",
        content=_section("29h", "Permanent text"),
    )
    repeal_placeholder = ProvisionVersion(
        effective="2026-01-01",
        enacted="2025-12-22",
        expires="2026-01-01",
        variant_kind="temporary",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="29h",
            attrs={"lawvm_repeal_placeholder": "1"},
        ),
    )
    timeline = ProvisionTimeline(address=addr, versions=[permanent, repeal_placeholder])

    bg = select_background_version(timeline, "2025-01-01")
    active = select_active_version_ex(timeline, "2025-01-01")

    assert bg is not None
    assert bg.content is not None
    assert bg.content.label == "29h"
    assert active.selection_status == "selected"
    assert active.version is not None
    assert active.version.content is not None
    assert active.version.content.label == "29h"


# ---------------------------------------------------------------------------
# temporary versions without parseable expiry
# ---------------------------------------------------------------------------


class TestTemporaryWithoutExpiry:
    """ProvisionVersion with temporary expiry omitted."""

    def test_provision_version_temporary_without_expires(self) -> None:
        """temporary without expires represents unknown expiry."""
        from lawvm.core.ir import ProvisionVersion

        ver = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            expires="",
            variant_kind="temporary",
            content=None,
        )
        assert ver.variant_kind == "temporary"
        assert ver.expires == ""

    def test_provision_version_temporary_unresolved_is_rejected(self) -> None:
        """The temporary_unresolved carrier is rejected."""
        import pytest
        from lawvm.core.ir import ProvisionVersion

        with pytest.raises(ValueError, match="variant_kind must be one of"):
            ProvisionVersion(
                effective="2020-01-01",
                enacted="2020-01-01",
                expires="",
                variant_kind=cast(Any, "temporary_unresolved"),
                content=None,
            )

    def test_eligible_temporary_without_expires_as_of_included(self) -> None:
        """temporary without expires is INCLUDED when expires_as_of is empty."""
        from lawvm.core.ir import ProvisionVersion
        from lawvm.core.timeline import _eligible

        ver = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            expires="",
            variant_kind="temporary",
            content=None,
        )
        assert _eligible(ver, "2025-01-01", "governing", expires_as_of="")

    def test_eligible_temporary_without_expires_as_of_included_with_expiry_horizon(self) -> None:
        """temporary without expires is still INCLUDED when expires_as_of is set."""
        from lawvm.core.ir import ProvisionVersion
        from lawvm.core.timeline import _eligible

        ver = ProvisionVersion(
            effective="2020-01-01",
            enacted="2020-01-01",
            expires="",
            variant_kind="temporary",
            content=None,
        )
        assert _eligible(ver, "2025-01-01", "governing", expires_as_of="2025-01-01")

    def test_compile_timelines_ignores_missing_expiry_for_variant_kind(self) -> None:
        """compile_timelines does not let provenance-only missing expiry decide variant_kind."""
        base = _statute(
            "1999/488",
            _body(
                _section("1", "Base section"),
            ),
        )
        op = LegalOperation(
            op_id="temp_no_expiry",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=_section("2", "Temporary section without expiry"),
            group_id="g:temp-no-expiry",
            source=OperationSource(
                statute_id="2005/100",
                enacted="2005-01-01",
                effective="2005-01-01",
                expires="",
            ),
        )
        temporal_events = _temporal_event_batch(
            group_id="g:temp-no-expiry",
            statute_id=base.statute_id,
            effective="2005-01-01",
        )
        timelines = compile_timelines(base, [op], base_date="1999-01-01", temporal_events=temporal_events)
        addr = LegalAddress(path=(("section", "2"),))
        assert addr in timelines
        versions = timelines[addr].versions
        op_versions = [v for v in versions if v.content is not None and v.content.label == "2"]
        assert len(op_versions) == 1
        assert op_versions[0].variant_kind == "permanent"

    def test_missing_expiry_provenance_is_included_in_pit_without_expires_as_of(self) -> None:
        """missing-expiry provenance does not hide the version when no expiry horizon is set."""
        base = _statute(
            "1999/488",
            _body(_section("1", "Base")),
        )
        op = LegalOperation(
            op_id="temp_no_expiry",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=_section("2", "Temp without expiry"),
            group_id="g:temp-no-expiry",
            source=OperationSource(
                statute_id="2005/100",
                enacted="2005-01-01",
                effective="2005-01-01",
                expires="",
            ),
        )
        temporal_events = _temporal_event_batch(
            group_id="g:temp-no-expiry",
            statute_id=base.statute_id,
            effective="2005-01-01",
        )
        timelines = compile_timelines(base, [op], base_date="1999-01-01", temporal_events=temporal_events)
        pit = materialize_pit(timelines, "2025-01-01", base=base, expires_as_of="")
        labels = [c.label for c in pit.body.children]
        assert "2" in labels, "missing-expiry provenance should not hide the version"

    def test_missing_expiry_provenance_is_not_special_cased_with_expires_as_of(self) -> None:
        """missing-expiry provenance does not trigger conservative exclusion when expires_as_of is set."""
        base = _statute(
            "1999/488",
            _body(_section("1", "Base")),
        )
        op = LegalOperation(
            op_id="temp_no_expiry",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "2"),)),
            payload=_section("2", "Temp without expiry"),
            group_id="g:temp-no-expiry",
            source=OperationSource(
                statute_id="2005/100",
                enacted="2005-01-01",
                effective="2005-01-01",
                expires="",
            ),
        )
        temporal_events = _temporal_event_batch(
            group_id="g:temp-no-expiry",
            statute_id=base.statute_id,
            effective="2005-01-01",
        )
        timelines = compile_timelines(base, [op], base_date="1999-01-01", temporal_events=temporal_events)
        # official_consolidation mode: expires_as_of set to a concrete PIT date
        pit = materialize_pit(timelines, "9999-12-31", base=base, expires_as_of="2025-01-01")
        labels = [c.label for c in pit.body.children]
        assert "2" in labels, "missing-expiry provenance should not be treated as executable temporal authority"


class TestProseInclusiveExpiryBoundary:
    """The kernel `expires` cutoff is EXCLUSIVE; prose gives the INCLUSIVE last day.

    Legal truth: "on voimassa 30 päivään kesäkuuta 2023" means the provision is
    in force THROUGH June 30 and out of force FROM July 1. The Finland frontend
    must therefore stamp `expires = prose date + 1 day`
    (``expires_on_from_valid_until``); selection then keeps the version eligible
    ON its legally last valid day and drops it the day after.
    """

    def test_whole_act_prose_expiry_stamped_as_exclusive_cutoff(self) -> None:
        """The real stamping path converts the parsed inclusive date to +1 day."""
        import lxml.etree as etree

        from lawvm.finland.frontend_compile import _enrich_ops_from_amendment_tree
        from lawvm.finland.ops import OpType, AmendmentOp

        tree = etree.fromstring(
            "<doc>Tämä laki tulee voimaan 1 päivänä tammikuuta 2023 ja on "
            "voimassa 30 päivään kesäkuuta 2023.</doc>".encode()
        )
        op = AmendmentOp(
            op_id="temp-insert",
            op_type=OpType.INSERT,
            target_section="78c",
            target_unit_kind="section",
            lo=LegalOperation(
                op_id="temp-insert",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "78c"),)),
                payload=None,
            ),
        )
        enriched = _enrich_ops_from_amendment_tree([op], "2022/1282", tree)
        lo = enriched[0].lo
        assert lo is not None
        source = lo.source
        assert source is not None
        assert source.effective == "2023-01-01"
        assert source.expires == "2023-07-01", (
            "prose 'voimassa 30 päivään kesäkuuta 2023' (in force THROUGH "
            "June 30) must stamp the exclusive kernel cutoff July 1"
        )

    def test_section_scoped_prose_expiry_stamped_as_exclusive_cutoff(self) -> None:
        """Section-scoped sunsets ('Lain X § ovat voimassa ...') convert too."""
        import lxml.etree as etree

        from lawvm.finland.frontend_compile import _enrich_ops_from_amendment_tree
        from lawvm.finland.ops import AmendmentOp, OpType

        tree = etree.fromstring(
            "<doc>Tämä laki tulee voimaan 1 päivänä tammikuuta 2023. "
            "Lain 78 c § on voimassa 30 päivään kesäkuuta 2023.</doc>".encode()
        )
        op = AmendmentOp(
            op_id="temp-insert",
            op_type=OpType.INSERT,
            target_section="78c",
            target_unit_kind="section",
            lo=LegalOperation(
                op_id="temp-insert",
                sequence=1,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=(("section", "78c"),)),
                payload=None,
            ),
        )
        enriched = _enrich_ops_from_amendment_tree([op], "2022/1282", tree)
        lo = enriched[0].lo
        assert lo is not None
        source = lo.source
        assert source is not None
        assert source.expires == "2023-07-01"

    def test_temporary_section_eligible_on_last_valid_day_not_after(self) -> None:
        """End-to-end legal truth at the selection layer: in force ON D, out on D+1."""
        import datetime as dt

        from lawvm.core.statute_validity import expires_on_from_valid_until
        from lawvm.core.timeline_selection import eligible

        prose_valid_until = dt.date(2023, 6, 30)  # "voimassa 30 päivään kesäkuuta 2023"
        version = ProvisionVersion(
            effective="2023-01-01",
            enacted="2022-12-29",
            expires=expires_on_from_valid_until(prose_valid_until).isoformat(),
            variant_kind="temporary",
            content=None,
        )
        assert eligible(version, "2023-06-30", "governing"), (
            "the provision is legally in force THROUGH its prose valid_until day"
        )
        assert not eligible(version, "2023-07-01", "governing"), (
            "the provision is out of force the day after its prose valid_until day"
        )
