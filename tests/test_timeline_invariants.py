"""Tests for timeline overlay invariant validators (Phase 7).

Uses synthetic ProvisionVersion and ProvisionTimeline objects — no corpus
data required.

Run:
    uv run pytest tests/test_timeline_invariants.py -v
"""

from __future__ import annotations

from typing import Any, Literal, cast

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
)
from lawvm.core.statute_facets import statute_title_address
from lawvm.core.provenance import ExpiryOverride
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_materialization import (
    _active_for_transparent_carrier,
    _build_active_child_overrides,
)
from lawvm.core.timeline_invariants import (
    TimelineInvariantViolation,
    check_all_timeline_invariants,
    check_all_timeline_invariants_typed,
    check_expiry_chain_preserved,
    check_no_overlapping_permanent_versions,
    check_replay_timeline_consistency,
    check_temporary_overlay_consistency,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _addr(*path: tuple[str, str]) -> LegalAddress:
    return LegalAddress(path=tuple(path))


def _pv(
    effective: str,
    *,
    enacted: str = "",
    operation_sequence: int = 0,
    expires: str = "",
    variant_kind: Literal["permanent", "temporary"] = "permanent",
    text: str = "content",
    content: IRNode | None = None,
    source: OperationSource | None = None,
    snapshot_ownership: str = "unresolved",
) -> ProvisionVersion:
    """Build a ProvisionVersion with sensible defaults."""
    if content is None and text:
        content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective=effective,
        enacted=enacted or effective,
        expires=expires,
        variant_kind=variant_kind,
        content=content,
        source=source,
        snapshot_ownership=snapshot_ownership,
        operation_sequence=operation_sequence,
    )


def _tl(address: LegalAddress, versions: list[ProvisionVersion]) -> ProvisionTimeline:
    return ProvisionTimeline(address=address, versions=versions)


def test_timeline_invariant_violation_freezes_detail_recursively() -> None:
    detail: dict[str, Any] = {"selection": {"candidates": ["a"]}}

    violation = TimelineInvariantViolation(
        kind="content_mismatch",
        section_label="1",
        address_path="section:1",
        message="content mismatch",
        detail=detail,
    )
    detail["selection"]["candidates"].append("mutated")

    assert violation.detail == {"selection": {"candidates": ("a",)}}
    frozen_detail = cast(Any, violation.detail)
    with pytest.raises(TypeError, match="immutable"):
        frozen_detail["extra"] = "blocked"


def _forged_pv(
    effective: str,
    *,
    expires: str,
    variant_kind: Literal["permanent", "temporary"] = "temporary",
) -> ProvisionVersion:
    """Construct a corrupted imported version without running post-init guards.

    Iter2 W5 H5 froze ``ProvisionVersion`` (``@dataclass(frozen=True,
    slots=True)``); the existing ``object.__new__(ProvisionVersion)``
    bypass already skips ``__init__`` and ``__post_init__``, so per-field
    assignment now must go through ``object.__setattr__`` to also bypass the
    frozen-instance guard. This is consistent with the helper's stated
    intent: forge a malformed instance past both the constructor and the
    immutability check so the typed invariant checker can be exercised.
    """
    version = object.__new__(ProvisionVersion)
    object.__setattr__(version, "effective", effective)
    object.__setattr__(version, "enacted", effective)
    object.__setattr__(version, "expires", expires)
    object.__setattr__(version, "variant_kind", variant_kind)
    object.__setattr__(version, "content", IRNode(kind=IRNodeKind.SECTION, label="1", text="forged"))
    object.__setattr__(version, "source", OperationSource(statute_id="test/forged"))
    object.__setattr__(version, "applicability", ())
    object.__setattr__(version, "content_hash", "")
    return version


# ---------------------------------------------------------------------------
# 1. check_no_overlapping_permanent_versions
# ---------------------------------------------------------------------------


def test_no_overlap_clean() -> None:
    """Two non-overlapping permanent versions produce no violations."""
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", text="v1"),
                _pv("2023-06-01", text="v2"),
            ],
        ),
    }
    violations = check_no_overlapping_permanent_versions(timelines)
    assert violations == []


def test_overlap_detected() -> None:
    """Two permanent versions with same effective AND enacted date flag a violation."""
    addr = _addr(("section", "2"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", enacted="2020-01-01", text="v1"),
                _pv("2020-01-01", enacted="2020-01-01", text="v2"),
            ],
        ),
    }
    violations = check_no_overlapping_permanent_versions(timelines)
    assert len(violations) == 1
    assert "2 permanent versions" in violations[0]
    assert "2020-01-01" in violations[0]
    assert "DUPLICATE_PERMANENT_VERSION_ROW" not in violations[0]


def test_identical_permanent_rows_downgraded_to_duplicate_kind() -> None:
    """Identical ledger rows are duplicate rows, not precedence ambiguity."""
    addr = _addr(("section", "2a"))
    source = OperationSource(statute_id="2020/100", enacted="2020-01-01")
    shared = _pv("2020-01-01", enacted="2020-01-01", text="same", source=source)
    timelines = {
        addr: _tl(
            addr,
            [
                shared,
                _pv("2020-01-01", enacted="2020-01-01", text="same", source=source),
            ],
        ),
    }
    violations = check_no_overlapping_permanent_versions(timelines)
    assert len(violations) == 1
    assert "DUPLICATE_PERMANENT_VERSION_ROW" in violations[0]

    typed = check_all_timeline_invariants_typed(
        IRNode(kind=IRNodeKind.BODY),
        timelines,
        "2024-01-01",
        families=("temporal_overlap", "replay_timeline_robust"),
    )
    assert typed == []


