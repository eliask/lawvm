"""Production timeline tests for the legacy supplements-root compatibility seam."""

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline import (
    TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID,
    compile_timelines,
)
from lawvm.uk_legislation.timeline_invariants_probe import (
    UK_TIMELINE_SCHEDULE_ROOT_LEGACY_TARGET_BOUND_RULE_ID,
)

def _schedule_base() -> IRStatute:
    return IRStatute(
        statute_id="test/schedule-alias",
        title="Schedule alias test",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="SCHEDULE 13",
                children=(
                    IRNode(kind=IRNodeKind.PART, label="PART 1", text="old part"),
                ),
            ),
        ),
    )


def _replace_schedule(label: str) -> LegalOperation:
    source = OperationSource(
        statute_id="test/amendment",
        effective="2021-06-29",
    )
    return LegalOperation(
        op_id=f"replace-schedule-{label}",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", label),),
        ),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE 13",
            children=(
                IRNode(kind=IRNodeKind.PART, label="PART 1", text="new part"),
            ),
        ),
        source=source,
        group_id="replace-schedule",
    )


def _repeal_numeric_schedule_part() -> LegalOperation:
    source = OperationSource(
        statute_id="test/amendment-part-repeal",
        effective="2021-06-29",
    )
    return LegalOperation(
        op_id="repeal-schedule-13-part-1",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "13"), ("part", "1")),
        ),
        source=source,
        group_id="repeal-schedule-part",
    )


def _event() -> TemporalEvent:
    return TemporalEvent(
        event_id="replace-schedule:commence",
        group_id="replace-schedule",
        kind="commence",
        effective="2021-06-29",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2021-06-29",
        ),
        scope=TemporalScope(target_statute="test/schedule-alias"),
    )


def _part_repeal_event() -> TemporalEvent:
    return TemporalEvent(
        event_id="repeal-schedule-part:commence",
        group_id="repeal-schedule-part",
        kind="commence",
        effective="2021-06-29",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2021-06-29",
        ),
        scope=TemporalScope(target_statute="test/schedule-alias"),
    )


def test_supplements_root_schedule_alias_binds_unique_enacted_target() -> None:
    issues = []
    timelines = compile_timelines(
        _schedule_base(),
        [_replace_schedule("13")],
        base_date="2020-01-01",
        temporal_events=(_event(),),
        issue_sink=issues,
    )

    legacy_root = LegalAddress(
        path=(("schedule", "SCHEDULE 13"),),
        root="supplements",
    )
    legacy_part = LegalAddress(
        path=(("schedule", "SCHEDULE 13"), ("part", "PART 1")),
        root="supplements",
    )
    assert legacy_root in timelines
    assert legacy_part in timelines
    root_content = timelines[legacy_root].versions[-1].content
    part_content = timelines[legacy_part].versions[-1].content
    assert root_content is not None
    assert part_content is not None
    assert part_content.text == "new part"
    alias_issues = [
        issue
        for issue in issues
        if issue.kind == "schedule_root_presentation_alias_bound"
    ]
    assert len(alias_issues) == 1
    assert TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID in alias_issues[0].message
    assert (
        TIMELINE_SCHEDULE_ROOT_PRESENTATION_ALIAS_RULE_ID
        == UK_TIMELINE_SCHEDULE_ROOT_LEGACY_TARGET_BOUND_RULE_ID
    )
    assert not any(issue.kind == "missing_replace_target" for issue in issues)


def test_schedule_alias_does_not_cross_schedule_or_body_root() -> None:
    different_schedule_issues = []
    compile_timelines(
        _schedule_base(),
        [_replace_schedule("14")],
        base_date="2020-01-01",
        temporal_events=(_event(),),
        issue_sink=different_schedule_issues,
    )
    assert not any(
        issue.kind == "schedule_root_presentation_alias_bound"
        for issue in different_schedule_issues
    )
    assert any(
        issue.kind == "missing_replace_target"
        for issue in different_schedule_issues
    )

    body_root_issues = []
    body_operation = _replace_schedule("13")
    body_operation = LegalOperation(
        op_id="replace-body-schedule",
        sequence=body_operation.sequence,
        action=body_operation.action,
        target=LegalAddress(path=(("schedule", "13"),)),
        payload=body_operation.payload,
        source=body_operation.source,
        group_id=body_operation.group_id,
    )
    compile_timelines(
        _schedule_base(),
        [body_operation],
        base_date="2020-01-01",
        temporal_events=(_event(),),
        issue_sink=body_root_issues,
    )
    assert not any(
        issue.kind == "schedule_root_presentation_alias_bound"
        for issue in body_root_issues
    )
    assert any(issue.kind == "missing_replace_target" for issue in body_root_issues)


