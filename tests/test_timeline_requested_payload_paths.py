"""Synthetic witness: requested payload paths stay the same with one event scan."""

from collections.abc import Iterator

from lawvm.core.ir import (
    LegalAddress,
    LegalOperation,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
)
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.timeline import (
    _RequestedPayloadPaths,
    _index_exact_temporal_scopes,
    _payload_request_candidate_paths,
    _select_requested_payload_paths,
)


def _address(
    *path: tuple[str, str],
    root: str | None = None,
    special: FacetKind | None = None,
    ordinals: tuple[tuple[int, int], ...] = (),
) -> LegalAddress:
    return LegalAddress(path=path, root=root, special=special, ordinals=ordinals)


def _normalize(address: LegalAddress) -> LegalAddress:
    path = tuple((kind, label.replace(" ", "")) for kind, label in address.path)
    if path == address.path:
        return address
    return LegalAddress(
        path=path,
        special=address.special,
        ordinals=address.ordinals,
        root=address.root,
    )


def _event(
    event_id: str,
    group_id: str | None,
    *addresses: LegalAddress,
) -> TemporalEvent:
    return TemporalEvent(
        event_id=event_id,
        kind="commence",
        scope=TemporalScope(exact_addresses=addresses),
        group_id=group_id,
    )


def _operation(
    op_id: str,
    sequence: int,
    action: StructuralAction,
    target: LegalAddress,
    *,
    group_id: str | None,
    destination: LegalAddress | None = None,
    child_label: str | None = None,
) -> LegalOperation:
    text_split = None
    if child_label is not None:
        text_split = TextSplitSpec(
            prefix_selector=TextSelector(match_text="intro"),
            children=(TextSplitChildSpec(kind=IRNodeKind.SUBSECTION, label=child_label),),
            source_rule_id="test.requested_payload_paths",
        )
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=action,
        target=target,
        destination=destination,
        group_id=group_id,
        text_split=text_split,
    )


class _CountingEvents:
    def __init__(self, events: tuple[TemporalEvent, ...]) -> None:
        self._events = events
        self.scans = 0

    def __iter__(self) -> Iterator[TemporalEvent]:
        self.scans += 1
        yield from self._events


def _walked_paths(
    events: tuple[TemporalEvent, ...],
    candidates: tuple[LegalAddress, ...],
    *,
    group_id: str | None,
    root: LegalAddress,
) -> _RequestedPayloadPaths:
    """Independent copy of the pre-index event walks."""

    scoped_roots = frozenset(
        _normalize(address)
        for event in events
        if event.group_id == group_id
        for address in event.scope.exact_addresses
        if address.path and root.has_prefix(_normalize(address))
    )
    if not scoped_roots:
        return _RequestedPayloadPaths(frozenset(), frozenset(), frozenset())
    requested = frozenset(path for path in candidates if path != root and path.has_prefix(root))
    blocked = frozenset(
        _normalize(address)
        for event in events
        if event.group_id != group_id
        for address in event.scope.exact_addresses
        if address.path and _normalize(address).has_prefix(root)
    )
    return _RequestedPayloadPaths(requested, scoped_roots, blocked)


def test_requested_payload_paths_are_indexed_once() -> None:
    chapter = _address(("chapter", "1"))
    section = _address(("chapter", "1"), ("section", "2"))
    subsection = _address(("chapter", "1"), ("section", "2"), ("subsection", "a"))
    spaced_section = _address(("chapter", "1"), ("section", "2 a"))
    other = _address(("chapter", "9"))
    spaced_other = _address(("chapter", "9 "))
    supplement = _address(("chapter", "1"), ("section", "2"), root="supplements")
    heading = _address(
        ("chapter", "1"),
        ("section", "2"),
        special=FacetKind.HEADING,
    )
    ordinal = _address(
        ("chapter", "1"),
        ("section", "2"),
        ordinals=((1, 2),),
    )
    sibling = _address(("chapter", "1"), ("section", "3"))
    empty = _address()
    split_child = _address(("subsection", "b"))

    events = (
        _event("same-ancestors", "A", chapter, empty, supplement, heading),
        _event("other-descendants", "B", subsection, section, ordinal, sibling),
        _event("ungrouped", None, other),
        _event("blank-group", "", section),
        _event("spaced-same", "A", _address(("chapter", "1 "))),
        _event("spaced-other", "C", spaced_other),
    )
    operations = (
        _operation(
            "keep-section",
            1,
            StructuralAction.RENUMBER,
            section,
            group_id="A",
            destination=chapter,
        ),
        _operation(
            "child-target",
            2,
            StructuralAction.REPLACE,
            subsection,
            group_id="B",
        ),
        _operation(
            "split-under-section",
            3,
            StructuralAction.RENUMBER,
            other,
            group_id="A",
            destination=section,
            child_label="a",
        ),
        _operation(
            "split-at-empty-destination",
            4,
            StructuralAction.RENUMBER,
            spaced_section,
            group_id="A",
            destination=empty,
            child_label="b",
        ),
    )
    candidates = _payload_request_candidate_paths(operations, _normalize)
    assert frozenset(candidates) == frozenset(
        {
            section,
            chapter,
            subsection,
            other,
            _normalize(spaced_section),
            split_child,
        }
    )

    counting = _CountingEvents(events)
    scope_index = _index_exact_temporal_scopes(counting, _normalize)
    queries = (
        ("A", section),
        ("A", other),
        ("A", heading),
        ("A", supplement),
        ("B", ordinal),
        ("B", subsection),
        ("C", other),
        (None, other),
        ("", section),
    )
    empty_paths = _RequestedPayloadPaths(frozenset(), frozenset(), frozenset())
    for group_id, root in queries:
        indexed = _select_requested_payload_paths(
            group_id=group_id,
            root_address=root,
            candidates=lambda: candidates,
            scope_index=scope_index,
        )
        assert indexed == _walked_paths(
            events,
            candidates,
            group_id=group_id,
            root=root,
        )
    assert counting.scans == 1
    assert len(queries) > 1

    section_paths = _select_requested_payload_paths(
        group_id="A",
        root_address=section,
        candidates=lambda: candidates,
        scope_index=scope_index,
    )
    assert section_paths == _RequestedPayloadPaths(
        frozenset({subsection}),
        frozenset({chapter}),
        frozenset({section, subsection}),
    )
    assert heading not in section_paths.scoped_roots
    assert ordinal not in section_paths.blocked
    assert sibling not in section_paths.blocked
    assert supplement not in section_paths.scoped_roots

    assert (
        _select_requested_payload_paths(
            group_id="A",
            root_address=other,
            candidates=lambda: candidates,
            scope_index=scope_index,
        )
        == empty_paths
    )
    assert _select_requested_payload_paths(
        group_id="C",
        root_address=other,
        candidates=lambda: candidates,
        scope_index=scope_index,
    ) == _RequestedPayloadPaths(
        frozenset(),
        frozenset({other}),
        frozenset({other}),
    )
    assert _select_requested_payload_paths(
        group_id="A",
        root_address=heading,
        candidates=lambda: candidates,
        scope_index=scope_index,
    ) == _RequestedPayloadPaths(
        frozenset(),
        frozenset({chapter, heading}),
        frozenset(),
    )
    assert counting.scans == 1