def test_same_effective_different_enacted_is_clean() -> None:
    """Same effective but different enacted dates are resolved by tie-breaking."""
    addr = _addr(("section", "3"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", enacted="2019-12-01", text="v1"),
                _pv("2020-01-01", enacted="2019-12-15", text="v2"),
            ],
        ),
    }
    violations = check_no_overlapping_permanent_versions(timelines)
    assert violations == []


def test_same_moment_distinct_operation_sequence_is_ordered_not_ambiguous() -> None:
    """Explicit source-program order resolves repeal-then-insert at one moment."""
    addr = _addr(("section", "3a"))
    source = OperationSource(statute_id="2020/100", enacted="2020-01-01")
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    enacted="2020-01-01",
                    operation_sequence=1,
                    text="",
                    source=source,
                ),
                _pv(
                    "2020-01-01",
                    enacted="2020-01-01",
                    operation_sequence=2,
                    text="later insert",
                    source=source,
                ),
            ],
        ),
    }

    assert check_no_overlapping_permanent_versions(timelines) == []


def test_operation_sequence_does_not_order_different_source_statutes() -> None:
    """Sequence is local to one source program, not precedence across acts."""
    addr = _addr(("section", "3b"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    enacted="2020-01-01",
                    operation_sequence=9,
                    text="first act",
                    source=OperationSource(
                        statute_id="2020/100",
                        enacted="2020-01-01",
                    ),
                ),
                _pv(
                    "2020-01-01",
                    enacted="2020-01-01",
                    operation_sequence=1,
                    text="second act",
                    source=OperationSource(
                        statute_id="2020/101",
                        enacted="2020-01-01",
                    ),
                ),
            ],
        ),
    }

    violations = check_no_overlapping_permanent_versions(timelines)

    assert len(violations) == 1
    assert "ambiguous precedence" in violations[0]


# ---------------------------------------------------------------------------
# 2. check_temporary_overlay_consistency
# ---------------------------------------------------------------------------


def test_temporary_overlay_valid() -> None:
    """One permanent + one temporary with proper expires produces no violations."""
    addr = _addr(("section", "4"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", text="permanent base"),
                _pv("2022-01-01", expires="2023-12-31", variant_kind="temporary", text="temporary overlay"),
            ],
        ),
    }
    violations = check_temporary_overlay_consistency(timelines)
    assert violations == []


def test_temporary_no_expires() -> None:
    """Temporary version without expires date is a valid unknown-expiry carrier."""
    src = OperationSource(statute_id="2022/100", enacted="2022-01-01")
    ver = _pv("2022-01-01", variant_kind="temporary", text="temp", expires="", source=src)
    assert ver.variant_kind == "temporary"
    assert ver.expires == ""


def test_temporary_expires_before_effective() -> None:
    """Temporary with expires < effective is caught at construction time."""
    import pytest

    with pytest.raises(ValueError, match="expires.*before effective"):
        _pv("2022-06-01", expires="2022-01-01", variant_kind="temporary", text="backwards")


def test_typed_temporary_bad_interval_is_not_overlap() -> None:
    """Corrupt imported temporaries should not be classified as real overlaps."""
    addr = _addr(("section", "6"))
    timelines = {addr: _tl(addr, [_forged_pv("2022-06-01", expires="2022-01-01")])}

    typed = check_all_timeline_invariants_typed(
        IRNode(kind=IRNodeKind.BODY, children=()),
        timelines,
        "2025-01-01",
    )

    assert any(v.kind == "temporary_bad_interval" for v in typed)
    assert all(v.kind != "temporary_overlap" for v in typed)


def test_temporary_overlap() -> None:
    """Two temporaries at same address with overlapping ranges produce a violation."""
    addr = _addr(("section", "7"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2022-01-01", expires="2023-06-01", variant_kind="temporary", text="temp1"),
                _pv("2023-01-01", expires="2024-01-01", variant_kind="temporary", text="temp2"),
            ],
        ),
    }
    violations = check_temporary_overlay_consistency(timelines)
    assert len(violations) == 1
    assert "overlapping" in violations[0]


def test_temporary_non_overlapping_is_clean() -> None:
    """Two non-overlapping temporaries produce no violations."""
    addr = _addr(("section", "8"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", expires="2020-12-31", variant_kind="temporary", text="temp1"),
                _pv("2021-06-01", expires="2022-06-01", variant_kind="temporary", text="temp2"),
            ],
        ),
    }
    violations = check_temporary_overlay_consistency(timelines)
    assert violations == []


# ---------------------------------------------------------------------------
# 3. check_expiry_chain_preserved
# ---------------------------------------------------------------------------


def test_expiry_chain_monotonic_is_clean() -> None:
    """A properly monotonic expiry chain produces no violations."""
    addr = _addr(("section", "9"))
    src = OperationSource(
        statute_id="2020/100",
        expires="2022-12-31",
        expires_original="2021-12-31",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2021/200",
                new_expires="2022-12-31",
            ),
        ),
    )
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    expires="2022-12-31",
                    variant_kind="temporary",
                    text="extended",
                    source=src,
                ),
            ],
        ),
    }
    violations = check_expiry_chain_preserved(timelines)
    assert violations == []


def test_expiry_chain_non_monotonic() -> None:
    """A chain where a later extension has an earlier expiry flags a violation."""
    addr = _addr(("section", "10"))
    src = OperationSource(
        statute_id="2020/100",
        expires="2022-06-30",
        expires_original="2021-12-31",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2021/200",
                new_expires="2023-12-31",
            ),
            ExpiryOverride(
                source_statute_id="2022/300",
                new_expires="2022-06-30",  # earlier than previous!
            ),
        ),
    )
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    expires="2022-06-30",
                    variant_kind="temporary",
                    text="regressed",
                    source=src,
                ),
            ],
        ),
    }
    violations = check_expiry_chain_preserved(timelines)
    assert len(violations) == 1
    assert "not monotonically increasing" in violations[0]