def test_schedule_alias_stays_unresolved_for_duplicate_enacted_schedules() -> None:
    base = _schedule_base()
    duplicate = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 13",
        children=(IRNode(kind=IRNodeKind.PART, label="PART 1", text="duplicate"),),
    )
    duplicate_base = IRStatute(
        statute_id=base.statute_id,
        title=base.title,
        body=base.body,
        supplements=(*base.supplements, duplicate),
    )
    issues = []
    compile_timelines(
        duplicate_base,
        [_replace_schedule("13")],
        base_date="2020-01-01",
        temporal_events=(_event(),),
        issue_sink=issues,
    )
    assert not any(
        issue.kind == "schedule_root_presentation_alias_bound" for issue in issues
    )
    assert any(issue.kind == "missing_replace_target" for issue in issues)


def test_schedule_alias_matches_numeric_part_label_after_root_is_proven() -> None:
    """A source ``part:1`` target binds only to ``PART 1`` in that schedule."""

    issues = []
    timelines = compile_timelines(
        _schedule_base(),
        [_repeal_numeric_schedule_part()],
        base_date="2020-01-01",
        temporal_events=(_part_repeal_event(),),
        issue_sink=issues,
    )

    legacy_part = LegalAddress(
        path=(("schedule", "SCHEDULE 13"), ("part", "PART 1")),
        root="supplements",
    )
    assert legacy_part in timelines
    assert any(
        version.effective == "2021-06-29" and version.content is None
        for version in timelines[legacy_part].versions
    )
    assert any(issue.kind == "schedule_root_presentation_alias_bound" for issue in issues)


def test_schedule_alias_does_not_invent_numeric_part_sibling() -> None:
    """An absent numeric part remains a separate unresolved target."""

    operation = _repeal_numeric_schedule_part()
    operation = LegalOperation(
        op_id="repeal-schedule-13-part-2",
        sequence=operation.sequence,
        action=operation.action,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "13"), ("part", "2")),
        ),
        source=operation.source,
        group_id=operation.group_id,
    )
    issues = []
    timelines = compile_timelines(
        _schedule_base(),
        [operation],
        base_date="2020-01-01",
        temporal_events=(_part_repeal_event(),),
        issue_sink=issues,
    )

    legacy_part = LegalAddress(
        path=(("schedule", "SCHEDULE 13"), ("part", "PART 1")),
        root="supplements",
    )
    assert not any(issue.kind == "schedule_root_presentation_alias_bound" for issue in issues)
    assert not any(
        version.effective == "2021-06-29" and version.content is None
        for version in timelines[legacy_part].versions
    )


def test_schedule_alias_resolves_descendant_seeded_by_prior_replacement() -> None:
    """A later rooted patch may bind an exact child seeded in the supplements compartment."""

    replace_source = OperationSource(
        statute_id="test/amendment-child-replace",
        effective="2021-06-29",
    )
    replace = LegalOperation(
        op_id="replace-schedule-13-with-child",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            root="supplements",
            path=(("schedule", "13"),),
        ),
        payload=IRNode(
            kind=IRNodeKind.SCHEDULE,
            label="SCHEDULE 13",
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="PART 1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="73",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.ITEM,
                                    label="ii",
                                    text="omit 274",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        source=replace_source,
        group_id="replace-child",
    )
    patch_source = OperationSource(
        statute_id="test/amendment-child-patch",
        effective="2022-06-28",
    )
    patch = LegalOperation(
        op_id="patch-schedule-13-child",
        sequence=2,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            root="supplements",
            path=(
                ("schedule", "SCHEDULE 13"),
                ("part", "PART 1"),
                ("paragraph", "73"),
                ("item", "ii"),
            ),
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="274"),
            replacement="274A",
        ),
        payload=IRNode(
            kind=IRNodeKind.ITEM,
            label="ii",
            text="omit 274A",
        ),
        source=patch_source,
        group_id="patch-child",
    )
    replace_event = TemporalEvent(
        event_id="replace-child:commence",
        group_id="replace-child",
        kind="commence",
        effective="2021-06-29",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2021-06-29",
        ),
        scope=TemporalScope(target_statute="test/schedule-alias"),
    )
    patch_event = TemporalEvent(
        event_id="patch-child:commence",
        group_id="patch-child",
        kind="commence",
        effective="2022-06-28",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2022-06-28",
        ),
        scope=TemporalScope(target_statute="test/schedule-alias"),
    )

    issues = []
    timelines = compile_timelines(
        _schedule_base(),
        [replace, patch],
        base_date="2020-01-01",
        temporal_events=(replace_event, patch_event),
        issue_sink=issues,
    )

    child = LegalAddress(
        path=(
            ("schedule", "SCHEDULE 13"),
            ("part", "PART 1"),
            ("paragraph", "73"),
            ("item", "ii"),
        ),
        root="supplements",
    )
    assert child in timelines
    latest_content = timelines[child].versions[-1].content
    assert latest_content is not None
    assert latest_content.text == "omit 274A"
    assert not any(
        issue.kind == "missing_replace_target"
        and issue.address is not None
        and issue.address.path == child.path
        for issue in issues
    )
