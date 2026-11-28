"""UK transition-graph text history uses core PIT only when that PIT binds."""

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
from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
from lawvm.substrate.transition_graph_replay import ReplayBundle, ReplayMaterializationCache
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.transition_graph_replay import (
    _UKTransitionGraphReplayState,
    materialize_uk_transition_graph_tree,
)
from lawvm.uk_legislation.witness_builders import _uk_temporal_events_from_ops


def _base(*, statute_id: str = "ukpga/1900/1") -> IRStatute:
    return IRStatute(
        statute_id=statute_id,
        title="Fixture Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="The old words stay."),
            ),
        ),
    )


def _source() -> OperationSource:
    return OperationSource(statute_id="ukpga/1901/2", effective="1901-06-01")


def _text_patch(*, payload_text: str | None) -> LegalOperation:
    payload = None
    if payload_text is not None:
        payload = IRNode(kind=IRNodeKind.SECTION, label="1", text=payload_text)
    return LegalOperation(
        op_id="uk-text-history",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="old words"),
            replacement="fold words",
        ),
        source=_source(),
        group_id="uk-text-history-group",
    )


def _bundle(base: IRStatute, ops: tuple[LegalOperation, ...]) -> ReplayBundle:
    return ReplayBundle(
        statute_id=base.statute_id,
        engine_id=base.statute_id,
        title=base.title,
        result=_UKTransitionGraphReplayState(
            base_ir=base,
            ops=ops,
            enacted_date="1900-01-02",
        ),
        lo_ops=list(ops),
        timelines={},
        change_dates=["1900-01-02", "1901-06-01"],
    )


def _section_text(root: IRNode) -> str:
    return root.children[0].text


def test_bound_text_patch_consumes_core_pit_not_the_uk_fold(monkeypatch) -> None:
    """The production tree is the core payload, which the UK fold does not write."""

    base = _base()
    op = _text_patch(payload_text="core pit words")
    fold = replay_uk_ops(base, [op])
    assert _section_text(_statute_body(fold)) == "The fold words stay."

    events = _uk_temporal_events_from_ops((op,), target_statute=base.statute_id)
    compiled = compile_timelines_ex(
        base,
        [op],
        base_date="1900-01-02",
        temporal_events=events,
    )
    core = materialize_pit_ex(
        dict(compiled.timelines),
        "1902-01-01",
        base=base,
        admission_context=compiled.absence_admission_context,
    ).statute
    assert core.body.children[0].text == "core pit words"

    def fail_fold(*_args: object, **_kwargs: object) -> IRStatute:
        raise AssertionError("UK fold consumed a text op the core PIT already bound")

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.UKReplayPipeline.apply_ops",
        fail_fold,
    )
    produced = materialize_uk_transition_graph_tree(
        _bundle(base, (op,)), "1902-01-01", ReplayMaterializationCache()
    )
    assert _section_text(produced) == core.body.children[0].text
    assert _section_text(produced) != _section_text(_statute_body(fold))


def test_missing_replace_is_withheld_instead_of_recovery_insert(monkeypatch) -> None:
    base = IRStatute(
        statute_id="ukpga/1900/1",
        title="Fixture Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    text="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            text="Original subsection 1.",
                        ),
                    ),
                ),
            ),
        ),
    )
    op = LegalOperation(
        op_id="missing-leaf",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "5"), ("subsection", "3A"))),
        payload=IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="3A",
            text="Newly inserted 3A text.",
        ),
        source=_source(),
        group_id="missing-leaf-group",
    )
    fold = replay_uk_ops(base, [op])
    assert any(child.label == "3A" for child in fold.body.children[0].children)

    def fail_core(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("withheld recovery must not enter the core timeline")

    def refuse_withheld_op(_self: object, _base: IRStatute, ops: list[LegalOperation], **_kwargs: object) -> IRStatute:
        assert [item.op_id for item in ops] == []
        return base

    monkeypatch.setattr("lawvm.core.timeline.compile_timelines_ex", fail_core)
    monkeypatch.setattr("lawvm.core.timeline.materialize_pit_ex", fail_core)
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.UKReplayPipeline.apply_ops",
        refuse_withheld_op,
    )
    produced = materialize_uk_transition_graph_tree(
        _bundle(base, (op,)), "1902-01-01", ReplayMaterializationCache()
    )
    labels = [child.label for child in produced.children[0].children]
    assert "3A" not in labels


def test_payloadless_text_patch_stays_on_the_uk_fold(monkeypatch) -> None:
    base = _base()
    op = _text_patch(payload_text=None)

    def fail_core(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("an unbound text selector must not be called core history")

    monkeypatch.setattr("lawvm.core.timeline.compile_timelines_ex", fail_core)
    monkeypatch.setattr("lawvm.core.timeline.materialize_pit_ex", fail_core)
    produced = materialize_uk_transition_graph_tree(
        _bundle(base, (op,)), "1902-01-01", ReplayMaterializationCache()
    )
    fold = replay_uk_ops(base, [op])
    assert _section_text(produced) == "The fold words stay."
    assert _section_text(produced) == _section_text(_statute_body(fold))


def test_excluded_statute_text_patch_stays_on_the_uk_fold(monkeypatch) -> None:
    base = _base(statute_id="ukpga/1970/9")
    op = _text_patch(payload_text="core pit words")

    def fail_core(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("ukpga/1970/9 must not enter materialize_pit")

    monkeypatch.setattr("lawvm.core.timeline.compile_timelines_ex", fail_core)
    monkeypatch.setattr("lawvm.core.timeline.materialize_pit_ex", fail_core)
    produced = materialize_uk_transition_graph_tree(
        _bundle(base, (op,)), "1902-01-01", ReplayMaterializationCache()
    )
    assert _section_text(produced) == "The fold words stay."


def _statute_body(statute: IRStatute) -> IRNode:
    return statute.body