def test_expiry_chain_empty_new_expires() -> None:
    """A chain entry with empty new_expires flags a violation."""
    addr = _addr(("section", "11"))
    src = OperationSource(
        statute_id="2020/100",
        expires="2021-12-31",
        expires_original="2021-12-31",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2021/200",
                new_expires="",
            ),
        ),
    )
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    expires="2021-12-31",
                    variant_kind="temporary",
                    text="missing",
                    source=src,
                ),
            ],
        ),
    }
    violations = check_expiry_chain_preserved(timelines)
    assert len(violations) == 1
    assert "empty new_expires" in violations[0]


def test_expiry_chain_skipped_when_no_chain_field() -> None:
    """Standard OperationSource without expiry_chain is silently skipped."""
    addr = _addr(("section", "12"))
    src = OperationSource(
        statute_id="2020/100",
        expires="2022-12-31",
    )
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", expires="2022-12-31", variant_kind="temporary", text="no chain", source=src),
            ],
        ),
    }
    violations = check_expiry_chain_preserved(timelines)
    assert violations == []


# ---------------------------------------------------------------------------
# 4. check_replay_timeline_consistency
# ---------------------------------------------------------------------------


def test_replay_timeline_consistency_clean() -> None:
    """Matching IR and timelines produce no violations."""
    section = IRNode(kind=IRNodeKind.SECTION, label="1", text="Hello world")
    body = IRNode(kind=IRNodeKind.BODY, children=(section,))
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    text="Hello world",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Hello world"),
                ),
            ],
        ),
    }
    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    assert violations == []


def test_replay_timeline_ir_without_timeline() -> None:
    """IR node present but no timeline entry flags a violation."""
    section = IRNode(kind=IRNodeKind.SECTION, label="99", text="orphan")
    body = IRNode(kind=IRNodeKind.BODY, children=(section,))
    addr_99 = _addr(("section", "99"))
    # Empty timelines — no entry for section 99
    timelines: dict[LegalAddress, ProvisionTimeline] = {}
    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    assert any("IR_WITHOUT_TIMELINE" in v for v in violations)


def test_insert_payload_descendant_is_accounted_as_ancestor_owned() -> None:
    """An INSERT parent owns its exact child surface until a child op lands."""
    child = IRNode(kind=IRNodeKind.SECTION, label="2A", text="inserted child")
    parent = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(child,),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(parent,))
    parent_address = _addr(("part", "PART I"))
    timelines = {
        parent_address: _tl(
            parent_address,
            [
                _pv(
                    "2024-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2024/1"),
                )
            ],
        ),
    }

    string_rows = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert any("ANCESTOR_OWNED_INSERT_DESCENDANT" in row for row in string_rows)
    assert not any("IR_WITHOUT_TIMELINE" in row for row in string_rows)
    observation = next(
        row for row in typed if row.kind == "ancestor_owned_insert_descendant"
    )
    assert observation.address_path == "part:PART I/section:2A"
    assert observation.detail["ancestor_address"] == "part:PART I"
    assert observation.detail["ownership"] == "ancestor_owned_insert_payload"
    assert not any(row.kind == "ir_without_timeline" for row in typed)


def test_insert_payload_descendant_through_transparent_carrier_is_ancestor_owned() -> None:
    """Anonymous enacted carriers do not erase parent-owned child evidence."""
    child = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="inserted child")
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.P1GROUP, children=(child,)),),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(parent,))
    parent_address = _addr(("section", "1"))
    timelines = {
        parent_address: _tl(
            parent_address,
            [
                _pv(
                    "2024-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2024/transparent"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    owned = [
        row
        for row in typed
        if row.kind == "ancestor_owned_insert_descendant"
        and row.address_path == "section:1/paragraph:1"
    ]
    assert owned
    assert not any(
        row.kind == "ir_without_timeline"
        and row.address_path == "section:1/paragraph:1"
        for row in typed
    )


def test_insert_payload_descendant_ownership_stays_unresolved_when_carrier_is_ambiguous() -> None:
    """Transparent traversal must not turn duplicate children into first-match authority."""
    first = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="first")
    second = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="second")
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.P1GROUP, children=(first,)),
            IRNode(kind=IRNodeKind.P1GROUP, children=(second,)),
        ),
    )
    body = IRNode(kind=IRNodeKind.BODY, children=(parent,))
    parent_address = _addr(("section", "1"))
    timelines = {
        parent_address: _tl(
            parent_address,
            [
                _pv(
                    "2024-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2024/ambiguous"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert not any(row.kind == "ancestor_owned_insert_descendant" for row in typed)
    assert any(
        row.kind == "ir_without_timeline"
        and row.address_path == "section:1/paragraph:1"
        for row in typed
    )


def test_insert_payload_descendant_ownership_requires_structural_equality() -> None:
    """A stale child is not excused by a text-only ancestor ownership claim."""
    payload_child = IRNode(kind=IRNodeKind.SECTION, label="2A", text="source child")
    parent = IRNode(
        kind=IRNodeKind.PART,
        label="PART I",
        children=(payload_child,),
    )
    stale_child = IRNode(kind=IRNodeKind.SECTION, label="2A", text="stale child")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.PART, label="PART I", children=(stale_child,)),),
    )
    parent_address = _addr(("part", "PART I"))
    timelines = {
        parent_address: _tl(
            parent_address,
            [
                _pv(
                    "2024-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2024/1"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert any(row.kind == "ir_without_timeline" for row in typed)
    assert not any(row.kind == "ancestor_owned_insert_descendant" for row in typed)


def test_replay_timeline_timeline_without_ir() -> None:
    """Active timeline version but missing from IR flags a violation."""
    body = IRNode(kind=IRNodeKind.BODY, children=())
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", text="should be present"),
            ],
        ),
    }
    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    assert any("TIMELINE_WITHOUT_IR" in v for v in violations)


def test_replay_timeline_tombstone_not_flagged() -> None:
    """Tombstone (repealed) timeline entries are not flagged as missing from IR."""
    body = IRNode(kind=IRNodeKind.BODY, children=())
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", text="", content=None),  # tombstone
            ],
        ),
    }
    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    assert not any("TIMELINE_WITHOUT_IR" in v for v in violations)


def test_replay_timeline_consistency_flags_nested_section_content_mismatch() -> None:
    """Chapter-nested section mismatches should still be reported."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="2", text="IR text"),),
            ),
        ),
    )
    addr = _addr(("chapter", "1"), ("section", "2"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    text="timeline text",
                    content=IRNode(kind=IRNodeKind.SECTION, label="2", text="timeline text"),
                ),
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")

    assert any("CONTENT_MISMATCH" in v for v in violations)


def test_replay_timeline_consistency_flags_same_source_descendant_shadow() -> None:
    """Same-source selected descendant text must survive materialization."""
    source = OperationSource(statute_id="2022/1029")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="32",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="new first"),
                    IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="stale second"),
                ),
            ),
        ),
    )
    section_addr = _addr(("section", "32"))
    subsection_addr = _addr(("section", "32"), ("subsection", "2"))
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="32",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="new first"),
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="stale second"),
                        ),
                    ),
                    source=source,
                )
            ],
        ),
        subsection_addr: _tl(
            subsection_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        text="authoritative second",
                    ),
                    source=source,
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")

    assert any("SAME_SOURCE_DESCENDANT_SHADOW" in v for v in violations)
    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")
    violation = next(v for v in typed if v.kind == "same_source_descendant_shadow")
    assert violation.address_path == "section:32/subsection:2"
    assert violation.detail["ancestor_address"] == "section:32"
    assert violation.detail["source_statute"] == "2022/1029"


def test_same_source_shadow_ignores_newer_rooted_schedule_child_overlay() -> None:
    """A later rooted schedule child explains a parent snapshot text delta."""

    source = OperationSource(statute_id="uk/overlay/1")
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="SCHEDULE 1",
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="9",
                text="parent",
                children=(IRNode(kind=IRNodeKind.ITEM, label="c", text="new child"),),
            ),
        ),
    )
    body = IRStatute(
        statute_id="uk/overlay/1",
        title="",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(schedule,),
    )
    parent_addr = LegalAddress(path=(("schedule", "SCHEDULE 1"),))
    paragraph_addr = LegalAddress(
        path=(("schedule", "SCHEDULE 1"), ("paragraph", "9")),
    )
    rooted_item_addr = LegalAddress(
        path=(("schedule", "SCHEDULE 1"), ("paragraph", "9"), ("item", "c")),
        root="supplements",
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2021-01-01",
                    operation_sequence=1,
                    content=IRNode(
                        kind=IRNodeKind.SCHEDULE,
                        label="SCHEDULE 1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.PARAGRAPH,
                                label="9",
                                text="parent",
                                children=(
                                    IRNode(
                                        kind=IRNodeKind.ITEM,
                                        label="c",
                                        text="old child",
                                    ),
                                ),
                            ),
                        ),
                    ),
                    source=source,
                ),
            ],
        ),
        paragraph_addr: _tl(
            paragraph_addr,
            [
                _pv(
                    "2021-01-01",
                    operation_sequence=1,
                    content=IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="9",
                        text="parent",
                        children=(IRNode(kind=IRNodeKind.ITEM, label="c", text="old child"),),
                    ),
                    source=source,
                ),
            ],
        ),
        rooted_item_addr: _tl(
            rooted_item_addr,
            [
                _pv(
                    "2021-01-01",
                    operation_sequence=2,
                    content=IRNode(kind=IRNodeKind.ITEM, label="c", text="new child"),
                    source=source,
                ),
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2022-01-01")

    assert not any(
        violation.kind == "same_source_descendant_shadow"
        and violation.address_path == "schedule:SCHEDULE 1/paragraph:9"
        for violation in typed
    )


def test_replay_timeline_consistency_flags_active_descendant_negative_space() -> None:
    """Active descendant state must be addressable or text-present in its ancestor."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="10", text="section intro"),),
    )
    section_addr = _addr(("section", "10"))
    item_addr = _addr(("section", "10"), ("subsection", "1"), ("item", "1"))
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="section intro"),
                )
            ],
        ),
        item_addr: _tl(
            item_addr,
            [
                _pv(
                    "2021-01-01",
                    content=IRNode(kind=IRNodeKind.ITEM, label="1", text="missing item text"),
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")

    assert any("ACTIVE_DESCENDANT_NOT_MATERIALIZED" in v for v in violations)
    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")
    violation = next(v for v in typed if v.kind == "active_descendant_not_materialized")
    assert violation.address_path == "section:10/subsection:1/item:1"
    assert violation.detail["ancestor_address"] == "section:10"
    assert violation.detail["timeline_preview"] == "missing item text"
    assert violation.detail["ancestor_materialized_preview"] == "section intro"


def test_repealed_parent_masks_historical_descendant_negative_space() -> None:
    """A selected parent repeal owns older child disappearance in the PIT tree."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2022-01-01",
                    text="",
                    content=None,
                    source=OperationSource(statute_id="2022/repeal"),
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="historical child",
                    ),
                    source=OperationSource(statute_id="2020/base"),
                )
            ],
        ),
    }

    body = IRNode(kind=IRNodeKind.BODY, children=())

    legacy = check_replay_timeline_consistency(body, timelines, "2023-01-01")
    typed = check_all_timeline_invariants_typed(body, timelines, "2023-01-01")

    assert not any("ACTIVE_DESCENDANT_NOT_MATERIALIZED" in row for row in legacy)
    assert not any(
        violation.kind == "active_descendant_not_materialized"
        for violation in typed
    )


def test_repealed_parent_does_not_mask_newer_descendant() -> None:
    """A child effective after the parent repeal remains an actionable residual."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2022-01-01",
                    text="",
                    content=None,
                    source=OperationSource(statute_id="2022/repeal"),
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="post-repeal child",
                    ),
                    source=OperationSource(statute_id="2023/child"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(
        IRNode(kind=IRNodeKind.BODY, children=()),
        timelines,
        "2024-01-01",
    )

    assert any(
        violation.kind == "active_descendant_not_materialized"
        for violation in typed
    )


def test_complete_parent_snapshot_owns_absent_older_descendant() -> None:
    """A typed complete parent replacement may intentionally remove old child state."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    parent_source = OperationSource(statute_id="2022/1", effective="2022-01-01")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="10", text="new parent"),),
    )
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        text="new parent",
        attrs={
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [_pv("2022-01-01", content=parent, source=parent_source, snapshot_ownership="complete_subtree")],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2021-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="superseded child",
                    ),
                    source=parent_source,
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2023-01-01")
    typed = check_all_timeline_invariants_typed(body, timelines, "2023-01-01")

    assert not any("ACTIVE_DESCENDANT_NOT_MATERIALIZED" in v for v in violations)
    assert not any("TIMELINE_WITHOUT_IR" in v for v in violations)
    assert not any(v.kind == "active_descendant_not_materialized" for v in typed)
    assert not any(v.kind == "timeline_without_ir" for v in typed)
    assert not any(v.kind == "same_source_descendant_shadow" for v in typed)


def test_materialization_routes_transparent_carrier_descendant_without_duplication() -> None:
    """An unlabeled list-intro carrier must not duplicate a flat child address."""

    child_addr = _addr(
        ("section", "10"),
        ("paragraph", "2"),
        ("subparagraph", "2"),
    )
    paragraph_addr = _addr(("section", "10"), ("paragraph", "2"))
    section_addr = _addr(("section", "10"))
    nested_child = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        label="2",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="old child"),),
    )
    carrier = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        children=(
            IRNode(kind=IRNodeKind.INTRO, text="list introduction:"),
            IRNode(kind=IRNodeKind.SUBPARAGRAPH, text="— bullet"),
            nested_child,
        ),
    )
    paragraph = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="2",
        children=(IRNode(kind=IRNodeKind.NUM, text="2."), carrier),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        children=(paragraph,),
    )
    base = IRStatute(
        statute_id="synthetic/transparent-carrier",
        title="",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    updated_child = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        label="2",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="new child"),),
    )
    timelines = {
        section_addr: _tl(section_addr, [_pv("2020-01-01", content=section)]),
        paragraph_addr: _tl(paragraph_addr, [_pv("2020-01-01", content=paragraph)]),
        child_addr: _tl(child_addr, [_pv("2021-01-01", content=updated_child)]),
    }

    materialized = materialize_pit_ex(
        timelines,
        "2022-01-01",
        base=base,
    ).statute
    materialized_paragraph = materialized.body.children[0].children[0]
    direct_labeled = [
        child
        for child in materialized_paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH and child.label == "2"
    ]
    carriers = [
        child
        for child in materialized_paragraph.children
        if child.kind is IRNodeKind.SUBPARAGRAPH and child.label is None
    ]
    assert direct_labeled == []
    assert len(carriers) == 1
    nested_matches = [
        child
        for child in carriers[0].children
        if child.kind is IRNodeKind.SUBPARAGRAPH and child.label == "2"
    ]
    assert len(nested_matches) == 1
    assert nested_matches[0].children[0].text == "new child"

    consistency = check_replay_timeline_consistency(
        materialized,
        timelines,
        "2022-01-01",
    )
    assert not any("TIMELINE_WITHOUT_IR" in item for item in consistency)
    assert not any("ACTIVE_DESCENDANT_NOT_MATERIALIZED" in item for item in consistency)


def test_transparent_carrier_candidate_index_matches_full_active_scan() -> None:
    """The candidate index is only a narrowing pass, never a new selector."""

    parent_address = _addr(("section", "10"), ("paragraph", "2"))
    unique_carrier = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        children=(
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="carrier child"),),
            ),
        ),
    )
    ambiguous_carrier = IRNode(
        kind=IRNodeKind.SUBPARAGRAPH,
        children=(
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="duplicate child"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBPARAGRAPH,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="second duplicate"),),
            ),
        ),
    )
    selected_child = _addr(
        ("section", "10"),
        ("paragraph", "2"),
        ("subparagraph", "2"),
    )
    outside_child = _addr(
        ("section", "11"),
        ("paragraph", "2"),
        ("subparagraph", "2"),
    )
    ordinal_child = LegalAddress(
        path=selected_child.path,
        ordinals=((len(selected_child.path) - 1, 2),),
    )
    active: dict[LegalAddress, IRNode | None] = {
        selected_child: IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2"),
        outside_child: IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2"),
        ordinal_child: IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2"),
    }

    reference = _active_for_transparent_carrier(
        unique_carrier,
        parent_address,
        active,
    )
    indexed = _active_for_transparent_carrier(
        unique_carrier,
        parent_address,
        active,
        active_child_overrides=_build_active_child_overrides(active),
    )
    ambiguous_reference = _active_for_transparent_carrier(
        ambiguous_carrier,
        parent_address,
        active,
    )
    ambiguous_indexed = _active_for_transparent_carrier(
        ambiguous_carrier,
        parent_address,
        active,
        active_child_overrides=_build_active_child_overrides(active),
    )

    assert indexed == reference == {selected_child: active[selected_child]}
    assert ambiguous_indexed == ambiguous_reference == {}


def test_complete_parent_snapshot_does_not_mask_newer_descendant() -> None:
    """A child amendment after a complete parent snapshot remains actionable."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        text="new parent",
        attrs={
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="10", text="new parent"),),
    )
    timelines = {
        parent_addr: _tl(parent_addr, [_pv("2022-01-01", content=parent, snapshot_ownership="complete_subtree")]),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="newer child",
                    ),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2024-01-01")

    assert any(v.kind == "active_descendant_not_materialized" for v in typed)


def test_complete_parent_snapshot_does_not_mask_equal_date_other_source_child() -> None:
    """An equal-date cross-source child remains an unresolved precedence lane."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        text="new parent",
        attrs={
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="10", text="new parent"),),
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2022-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2022/parent"),
                    operation_sequence=2,
                    snapshot_ownership="complete_subtree",
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2022-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="other-source child",
                    ),
                    source=OperationSource(statute_id="2022/child"),
                    operation_sequence=1,
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2023-01-01")

    assert any(v.kind == "active_descendant_not_materialized" for v in typed)


def test_complete_parent_snapshot_checker_matches_materialized_projection() -> None:
    """The invariant exemption follows the real PIT materializer's masking."""
    parent_addr = _addr(("section", "10"))
    child_addr = _addr(("section", "10"), ("subsection", "1"))
    parent_source = OperationSource(statute_id="2022/parent", effective="2022-01-01")
    base = IRStatute(
        statute_id="test/complete-parent-invariant-projection",
        title="Complete parent invariant projection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="10",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="old base child"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="old base sibling"),
                    ),
                ),
            ),
        ),
    )
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="10",
        attrs={
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="replacement sibling"),),
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [_pv("2022-01-01", content=parent, source=parent_source, snapshot_ownership="complete_subtree")],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2021-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="old child timeline",
                    ),
                    source=OperationSource(statute_id="2021/child", effective="2021-01-01"),
                )
            ],
        ),
    }

    materialized = materialize_pit_ex(timelines, "2023-01-01", base=base).statute
    section = materialized.body.children[0]
    assert [child.label for child in section.children if child.kind == IRNodeKind.SUBSECTION] == ["2"]

    typed = check_all_timeline_invariants_typed(materialized, timelines, "2023-01-01")

    assert not any(
        violation.address_path == "section:10/subsection:1"
        and violation.kind
        in {"timeline_without_ir", "active_descendant_not_materialized", "same_source_descendant_shadow"}
        for violation in typed
    )


def test_complete_definition_parent_snapshot_masks_equal_date_child() -> None:
    """A typed same-source subsection snapshot owns an omitted definition child."""

    parent_addr = _addr(("section", "10"), ("subsection", "2"))
    child_addr = _addr(
        ("section", "10"),
        ("subsection", "2"),
        ("paragraph", "c"),
    )
    source = OperationSource(statute_id="2022/effect", effective="2022-01-01")
    parent = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={
            "source_definition_list_class": "Definition",
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                text="relevant failure means—",
                attrs={"definition_term": "relevant failure"},
                children=(
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        text="a retained child",
                        attrs={
                            "definition_term": "relevant failure",
                            "definition_child_label": "a",
                        },
                    ),
                ),
            ),
        ),
    )
    base = IRStatute(
        statute_id="test/definition-parent",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="10",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="2",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.PARAGRAPH,
                                    label="c",
                                    text="old definition child",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [_pv("2022-01-01", content=parent, source=source, operation_sequence=2, snapshot_ownership="complete_subtree")],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2022-01-01",
                    content=IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="c",
                        text="old definition child",
                    ),
                    source=source,
                    operation_sequence=1,
                )
            ],
        ),
    }

    materialized = materialize_pit_ex(timelines, "2023-01-01", base=base).statute
    typed = check_all_timeline_invariants_typed(materialized, timelines, "2023-01-01")

    assert not any(
        violation.address_path == "section:10/subsection:2/paragraph:c"
        and violation.kind
        in {"timeline_without_ir", "active_descendant_not_materialized", "same_source_descendant_shadow"}
        for violation in typed
    )


def test_complete_definition_parent_snapshot_does_not_mask_equal_date_other_source() -> None:
    """An equal-date child from another source remains an unresolved lane."""

    parent_addr = _addr(("section", "10"), ("subsection", "2"))
    child_addr = _addr(
        ("section", "10"),
        ("subsection", "2"),
        ("paragraph", "c"),
    )
    parent = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        attrs={
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        },
        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text="retained"),),
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2022-01-01",
                    content=parent,
                    source=OperationSource(statute_id="2022/parent"),
                    operation_sequence=2,
                    snapshot_ownership="complete_subtree",
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2022-01-01",
                    content=IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="c",
                        text="other-source child",
                    ),
                    source=OperationSource(statute_id="2022/child"),
                    operation_sequence=1,
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(
        IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="10",
                    children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2"),),
                ),
            ),
        ),
        timelines,
        "2023-01-01",
    )

    assert any(
        violation.address_path == "section:10/subsection:2/paragraph:c"
        and violation.kind == "active_descendant_not_materialized"
        for violation in typed
    )


def test_lower_parent_snapshot_masks_older_descendant_like_materializer() -> None:
    """A newer subsection snapshot owns an older paragraph it no longer carries."""

    parent_addr = _addr(("section", "10"), ("subsection", "1"))
    child_addr = _addr(
        ("section", "10"),
        ("subsection", "1"),
        ("paragraph", "a"),
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="10",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new subsection",
                    ),
                ),
            ),
        ),
    )
    parent_source = OperationSource(statute_id="2024/parent", effective="2024-01-01")
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2024-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new subsection",
                    ),
                    source=parent_source,
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="a",
                        text="old paragraph",
                    ),
                    source=OperationSource(statute_id="2023/child", effective="2023-01-01"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert not any(
        violation.address_path == "section:10/subsection:1/paragraph:a"
        and violation.kind
        in {"active_descendant_not_materialized", "same_source_descendant_shadow"}
        for violation in typed
    )


def test_lower_parent_snapshot_does_not_mask_newer_descendant() -> None:
    """A child amended after a subsection snapshot remains independently actionable."""

    parent_addr = _addr(("section", "10"), ("subsection", "1"))
    child_addr = _addr(
        ("section", "10"),
        ("subsection", "1"),
        ("paragraph", "a"),
    )
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="10",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new subsection",
                    ),
                ),
            ),
        ),
    )
    timelines = {
        parent_addr: _tl(
            parent_addr,
            [
                _pv(
                    "2024-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new subsection",
                    ),
                    source=OperationSource(statute_id="2024/parent", effective="2024-01-01"),
                )
            ],
        ),
        child_addr: _tl(
            child_addr,
            [
                _pv(
                    "2025-01-01",
                    content=IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label="a",
                        text="new paragraph",
                    ),
                    source=OperationSource(statute_id="2025/child", effective="2025-01-01"),
                )
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(body, timelines, "2026-01-01")

    assert any(
        violation.address_path == "section:10/subsection:1/paragraph:a"
        and violation.kind == "active_descendant_not_materialized"
        for violation in typed
    )


def test_replay_timeline_consistency_accepts_composed_active_descendant_text() -> None:
    """A descendant timeline can be represented by ancestor text projection."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="10",
                text="section intro missing item text",
            ),
        ),
    )
    section_addr = _addr(("section", "10"))
    item_addr = _addr(("section", "10"), ("subsection", "1"), ("item", "1"))
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="10",
                        text="section intro missing item text",
                    ),
                )
            ],
        ),
        item_addr: _tl(
            item_addr,
            [
                _pv(
                    "2021-01-01",
                    content=IRNode(kind=IRNodeKind.ITEM, label="1", text="missing item text"),
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert not any("ACTIVE_DESCENDANT_NOT_MATERIALIZED" in v for v in violations)
    assert all(v.kind != "active_descendant_not_materialized" for v in typed)


def test_replay_timeline_consistency_allows_different_source_descendant_overlay() -> None:
    """A later/different-source descendant can intentionally diverge from ancestor text."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="32",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="ancestor text"),
                ),
            ),
        ),
    )
    section_addr = _addr(("section", "32"))
    subsection_addr = _addr(("section", "32"), ("subsection", "2"))
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="32",
                        children=(
                            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="ancestor text"),
                        ),
                    ),
                    source=OperationSource(statute_id="2020/1"),
                )
            ],
        ),
        subsection_addr: _tl(
            subsection_addr,
            [
                _pv(
                    "2023-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        text="later descendant text",
                    ),
                    source=OperationSource(statute_id="2023/1"),
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")

    assert not any("SAME_SOURCE_DESCENDANT_SHADOW" in v for v in violations)
    assert all(v.kind != "same_source_descendant_shadow" for v in typed)


def test_replay_timeline_consistency_understands_supplement_roots() -> None:
    """Top-level supplements must be visible to replay/timeline consistency checks."""
    statute = IRStatute(
        statute_id="test/supplement",
        title="Supplement invariant test",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
        supplements=(IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Schedule text"),),
    )
    addr = _addr(("schedule", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv(
                    "2020-01-01",
                    text="Schedule text",
                    content=IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="Schedule text"),
                ),
            ],
        ),
    }

    violations = check_replay_timeline_consistency(statute, timelines, "2025-01-01")
    assert violations == []


def test_replay_timeline_consistency_preserves_ambiguous_scope_note() -> None:
    """Omitted required scope should be surfaced explicitly, not collapsed."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="England text"),),
    )
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    variant_kind="permanent",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", text="England text"),
                    applicability=[
                        ScopePredicate(
                            dimension="territory",
                            includes=frozenset({"England"}),
                        )
                    ],
                ),
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    assert any("ambiguous_missing_scope" in v for v in violations)

    typed = check_all_timeline_invariants_typed(body, timelines, "2025-01-01")
    violation = next(v for v in typed if v.kind == "ir_without_timeline")
    assert violation.detail["selection_status"] == "ambiguous_missing_scope"


# ---------------------------------------------------------------------------
# 5. check_all_timeline_invariants (aggregate)
# ---------------------------------------------------------------------------


def test_all_invariants_clean() -> None:
    """A well-formed timeline + matching IR produces no violations."""
    section = IRNode(kind=IRNodeKind.SECTION, label="1", text="content")
    body = IRNode(kind=IRNodeKind.BODY, children=(section,))
    addr = _addr(("section", "1"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", text="content", content=IRNode(kind=IRNodeKind.SECTION, label="1", text="content")),
            ],
        ),
    }
    violations = check_all_timeline_invariants(body, timelines, "2025-01-01")
    assert violations == []


def test_all_invariants_catches_multiple_issues() -> None:
    """Aggregate check finds violations from multiple sub-checks."""
    body = IRNode(kind=IRNodeKind.BODY, children=())

    addr1 = _addr(("section", "1"))
    addr2 = _addr(("section", "2"))

    timelines = {
        # addr1: two overlapping temporaries (both valid construction)
        addr1: _tl(
            addr1,
            [
                _pv("2020-01-01", variant_kind="temporary", text="temp1", expires="2022-12-31"),
                _pv("2021-01-01", variant_kind="temporary", text="temp2", expires="2023-12-31"),
            ],
        ),
        # addr2: active version but missing from IR
        addr2: _tl(
            addr2,
            [
                _pv("2020-01-01", text="missing from ir"),
            ],
        ),
    }

    violations = check_all_timeline_invariants(body, timelines, "2025-01-01")
    assert len(violations) >= 2
    assert any("overlap" in v.lower() or "temporary" in v.lower() for v in violations)
    assert any("TIMELINE_WITHOUT_IR" in v for v in violations)


def test_typed_invariants_classify_without_string_prefix_guessing() -> None:
    """Typed invariant output should preserve the real invariant kind."""
    addr = _addr(("section", "13"))
    timelines = {
        addr: _tl(
            addr,
            [
                _pv("2020-01-01", variant_kind="temporary", expires="2022-12-31", text="temp1"),
                _pv("2021-01-01", variant_kind="temporary", expires="2023-12-31", text="temp2"),
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(
        IRNode(kind=IRNodeKind.BODY, children=()),
        timelines,
        "2025-01-01",
    )

    assert any(v.kind == "temporary_overlap" for v in typed)
    assert all(v.kind != "content_mismatch" for v in typed)


def test_replay_timeline_skips_statute_title_facet_carrier() -> None:
    body = IRNode(kind=IRNodeKind.BODY, children=())
    title_addr = statute_title_address()
    timelines = {
        title_addr: _tl(
            title_addr,
            [
                _pv(
                    "2020-01-01",
                    text="Law title",
                    content=IRNode(kind=IRNodeKind.HEADING, text="Law title"),
                ),
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    typed = check_all_timeline_invariants_typed(
        body,
        timelines,
        "2025-01-01",
        families=(
            "temporal_overlap",
            "temporary_overlay",
            "expiry_chain",
            "replay_timeline_robust",
        ),
    )

    assert violations == []
    assert typed == []


def test_robust_profile_filters_negative_space_materialization_variants() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="10", text="section intro"),),
    )
    section_addr = _addr(("section", "10"))
    item_addr = _addr(("section", "10"), ("subsection", "1"), ("item", "1"))
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="10", text="section intro"),
                )
            ],
        ),
        item_addr: _tl(
            item_addr,
            [
                _pv(
                    "2021-01-01",
                    content=IRNode(kind=IRNodeKind.ITEM, label="1", text="missing item text"),
                )
            ],
        ),
    }

    robust = check_all_timeline_invariants_typed(
        body,
        timelines,
        "2025-01-01",
        families=(
            "temporal_overlap",
            "temporary_overlay",
            "expiry_chain",
            "replay_timeline_robust",
        ),
    )
    full = check_all_timeline_invariants_typed(
        body,
        timelines,
        "2025-01-01",
        families=(
            "temporal_overlap",
            "temporary_overlay",
            "expiry_chain",
            "replay_timeline",
        ),
    )

    assert all(v.kind != "active_descendant_not_materialized" for v in robust)
    assert any(v.kind == "active_descendant_not_materialized" for v in full)


def test_replay_timeline_accepts_path_resolved_subsection_without_address_index() -> None:
    """Subsection text may exist in-tree without a flat addressed-node entry."""
    section_addr = _addr(("section", "16"))
    subsection_addr = _addr(("section", "16"), ("subsection", "1"))
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="16",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="Päätettyään avustuksen tai lainan myöntämisestä",
                    ),
                ),
            ),
        ),
    )
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="16", text=""),
                )
            ],
        ),
        subsection_addr: _tl(
            subsection_addr,
            [
                _pv(
                    "2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="Päätettyään avustuksen tai lainan myöntämisestä",
                    ),
                )
            ],
        ),
    }

    violations = check_replay_timeline_consistency(body, timelines, "2025-01-01")
    typed = check_all_timeline_invariants_typed(
        body,
        timelines,
        "2025-01-01",
        families=(
            "temporal_overlap",
            "temporary_overlay",
            "expiry_chain",
            "replay_timeline",
        ),
    )

    assert violations == []
    assert typed == []


def test_replay_timeline_ignores_parent_snapshot_mismatch_from_newer_child_overlay() -> None:
    """A newer child snapshot is an expected parent materialization overlay."""
    section_addr = _addr(("section", "16"))
    subsection_addr = _addr(("section", "16"), ("subsection", "1"))
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="16",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new child",
                    ),
                ),
            ),
        ),
    )
    timelines = {
        section_addr: _tl(
            section_addr,
            [
                _pv(
                    "2020-01-01",
                    operation_sequence=0,
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="16",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                text="old child",
                            ),
                        ),
                    ),
                ),
            ],
        ),
        subsection_addr: _tl(
            subsection_addr,
            [
                _pv(
                    "2021-01-01",
                    operation_sequence=1,
                    content=IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        text="new child",
                    ),
                ),
            ],
        ),
    }

    typed = check_all_timeline_invariants_typed(
        body,
        timelines,
        "2025-01-01",
        families=("replay_timeline_robust",),
    )

    assert typed == []


def test_typed_violation_from_address_uses_typed_section_helper() -> None:
    """_typed_violation_from_address derives section_label from the typed
    address (via _section_label_from_address), not a str()+regex roundtrip."""
    from lawvm.core.timeline_invariants import (
        _section_label_from_address,
        _typed_violation_from_address,
    )

    # Section nested under a chapter: the section-kind label is selected.
    address = _addr(("chapter", "5"), ("section", "12"))
    violation = _typed_violation_from_address(
        kind="overlapping_permanent",
        address=address,
        message=f"{address}: ambiguous",
    )
    assert violation.section_label == "12"
    assert violation.section_label == _section_label_from_address(address)
    assert violation.address_path == str(address)

    # Section descendant: still resolves to the section, not the leaf item.
    descendant = _addr(("section", "9"), ("subsection", "1"), ("item", "3"))
    descendant_violation = _typed_violation_from_address(
        kind="content_mismatch",
        address=descendant,
        message=f"{descendant}: mismatch",
    )
    assert descendant_violation.section_label == "9"
