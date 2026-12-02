"""Tests for the timeline/materialization StageResult waist (StageResult endgame).

Program spine:  (WAIST #8 — the
built-then-severed coverage un-sever). The PIT materialization already computes a
rich :class:`~lawvm.core.timeline_results.MaterializationCoverage`; the plain
``materialize_pit`` path used to DISCARD it at ``return result.statute``. These
tests pin:

  (a) ``materialize_pit_staged(...).value == materialize_pit(...)`` (statute
      identity, 0-delta value path) and ``coverage.is_partition()``;
  (b) a clean materialization → ``coverage.violation == 0`` and a clean dossier;
  (c) the FIRE-DRILL: a ``degraded_missing_scope`` materialization, routed
      through the production cert build / ``verify_bundle``, makes a CLEAN
      certificate IMPOSSIBLE. The guard goes RED if the coverage is severed back
      to the discarding ``return result.statute`` (the account would be the
      identity-clean default and the branch could never fire).

The real-corpus dossier tests are skipped when ``data/finlex.farchive`` is absent
(like the rest of the cert suite).
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace as dc_replace
from itertools import permutations
from pathlib import Path
from typing import Any, cast

from types import MappingProxyType

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    OperationSource,
    ProvisionVersion,
    ProvisionWriteOrigin,
    CommittedContributionWriteOrigin,
    ScopePredicate,
    TargetVersionDependency,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.provenance import MigrationEvent, SourceAnchor
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.stage_result import CoverageCertificate, StageResult
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline_addresses import _address_prefix_matches
from lawvm.core.timeline_lineage import (
    LineageBranchAmbiguityError,
    LineageCycleError,
    choose_materialization_lineage_decision,
    classify_materialization_lineage_bridge,
    current_address_with_prefix_migrations_from_events,
    lineage_segments,
    rekey_timelines_with_migration_events,
)
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    TimelineVersionExecutionDisposition,
)
from lawvm.core.timeline import (
    build_timeline_absence_admission_context,
    compile_timelines,
    compile_timelines_ex,
    current_address_from_migration_events,
    materialize_compiled_pit_ex,
    materialize_pit,
    materialize_pit_ex,
    materialize_pit_staged,
)
from lawvm.core.timeline_results import (
    MaterializationCoverage,
    MaterializationLineagePlan,
    MaterializationSelectorContextMismatch,
    MaterializationUnavailableError,
    MaterializationResult,
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    TimelineCompilationResult,
    TimelineAbsenceAdmissionContext,
    TimelineAbsenceWriteBinding,
    TimelineIssue,
    materialization_result_to_stage_account,
    require_materialized_statute,
)
from lawvm.core.timeline_output_verification import (
    TimelineOutputVerificationAgreement,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_materialization import (
    MaterializationSelectionProjection,
    MaterializationSelectionState,
    _SparseOverlayChildSelection,
    _SparseOverlayUnlabeledSelection,
    _build_active_child_overrides,
    _filtered_active_for_base_child,
    _sparse_overlay_child_map,
    _sparse_overlay_unlabeled_by_kind,
    collect_tombstones,
    project_materialization_selection_states,
)
from lawvm.finland.helpers import fi_label_norm
from lawvm.tools.certificate_bundle import (
    STAGE_TIMELINE_MATERIALIZATION,
    BundleSelfCheckError,
    _require_clean_materialization_stage,
    _verify_materialization_stage_clean,
    build_stage_account_row,
    canonical_json_bytes,
    verify_bundle,
)
from lawvm.finland.replay_products import (
    _rekey_timelines_with_migration_events as _finland_rekey_timelines,
)
from lawvm.tools.timeline import _cmd_as_of, _cmd_provision, _main as timeline_main
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _account,
    _unresolved,
    _contribution_land_fixture,
    _land_contribution_primary,
    _origin_derivation,
)

_CORPUS = resolve_farchive_path("finlex.farchive")[0]
_corpus_skip = pytest.mark.skipif(
    not _CORPUS.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus bundle tests",
)

def _small_statute() -> IRStatute:
    body = IRNode(
        kind=IRNodeKind.BODY,
        label=None,
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="Ensimmainen pykala.",
                children=(
                    IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Eka momentti."),
                ),
            ),
            IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                text="Toinen pykala.",
            ),
        ),
    )
    return IRStatute(statute_id="test/1", title="Testilaki", body=body)


def _writer_operation(
    name: str,
    address: LegalAddress,
    *,
    statute: str,
    effective: str,
    action: StructuralAction,
    payload: IRNode | None = None,
    destination: LegalAddress | None = None,
    range_migration: RangeMigrationSpec | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id=name,
        sequence=1,
        action=action,
        target=address,
        source=OperationSource(statute_id=statute, enacted=effective, effective=effective),
        group_id=name,
        payload=payload,
        destination=destination,
        range_migration=range_migration,
    )


def _writer_commencement(base: IRStatute, operation: LegalOperation) -> TemporalEvent:
    assert operation.source is not None
    return TemporalEvent(
        event_id=f"commence-{operation.op_id}",
        group_id=operation.group_id,
        kind="commence",
        effective=operation.source.effective,
        scope=TemporalScope(target_statute=base.statute_id),
    )


def _writer_expiry(base: IRStatute, operation: LegalOperation, day: str) -> TemporalEvent:
    return TemporalEvent(
        event_id=f"expire-{operation.op_id}",
        group_id=operation.group_id,
        kind="expire",
        expires=day,
        scope=TemporalScope(target_statute=base.statute_id),
    )


def _writer_scope_end(base: IRStatute, address: LegalAddress, day: str) -> TemporalEvent:
    return TemporalEvent(
        event_id="expire-exact-scope",
        kind="expire",
        expires=day,
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        source=OperationSource(statute_id="2021/1", expires=day),
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("precedence", ["unordered", "same_source_sequence", "cited_insertion"])
def test_replace_on_slot_inserted_in_same_wave_requires_precedence(
    reverse: bool, precedence: str,
) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    section = LegalAddress(path=(("section", "1"),))
    day = "2021-02-01"
    sunset = "2021-03-01"
    insert = _writer_operation(
        "insert", section, statute="2021/1", effective=day, action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Inserted wording"),
    )
    replacement = _writer_operation(
        "replace", section, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Replacement wording"),
    )
    if precedence == "same_source_sequence":
        replacement = dc_replace(replacement, source=insert.source, sequence=2)
    elif precedence == "cited_insertion":
        assert replacement.source is not None
        replacement = dc_replace(
            replacement,
            source=dc_replace(replacement.source, enacted="2021-02-02"),
            target_version_dependency=TargetVersionDependency(
                source_statute_id="2021/1", target=section,
                rule_id="test.cited_target_version", source_span=(1, 3),
            ),
        )

    operations = [replacement, insert] if reverse else [insert, replacement]
    expiry = (_writer_expiry(base, insert, sunset),) if precedence == "unordered" else ()
    compiled = compile_timelines_ex(base, operations, temporal_events=(
        _writer_commencement(base, insert), _writer_commencement(base, replacement),
        *expiry,
    ))
    if precedence == "unordered":
        (issue,) = compiled.issues
        assert issue.address == section and issue.source_statute == "2021/2"
        assert issue.rule_id == "timeline.missing_replace_target" and issue.blocking
        assert len(compiled.timelines[section].versions) == 1
        expected = "Inserted wording"
    else:
        assert not any(issue.blocking for issue in compiled.issues)
        assert len(compiled.timelines[section].versions) == 2
        expected = "Replacement wording"

    for query_day, expected_text in (
        ("2021-01-31", None), (day, expected),
        (sunset, None if precedence == "unordered" else expected),
    ):
        result = materialize_compiled_pit_ex(compiled, query_day, base=base)
        statute = require_materialized_statute(result, consumer="test")
        body = {node.label: node.text for node in statute.body.children}
        assert body == ({"2": "Toinen pykala."} if expected_text is None else {
            "1": expected_text, "2": "Toinen pykala.",
        })


def test_unordered_replacement_does_not_consume_new_exact_child_slot() -> None:
    base = _small_statute()
    target = LegalAddress(path=(("section", "1"), ("subsection", "2")))
    day = "2021-02-01"
    insert = _writer_operation(
        "insert-child", target, statute="2021/1", effective=day, action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Inserted child"),
    )
    replacement = _writer_operation(
        "replace-child", target, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Replacement child"),
    )
    events = (_writer_commencement(base, insert), _writer_commencement(base, replacement))
    for order in permutations((insert, replacement)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        (issue,) = compiled.issues
        assert issue.address == target and issue.rule_id == "timeline.missing_replace_target"
        result = materialize_compiled_pit_ex(compiled, day, base=base)
        body = require_materialized_statute(result, consumer="test").body
        assert [(node.label, node.text) for node in body.children[0].children] == [
            ("1", "Eka momentti."), ("2", "Inserted child"),
        ]


@pytest.mark.parametrize("scope_owner", ["operation", "event", "unknown", "multiple"])
def test_scoped_replacement_uses_the_same_territory_for_text_and_lifetime(scope_owner: str) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    target = LegalAddress(path=(("section", "1"),))
    england_scope = ScopePredicate(dimension="territory", includes=frozenset({"England"}))
    scotland_scope = ScopePredicate(dimension="territory", includes=frozenset({"Scotland"}))
    england = dc_replace(_writer_operation(
        "england", target, statute="2021/1", effective="2021-01-03", action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="England permanent"),
    ), applicability=(england_scope,))
    temporary = dc_replace(_writer_operation(
        "scotland", target, statute="2021/2", effective="2021-01-12", action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Scotland temporary"),
    ), applicability=(scotland_scope,))
    day, sunset = "2021-02-01", "2021-03-01"
    update = _writer_operation(
        "scotland-update", target, statute="2021/3", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Scotland revised"),
    )
    if scope_owner == "operation":
        update = dc_replace(update, applicability=(scotland_scope,))
    if scope_owner == "multiple":
        update = dc_replace(update, applicability=(scotland_scope, england_scope))
    events = (*(_writer_commencement(base, op) for op in (england, temporary, update)), _writer_expiry(base, temporary, sunset))
    if scope_owner == "event":
        events = (*events, TemporalEvent(
            event_id="scoped-update", kind="set_applicability", effective=day, group_id=update.group_id,
            scope=TemporalScope(target_statute=base.statute_id, predicates=(scotland_scope,)),
        ))
    compiled = compile_timelines_ex(base, [england, temporary, update], temporal_events=events)
    scoped = scope_owner in {"operation", "event"}
    if scoped:
        assert not compiled.issues
        assert compiled.timelines[target].versions[-1].expires == sunset
    else:
        issue, = compiled.issues
        assert issue.kind == "ambiguous_missing_scope" and issue.address == target and issue.blocking
        assert len(compiled.timelines[target].versions) == 2
    for region, date, first in (
        ("England", day, "England permanent"),
        ("Scotland", day, "Scotland revised" if scoped else "Scotland temporary"),
        ("Scotland", sunset, None),
    ):
        selected = materialize_compiled_pit_ex(compiled, date, base=base, territory=region)
        statute = require_materialized_statute(selected, consumer="test")
        expected = {"2": "Toinen pykala."} if first is None else {"1": first, "2": "Toinen pykala."}
        assert {node.label: node.text for node in statute.body.children} == expected


@pytest.mark.parametrize("territory", ["England", "Scotland"])
def test_scoped_replacement_requires_its_cited_producer_in_that_territory(territory: str) -> None:
    base = _small_statute()
    target = LegalAddress(path=(("section", "1"),))
    day = "2021-02-01"
    producer = dc_replace(_writer_operation(
        "cited", target, statute="2021/1", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Cited original"),
    ), applicability=(ScopePredicate(dimension="territory", includes=frozenset({"England"})),))
    op = _writer_operation(
        "rewrite-cited", target, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Citing replacement"),
    )
    assert op.source is not None
    op = dc_replace(
        op, source=dc_replace(op.source, enacted="2021-02-02"),
        applicability=(ScopePredicate(dimension="territory", includes=frozenset({territory})),),
        target_version_dependency=TargetVersionDependency(
            source_statute_id="2021/1", target=target, rule_id="test.cited_target_version", source_span=(1, 3),
        ),
    )
    events = (_writer_commencement(base, producer), _writer_commencement(base, op))
    for order in permutations((producer, op)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        issue, = compiled.issues
        matching = territory == "England"
        assert issue.kind == (
            "same_moment_target_version_dependency_applied" if matching
            else "same_moment_target_version_dependency_producer_unproved"
        )
        assert issue.blocking is not matching
        result = materialize_compiled_pit_ex(compiled, day, base=base, territory=territory)
        statute = require_materialized_statute(result, consumer="test")
        assert [(node.label, node.text) for node in statute.body.children] == [
            ("1", "Citing replacement" if matching else "Ensimmainen pykala."), ("2", "Toinen pykala."),
        ]


@pytest.mark.parametrize("ended_by", ["expiry", "repeal"])
@pytest.mark.parametrize("sibling_day", ["", "2021-02-01", "2021-02-02"])
def test_terminated_slot_cannot_supply_a_replacement_with_or_without_a_disjoint_write(
    ended_by: str, sibling_day: str,
) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    day = "2021-02-01"
    address = LegalAddress(path=(("section", "1"),))
    sibling = LegalAddress(path=(("section", "2"),))
    original = _writer_operation(
        "create", address, statute="2021/1", effective="2021-01-03", action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Original wording"),
    )
    earlier = [original]
    extra_events = []
    if ended_by == "expiry":
        extra_events.append(_writer_expiry(base, original, day))
    else:
        earlier.append(_writer_operation(
            "repeal", address, statute="2021/2", effective="2021-01-31", action=StructuralAction.REPEAL,
        ))
    replacement = _writer_operation(
        "replace-vacancy", address, statute="2021/3", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Proposed revival"),
    )
    later = [replacement]
    if sibling_day:
        later.append(_writer_operation(
            "replace-sibling", sibling, statute="2021/4", effective=sibling_day, action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Changed sibling"),
        ))
    events = (*(_writer_commencement(base, op) for op in (*earlier, *later)), *extra_events)
    for order in permutations(later):
        compiled = compile_timelines_ex(base, [*earlier, *order], temporal_events=events)
        issue, = compiled.issues
        assert (issue.rule_id, issue.address, issue.source_statute, issue.blocking) == (
            "timeline.missing_replace_target", address, "2021/3", True,
        )
        assert len(compiled.timelines[address].versions) == len(earlier)
        for date, expected in (
            ("2021-01-30", {"1": "Original wording", "2": "Toinen pykala."}),
            (day, {"2": "Changed sibling" if sibling_day == day else "Toinen pykala."}),
            ("2021-02-02", {"2": "Changed sibling" if sibling_day else "Toinen pykala."}),
        ):
            result = materialize_compiled_pit_ex(compiled, date, base=base)
            body = require_materialized_statute(result, consumer="test").body
            assert {node.label: node.text for node in body.children} == expected
            assert materialization_result_to_stage_account(
                result, compilation_issues=compiled.issues,
            ).coverage.violation == 1


@pytest.fixture
def standalone_scope_end_base() -> IRStatute:
    base = _small_statute()
    section, sibling = base.body.children
    paragraph = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="Eka kohta.")
    child = dc_replace(section.children[0], children=(paragraph,))
    section = dc_replace(section, children=(child,))
    return dc_replace(base, body=dc_replace(base.body, children=(section, sibling)))


def test_standalone_scope_end_is_readable_as_absence(standalone_scope_end_base: IRStatute) -> None:
    base = standalone_scope_end_base
    section, sibling = base.body.children
    address = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    end = "2021-01-30"
    compiled = compile_timelines_ex(base, [], temporal_events=(_writer_scope_end(base, address, end),))
    assert not compiled.issues
    before = require_materialized_statute(
        materialize_compiled_pit_ex(compiled, "2021-01-29", base=base), consumer="test",
    )
    assert before.body.children == (section, sibling)
    assert "Eka momentti." in irnode_to_text(before.body)
    assert "Eka kohta." in irnode_to_text(before.body)

    without_end = require_materialized_statute(
        materialize_compiled_pit_ex(compile_timelines_ex(base, []), end, base=base), consumer="test",
    )
    assert without_end.body.children == (section, sibling)

    result = materialize_compiled_pit_ex(compiled, end, base=base)
    after = require_materialized_statute(result, consumer="test")
    assert after.body.children == (dc_replace(section, children=()), sibling)
    assert result.materialization_status == "materialized"
    account = result.temporary_expiry_presence_account
    assert account is not None and account.complete()
    row, = account.rows
    assert (row.source_address, row.address, row.source_statute, row.expires) == (address, address, "2021/1", end)
    tombstone, = result.tombstones
    assert (tombstone.address, tombstone.disposition) == (address, "temporary_expiry")


@pytest.mark.parametrize("substitution", [
    "copied_application", "foreign_attempt", "different_cutoff", "different_scope", "copied_version",
])
def test_standalone_scope_end_requires_same_compilation_evidence(
    standalone_scope_end_base: IRStatute, substitution: str,
) -> None:
    base = standalone_scope_end_base
    address = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    end = "2021-01-30"
    compiled = compile_timelines_ex(base, [], temporal_events=(_writer_scope_end(base, address, end),))
    finish = compiled.finish_bundle
    assert finish is not None
    if substitution == "copied_version":
        timeline = compiled.timelines[address]
        version, = timeline.versions
        compiled = dc_replace(compiled, timelines={
            **compiled.timelines, address: dc_replace(timeline, versions=(dc_replace(version),)),
        })
    else:
        applied, = finish.standalone_event_applications
        if substitution == "copied_application":
            replacement = dc_replace(applied)
        else:
            cutoff = "2021-01-31" if substitution == "different_cutoff" else end
            scope = LegalAddress(path=(("section", "2"),)) if substitution == "different_scope" else address
            foreign = compile_timelines_ex(base, [], temporal_events=(_writer_scope_end(base, scope, cutoff),))
            assert foreign.finish_bundle is not None
            replacement, = foreign.finish_bundle.standalone_event_applications
        compiled = dc_replace(compiled, finish_bundle=dc_replace(finish, standalone_event_applications=(replacement,)))

    result = materialize_compiled_pit_ex(compiled, end, base=base)
    with pytest.raises(MaterializationUnavailableError) as refusal:
        require_materialized_statute(result, consumer="test")
    assert "timeline.temporary_expiry_presence_account_invalid" in refusal.value.blocking_rule_ids
    assert not result.tombstones
    assert result.temporary_expiry_presence_account is not None
    assert not result.temporary_expiry_presence_account.rows


@pytest.mark.parametrize("day", ["2021-01-30", "2021-02-01"])
@pytest.mark.parametrize("replace_descendant", [False, True])
@pytest.mark.parametrize("separate_failure", [False, True])
def test_standalone_scope_end_blocks_absent_child_and_its_descendants(
    standalone_scope_end_base: IRStatute, day: str, replace_descendant: bool, separate_failure: bool,
) -> None:
    base = standalone_scope_end_base
    child = base.body.children[0].children[0]
    paragraph, = child.children
    child_address = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    target = LegalAddress(path=(*child_address.path, ("paragraph", "1"))) if replace_descendant else child_address
    replacement = _writer_operation(
        "replace-after-end", target, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=dc_replace(paragraph if replace_descendant else child, text="Unauthorized wording"),
    )
    operations = [replacement]
    other = LegalAddress(path=(("section", "3"),))
    if separate_failure:
        operations.append(_writer_operation(
            "replace-different-vacancy", other, statute="2021/3", effective=day, action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="Separate unauthorized wording"),
        ))
    compiled = compile_timelines_ex(base, operations, temporal_events=(
        _writer_scope_end(base, child_address, "2021-01-30"),
        *(_writer_commencement(base, op) for op in operations),
    ))
    expected = {("timeline.missing_replace_target", target, "2021/2")}
    if separate_failure:
        expected.add(("timeline.missing_replace_target", other, "2021/3"))
    assert {(i.rule_id, i.address, i.source_statute) for i in compiled.issues if i.blocking} == expected
    assert len(compiled.timelines[target].versions) == 1
    before = require_materialized_statute(
        materialize_compiled_pit_ex(compiled, "2021-01-29", base=base), consumer="test",
    )
    assert "Eka kohta." in irnode_to_text(before.body)
    result = materialize_compiled_pit_ex(compiled, day, base=base)
    with pytest.raises(MaterializationUnavailableError) as refusal:
        require_materialized_statute(result, consumer="test")
    assert {(i.rule_id, i.address, i.source_statute) for i in refusal.value.issues if i.blocking} == expected
    account = result.temporary_expiry_presence_account
    assert account is not None and account.complete()
    assert tuple(row.address for row in account.rows) == (child_address,)
    section, sibling = base.body.children
    assert result.statute.body.children == (dc_replace(section, children=()), sibling)


@pytest.mark.parametrize("predecessor", ["temporary", "carry", "node_only", "complete", "insert", "same_day_complete"])
def test_replacement_after_scope_end_requires_an_authored_reopening(predecessor: str) -> None:
    base = _small_statute()
    original = base.body.children[0]
    parent = LegalAddress(path=(("section", "1"),))
    target = LegalAddress(path=(*parent.path, ("subsection", "1")))
    end = "2021-01-30"
    day = end if predecessor == "same_day_complete" else "2021-02-01"
    authored_child = dc_replace(original.children[0], text="Authored child")
    replacement = dc_replace(_writer_operation(
        "replace-child", target, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=dc_replace(authored_child, text="Revised child"),
    ), sequence=2)
    if predecessor == "temporary":
        earlier = _writer_operation(
            "temporary-child", target, statute="2020/1", effective="2021-01-10", action=StructuralAction.REPLACE,
            payload=dc_replace(authored_child, text="Temporary child"),
        )
        terminator = _writer_expiry(base, earlier, end)
    else:
        terminator = _writer_scope_end(base, target, end)
        carries = predecessor in {"carry", "node_only"}
        inserting = predecessor == "insert"
        earlier = _writer_operation(
            "earlier-write", target if inserting else parent, statute="2021/2" if day == end else "2021/3",
            effective=end if day == end else "2021-01-31",
            action=StructuralAction.INSERT if inserting else StructuralAction.REPLACE,
            payload=authored_child if inserting else dc_replace(
                original, text="Revised section", children=original.children if carries else (authored_child,),
            ),
        )
        if predecessor == "carry":
            earlier = dc_replace(earlier, action=StructuralAction.TEXT_PATCH, text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE, selector=TextSelector(match_text=original.text),
                replacement="Revised section",
            ))
        elif not inserting:
            earlier = dc_replace(earlier, snapshot_ownership="node_only" if carries else "complete_subtree")
    events = (terminator, _writer_commencement(base, earlier), _writer_commencement(base, replacement))
    for order in permutations((earlier, replacement)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        result = materialize_compiled_pit_ex(compiled, day, base=base)
        if predecessor in {"carry", "node_only"}:
            issue, = compiled.issues
            assert (issue.rule_id, issue.address, issue.source_statute, issue.blocking) == (
                "timeline.missing_replace_target", target, "2021/2", True,
            )
            assert "Revised child" not in irnode_to_text(result.statute.body)
            assert "Revised section" in irnode_to_text(result.statute.body)
        else:
            assert not compiled.issues
            statute = require_materialized_statute(result, consumer="test")
            assert "Revised child" in irnode_to_text(statute.body)
        assert any(node.label == "2" and node.text == "Toinen pykala." for node in result.statute.body.children)


@pytest.mark.parametrize("later_action", [StructuralAction.TEXT_PATCH, StructuralAction.HEADING_REPLACE])
@pytest.mark.parametrize("replace_descendant", [False, True])
def test_post_end_authored_descendant_remains_usable_after_a_local_parent_write(
    later_action: StructuralAction, replace_descendant: bool,
) -> None:
    base = _small_statute()
    section, sibling = base.body.children
    point = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="Original point")
    child = dc_replace(section.children[0], children=(point,))
    section = dc_replace(section, children=(child,))
    base = dc_replace(base, body=dc_replace(base.body, children=(section, sibling)))
    parent = LegalAddress(path=(("section", "1"),))
    child_address = LegalAddress(path=(*parent.path, ("subsection", "1")))
    target = LegalAddress(path=(*child_address.path, ("paragraph", "1"))) if replace_descendant else child_address
    authored_point = dc_replace(point, text="Restored point")
    authored_child = dc_replace(child, text="Restored child", children=(authored_point,))
    authored_section = dc_replace(section, children=(authored_child,))
    reopen = dc_replace(_writer_operation(
        "restore-subtree", parent, statute="2021/2", effective="2021-02-05", action=StructuralAction.REPLACE,
        payload=authored_section,
    ), snapshot_ownership="complete_subtree")
    local = _writer_operation(
        "patch-parent", parent, statute="2021/3", effective="2021-02-10", action=later_action,
        payload=dc_replace(authored_section, text="Patched parent"),
    )
    if later_action is StructuralAction.TEXT_PATCH:
        local = dc_replace(local, text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE, selector=TextSelector(match_text=section.text), replacement="Patched parent",
        ))
    final = _writer_operation(
        "rewrite-restored", target, statute="2021/4", effective="2021-03-01", action=StructuralAction.REPLACE,
        payload=dc_replace(authored_point if replace_descendant else authored_child, text="Revised member"),
    )
    operations = (reopen, local, final)
    events = (_writer_scope_end(base, child_address, "2021-01-30"), *(
        _writer_commencement(base, op) for op in operations
    ))
    for order in permutations(operations):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        assert not compiled.issues
        for date, wording in (
            ("2021-02-10", "Restored point" if replace_descendant else "Restored child"),
            ("2021-03-01", "Revised member"),
        ):
            read = materialize_compiled_pit_ex(compiled, date, base=base)
            body = require_materialized_statute(read, consumer="test").body
            assert irnode_to_text(body.children[0]).startswith("Patched parent")
            assert wording in irnode_to_text(body.children[0])
            assert irnode_to_text(body.children[1]) == "Toinen pykala."


@pytest.mark.parametrize("start", ["revive", "same_day_revive", "same_day_commence", "parent_only"])
def test_standalone_start_reopens_only_the_scope_it_actually_restores(start: str) -> None:
    base = _small_statute()
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(*parent.path, ("subsection", "1")))
    end = "2021-01-30"
    day = "2021-02-01"
    start_event = TemporalEvent(
        event_id="restore-section", kind="commence" if start == "same_day_commence" else "revive",
        effective=end if start.startswith("same_day") else "2021-01-31",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(parent,)),
        source=OperationSource(statute_id="2021/3"),
    )
    end_event = _writer_scope_end(base, parent, end)
    ends = (end_event,)
    if start == "parent_only":
        ends = (*ends, dc_replace(_writer_scope_end(base, child, end), event_id="end-own-child"))
    replacement = _writer_operation(
        "replace-after-revival", child, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Revised child"),
    )
    compiled = compile_timelines_ex(base, [replacement], temporal_events=(
        *ends, start_event, _writer_commencement(base, replacement),
    ))
    result = materialize_compiled_pit_ex(compiled, day, base=base)
    if start in {"revive", "same_day_revive"}:
        assert not compiled.issues
        statute = require_materialized_statute(result, consumer="test")
        assert "Revised child" in irnode_to_text(statute.body)
    else:
        assert any(issue.kind == "missing_replace_target" and issue.address == child for issue in compiled.issues)
        assert "Revised child" not in irnode_to_text(result.statute.body)
    assert any(node.label == "2" and node.text == "Toinen pykala." for node in result.statute.body.children)


@pytest.mark.parametrize("ownership", [
    TimelineSnapshotOwnership.COMPLETE_SUBTREE,
    TimelineSnapshotOwnership.SPARSE_OVERLAY,
    TimelineSnapshotOwnership.NODE_ONLY,
])
def test_temporary_parent_supplies_only_selected_child_occupancy(ownership: TimelineSnapshotOwnership) -> None:
    base = _small_statute()
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(*parent.path, ("subsection", "1")))
    replacement = _writer_operation(
        "temp-section", parent, statute="2021/1", effective="2021-01-10", action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Temporary sibling"),
        )),
    )
    replacement = dc_replace(replacement, snapshot_ownership=ownership.value)
    rewrite = _writer_operation(
        "rewrite-first", child, statute="2021/2", effective="2021-02-01", action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Revised first"),
    )
    sunset = "2021-03-01"
    events = (
        _writer_commencement(base, replacement), _writer_commencement(base, rewrite),
        _writer_expiry(base, replacement, sunset),
    )
    sparse = ownership is TimelineSnapshotOwnership.SPARSE_OVERLAY
    for order in permutations((replacement, rewrite)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        assert [issue.rule_id for issue in compiled.issues] == (
            [] if sparse else ["timeline.missing_replace_target"]
        )
        for date, expected in (
            ("2021-01-31", "Eka momentti." if sparse else None),
            ("2021-02-01", "Revised first" if sparse else None),
            (sunset, "Revised first" if sparse else "Eka momentti."),
        ):
            result = materialize_compiled_pit_ex(compiled, date, base=base)
            body = require_materialized_statute(result, consumer="test").body
            section = next(node for node in body.children if node.label == "1")
            first = next((node for node in section.children if node.label == "1"), None)
            assert (first.text if first is not None else None) == expected
            assert any(node.label == "2" and node.text == "Toinen pykala." for node in body.children)


def test_ended_enclosure_cannot_be_kept_open_by_a_childs_longer_term() -> None:
    base = _small_statute()
    original, sibling = base.body.children
    base = dc_replace(base, body=dc_replace(base.body, children=(sibling,)))
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(*parent.path, ("subsection", "1")))
    create = _writer_operation("create", parent, statute="2021/1", effective="2021-01-05",
                               action=StructuralAction.INSERT, payload=original)
    child_term = _writer_operation(
        "child-term", child, statute="2021/2", effective="2021-01-19", action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Longer child term"),
    )
    rewrite = _writer_operation(
        "later-rewrite", child, statute="2021/3", effective="2021-02-01", action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Unbound rewrite"),
    )
    operations = (create, child_term, rewrite)
    events = (
        *(_writer_commencement(base, op) for op in operations),
        _writer_expiry(base, create, "2021-01-29"),
        _writer_expiry(base, child_term, "2021-03-01"),
    )
    compiled = compile_timelines_ex(base, list(reversed(operations)), temporal_events=events)
    issue, = compiled.issues
    assert (issue.address, issue.rule_id, issue.source_statute, issue.blocking) == (
        child, "timeline.missing_replace_target", "2021/3", True,
    )
    assert [version.expires for version in compiled.timelines[child].versions] == ["2021-03-01"]
    for day, expected in (("2021-01-28", {"1", "2"}), ("2021-02-01", {"2"})):
        result = materialize_compiled_pit_ex(compiled, day, base=base)
        body = require_materialized_statute(result, consumer="test").body
        assert {node.label for node in body.children} == expected


@pytest.mark.parametrize("seed_child", [False, True])
def test_intermediate_replacement_cannot_lend_an_unordered_enclosing_insert(seed_child: bool) -> None:
    base = _small_statute()
    original, sibling = base.body.children
    base = dc_replace(base, body=dc_replace(base.body, children=(sibling,)))
    day = "2021-02-01"
    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(*parent.path, ("subsection", "1")))
    insert = _writer_operation("create", parent, statute="2021/1", effective=day,
                               action=StructuralAction.INSERT, payload=original)
    intermediate = _writer_operation(
        "intermediate", child, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Unbound intermediate"),
    )
    rewrite = dc_replace(
        intermediate, op_id="final", group_id="final", sequence=2,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Unbound final"),
    )
    commencement = _writer_commencement(base, insert)
    if seed_child:
        commencement = dc_replace(commencement, scope=dc_replace(commencement.scope, exact_addresses=(parent,)))
    events = (commencement, _writer_commencement(base, intermediate), _writer_commencement(base, rewrite))
    for order in permutations((insert, intermediate, rewrite)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events)
        assert [(issue.address, issue.rule_id, issue.blocking) for issue in compiled.issues] == [
            (child, "timeline.missing_replace_target", True),
            (child, "timeline.missing_replace_target", True),
        ]
        result = materialize_compiled_pit_ex(compiled, day, base=base)
        body = require_materialized_statute(result, consumer="test").body
        assert {node.label: irnode_to_text(node) for node in body.children} == {
            "1": irnode_to_text(original), "2": "Toinen pykala.",
        }


@pytest.mark.parametrize("entering", ["unrelated same day", "earlier effective", "ordered same act"])
def test_move_cannot_supply_a_replacement_with_a_borrowed_insert_preimage(entering: str) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    day = "2021-02-01"
    source = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "8"),))
    amendment = "2021/10"
    insert = _writer_operation(
        "create", source,
        statute=amendment if entering == "ordered same act" else "2021/1",
        effective="2021-01-15" if entering == "earlier effective" else day,
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Inserted wording"),
    )
    move = dc_replace(
        _writer_operation("move", source, statute=amendment, effective=day,
                          action=StructuralAction.RENUMBER, destination=destination),
        sequence=2,
    )
    rewrite = dc_replace(
        _writer_operation(
            "rewrite", destination, statute=amendment, effective=day, action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="8", text="Revised wording"),
        ),
        sequence=3,
    )
    allowed = entering != "unrelated same day"
    operations = (insert, move, rewrite)
    events = tuple(_writer_commencement(base, op) for op in operations)
    migrations = (MigrationEvent(
        event_id="move-1-to-8", kind="renumber", source_statute=amendment,
        effective=day, from_address=source, to_address=destination,
    ),) if allowed else ()
    for order in (operations, tuple(reversed(operations))):
        compiled = compile_timelines_ex(
            base, list(order), temporal_events=events, migration_events=migrations,
        )
        assert [issue.rule_id for issue in compiled.issues] == (
            [] if allowed else ["timeline.missing_renumber_source", "timeline.missing_replace_target"]
        )
        assert (destination in compiled.timelines) == allowed
        read = materialize_compiled_pit_ex(compiled, day, base=base, migration_events=migrations)
        body = require_materialized_statute(read, consumer="test").body
        assert {node.label: node.text for node in body.children} == (
            {"2": "Toinen pykala.", "8": "Revised wording"}
            if allowed else {"1": "Inserted wording", "2": "Toinen pykala."}
        )


@pytest.mark.parametrize("with_landed_move", [False, True])
def test_closed_enclosure_requires_a_checked_attachment_for_a_migration_target(with_landed_move: bool) -> None:
    base = _small_statute()
    parent = LegalAddress(path=(("section", "1"),))
    origin = LegalAddress(path=(*parent.path, ("subsection", "1")))
    destination = LegalAddress(path=(*parent.path, ("subsection", "8")))
    movement_day = "2021-01-20" if with_landed_move else "2021-02-01"
    close = dc_replace(
        _writer_operation(
            "own-section", parent, statute="2021/1", effective="2021-01-10", action=StructuralAction.REPLACE,
            payload=base.body.children[0],
        ),
        snapshot_ownership="complete_subtree",
    )
    move = _writer_operation(
        "move", origin, statute="2021/2", effective=movement_day, action=StructuralAction.RENUMBER,
        destination=destination,
    )
    rewrite = dc_replace(
        _writer_operation(
            "replace-moved", destination, statute="2021/2", effective="2021-02-01", action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SUBSECTION, label="8", text="Unanchored replacement"),
        ),
        sequence=2,
    )
    operations = (close, move, rewrite) if with_landed_move else (close, rewrite)
    migrations = (MigrationEvent(
        event_id="move-1-8", kind="renumber", source_statute="2021/2", effective=movement_day,
        from_address=origin, to_address=destination,
    ),)
    compiled = compile_timelines_ex(
        base, list(operations),
        temporal_events=tuple(_writer_commencement(base, op) for op in operations),
        migration_events=migrations,
    )
    issue, = compiled.issues
    assert (issue.address, issue.rule_id, issue.source_statute, issue.blocking) == (
        destination, "timeline.missing_replace_target", "2021/2", True,
    )
    if with_landed_move:
        version, = compiled.timelines[destination].versions
        assert version.effective == movement_day
        assert version.content is not None and version.content.text == "Eka momentti."
    else:
        assert destination not in compiled.timelines
    read = materialize_compiled_pit_ex(compiled, "2021-02-01", base=base, migration_events=migrations)
    assert all(
        child.label != "8"
        for section in read.statute.body.children
        if section.label == "1"
        for child in section.children
    )
    assert any(node.label == "2" and node.text == "Toinen pykala." for node in read.statute.body.children)


def test_replacement_retains_lifetime_of_prior_unindexed_child() -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    section = LegalAddress(path=(("section", "1"),))
    target = LegalAddress(path=(*section.path, ("subsection", "1")))
    day, sunset = "2021-02-01", "2021-03-01"
    parent = _writer_operation(
        "earlier-parent", section, statute="2020/3", effective="2021-01-07",
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Earlier child"),
        )),
    )
    temporary = _writer_operation(
        "temporary-insert", target, statute="2021/1", effective=day,
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Temporary overlay"),
    )
    replacement = _writer_operation(
        "replace-child", target, statute="2021/10", effective=day,
        action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Durable replacement"),
    )
    events = (
        *(_writer_commencement(base, op) for op in (parent, temporary, replacement)),
        _writer_expiry(base, temporary, sunset),
    )
    for order in permutations((temporary, replacement)):
        compiled = compile_timelines_ex(base, [parent, *order], temporal_events=events)
        assert not compiled.issues
        assert {version.content.text: version.expires for version in compiled.timelines[target].versions
                if version.content is not None} == {"Temporary overlay": sunset, "Durable replacement": ""}
        for date, wording in (
            ("2021-01-31", "Earlier child"),
            (day, "Temporary overlay"),
            (sunset, "Durable replacement"),
            ("2021-03-05", "Durable replacement"),
        ):
            result = materialize_compiled_pit_ex(compiled, date, base=base)
            body = require_materialized_statute(result, consumer="test").body
            sections = {node.label: node for node in body.children}
            assert irnode_to_text(sections["1"]) == wording
            assert irnode_to_text(sections["2"]) == "Toinen pykala."


@pytest.mark.parametrize("insert_label", ["26 a.", "26 a"])
def test_unordered_replacement_cannot_borrow_inserted_printed_or_normalized_key(insert_label: str) -> None:
    base = _small_statute()
    day = "2021-02-01"
    insert = _writer_operation(
        "insert", LegalAddress(path=(("section", insert_label),)),
        statute="2021/1", effective=day, action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label=insert_label, text="Inserted wording"),
    )
    printed = LegalAddress(path=(("section", "26 a."),))
    replacement = _writer_operation(
        "replace", printed, statute="2021/2", effective=day, action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="26 a.", text="Replacement wording"),
    )
    events = (_writer_commencement(base, insert), _writer_commencement(base, replacement))
    for order in permutations((insert, replacement)):
        compiled = compile_timelines_ex(base, list(order), temporal_events=events, label_norm=fi_label_norm)
        (issue,) = compiled.issues
        assert issue.address == printed and issue.rule_id == "timeline.missing_replace_target" and issue.blocking
        result = materialize_compiled_pit_ex(compiled, day, base=base, label_norm=fi_label_norm)
        body = require_materialized_statute(result, consumer="test").body
        assert [(node.label, node.text) for node in body.children][-1] == (insert_label, "Inserted wording")


@pytest.mark.parametrize("order", [(0, 1, 2, 3, 4), (3, 4, 0, 1, 2), (0, 3, 1, 4, 2)])
def test_same_day_mixed_claims_conserve_all_versions_over_durable_text(order: tuple[int, ...]) -> None:
    base = _small_statute()
    section = LegalAddress(path=(("section", "1"),))
    claims = tuple(
        _writer_operation(
            f"claim-{index}", section, statute=f"2021/{index}", effective="2021-02-01",
            action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text=f"Claim {index}"),
        )
        for index in range(1, 6)
    )
    compiled = compile_timelines_ex(
        base, [claims[index] for index in order], temporal_events=(
            *(_writer_commencement(base, claim) for claim in claims),
            _writer_expiry(base, claims[3], "2021-02-13"),
            _writer_expiry(base, claims[4], "2021-02-19"),
        ),
    )
    assert compiled.issues == ()
    assert sorted(
        (v.source.statute_id, v.expires) for v in compiled.timelines[section].versions
        if v.source is not None
    ) == [("2021/1", ""), ("2021/2", ""), ("2021/3", ""), ("2021/4", "2021-02-13"), ("2021/5", "2021-02-19")]
    selected = materialize_compiled_pit_ex(compiled, "2021-02-15", base=base)
    assert [n.text for n in require_materialized_statute(selected, consumer="test").body.children] == [
        "Claim 5", "Toinen pykala.",
    ]
    after_expiry = materialize_compiled_pit_ex(compiled, "2021-02-19", base=base)
    assert after_expiry.ambiguous_addresses == (section,)
    assert [n.text for n in after_expiry.statute.body.children] == ["Toinen pykala."]


@pytest.mark.parametrize("order", tuple(permutations(range(3))))
def test_independent_same_day_writes_inherit_only_pre_wave_expiry(order: tuple[int, ...]) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    section = LegalAddress(path=(("section", "1"),))
    first = _writer_operation(
        "prior-temporary-insert", section, statute="2021/1", effective="2021-01-05",
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="January wording"),
    )
    claims = tuple(
        _writer_operation(
            f"claim-{index}", section, statute=f"2021/{index}", effective="2021-02-01",
            action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text=f"Claim {index}"),
        )
        for index in (2, 3, 4)
    )
    later = dc_replace(
        claims[2], op_id="later-write", group_id="later-write",
        source=OperationSource(statute_id="2021/5", effective="2021-02-10", enacted="2021-02-10"),
    )
    compiled = compile_timelines_ex(
        base, [first, *(claims[index] for index in order), later], temporal_events=(
            *(_writer_commencement(base, op) for op in (first, *claims, later)),
            _writer_expiry(base, first, "2021-03-01"),
            _writer_expiry(base, claims[0], "2021-02-15"),
            _writer_expiry(base, claims[1], "2021-02-18"),
            _writer_expiry(base, later, "2021-04-01"),
        ),
    )
    issue, = compiled.issues
    assert issue.rule_id == "timeline.ambiguous_write_prestate" and issue.blocking
    assert issue.address == section and issue.source_statute == "2021/5"
    assert sorted(
        (v.source.statute_id, v.expires) for v in compiled.timelines[section].versions
        if v.source is not None
    ) == [("2021/1", "2021-03-01"), ("2021/2", "2021-02-15"), ("2021/3", "2021-02-18"), ("2021/4", "2021-03-01")]
    later_read = materialize_compiled_pit_ex(compiled, "2021-02-10", base=base)
    assert later_read.ambiguous_addresses == (section,)
    for day, expected in (
        ("2021-01-31", {"1": "January wording", "2": "Toinen pykala."}),
        ("2021-02-18", {"1": "Claim 4", "2": "Toinen pykala."}),
        ("2021-03-01", {"2": "Toinen pykala."}),
    ):
        result = materialize_compiled_pit_ex(compiled, day, base=base)
        assert {n.label: n.text for n in result.statute.body.children} == expected
        assert materialization_result_to_stage_account(result, compilation_issues=compiled.issues).coverage.violation == 1


@pytest.mark.parametrize("predecessor", ["same source", "cited source"])
def test_same_day_expiry_inheritance_preserves_proved_predecessor(predecessor: str) -> None:
    base = _small_statute()
    base = dc_replace(base, body=dc_replace(base.body, children=base.body.children[1:]))
    section = LegalAddress(path=(("section", "1"),))
    first = _writer_operation(
        "prior-insert", section, statute="2021/1", effective="2021-01-05",
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="January wording"),
    )
    replace_on_february = _writer_operation(
        "start-february", section, statute="2021/2", effective="2021-02-01",
        action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Opening February wording"),
    )
    rewrite = dc_replace(
        replace_on_february, op_id="rewrite-february", group_id="rewrite-february", sequence=2,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Revised February wording"),
    )
    operations = [first, rewrite, replace_on_february]
    extra_events = []
    if predecessor == "same source":
        competing = dc_replace(
            replace_on_february, op_id="independent", group_id="independent",
            source=OperationSource(statute_id="2021/4", effective="2021-02-01", enacted="2021-02-01"),
        )
        operations.insert(1, competing)
        extra_events.append(_writer_expiry(base, competing, "2021-04-01"))
    else:
        rewrite = dc_replace(
            rewrite,
            source=OperationSource(statute_id="2021/3", effective="2021-02-01", enacted="2021-02-02"),
            target_version_dependency=TargetVersionDependency(
                source_statute_id="2021/2", target=section,
                rule_id="test.cited_target_version", source_span=(1, 3),
            ),
        )
        operations[1] = rewrite
    compiled = compile_timelines_ex(
        base, operations, temporal_events=(
            *(_writer_commencement(base, op) for op in operations), *extra_events,
            _writer_expiry(base, first, "2021-05-01"),
            _writer_expiry(base, replace_on_february, "2021-03-01"),
        ),
    )
    assert not any(issue.blocking for issue in compiled.issues)
    version, = (
        v for v in compiled.timelines[section].versions
        if v.replay_origin is not None and type(v.replay_origin) is ProvisionWriteOrigin
        and v.replay_origin.op_id == rewrite.op_id
    )
    assert version.expires == "2021-03-01"
    read = materialize_compiled_pit_ex(compiled, "2021-04-02", base=base)
    assert {n.label: n.text for n in require_materialized_statute(read, consumer="test").body.children} == {
        "1": "January wording", "2": "Toinen pykala.",
    }


@pytest.mark.parametrize("later_action", [StructuralAction.REPLACE, StructuralAction.REPEAL])
@pytest.mark.parametrize("claim_order", [(1, 2, 3), (3, 1, 2)])
def test_later_write_preserves_the_complete_ambiguous_prior_wave(
    later_action: StructuralAction, claim_order: tuple[int, ...],
) -> None:
    base = _small_statute()
    section = LegalAddress(path=(("section", "1"),))
    sibling = LegalAddress(path=(("section", "2"),))
    prior = "2021-02-01"
    later = "2021-02-15"
    claims = [
        _writer_operation(
            f"claim-{index}", section, statute=f"2021/{index}", effective=prior,
            action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text=f"Prior claim {index}"),
        )
        for index in claim_order
    ]
    disputed = _writer_operation(
        "later-on-contended-section", section, statute="2021/4", effective=later,
        action=later_action,
        payload=(
            IRNode(kind=IRNodeKind.SECTION, label="1", text="Later wording")
            if later_action is StructuralAction.REPLACE else None
        ),
    )
    independent = _writer_operation(
        "later-on-independent-section", sibling, statute="2021/5", effective=later,
        action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="Independent later wording"),
    )
    operations = [*claims, disputed, independent]
    compiled = compile_timelines_ex(
        base, operations, temporal_events=tuple(_writer_commencement(base, op) for op in operations),
    )

    assert len(compiled.issues) == 1
    (issue,) = compiled.issues
    assert issue.rule_id == "timeline.ambiguous_write_prestate"
    assert issue.blocking and issue.address == section and issue.source_statute == "2021/4"
    assert issue.witness_source_statutes == ("2021/1", "2021/2", "2021/3")
    assert issue.witness_execution_dates == (prior, later)
    index = compiled.version_index_account
    assert index is not None
    execution = next(
        candidate for candidate in index.execution_account.operation_executions
        if candidate.occurrence_ref.occurrence_coordinate == len(claims)
    )
    assert execution.disposition is TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
    assert execution.fold_issues == (issue,)
    assert execution.deltas == ()

    initial = materialize_compiled_pit_ex(compiled, "2021-01-31", base=base)
    assert require_materialized_statute(initial, consumer="test").body == base.body
    for when in (prior, later):
        result = materialize_compiled_pit_ex(compiled, when, base=base)
        assert result.ambiguous_addresses == (section,)
        with pytest.raises(MaterializationUnavailableError):
            require_materialized_statute(result, consumer="test")
        assert [(node.label, node.text) for node in result.statute.body.children] == [
            ("2", "Independent later wording" if when == later else "Toinen pykala."),
        ]
        assert result.tombstones == ()
    assert materialization_result_to_stage_account(
        result, compilation_issues=compiled.issues,
    ).coverage.violation == 2

    unique = [claims[0], disputed, independent]
    admitted = compile_timelines_ex(
        base, unique, temporal_events=tuple(_writer_commencement(base, op) for op in unique),
    )
    assert admitted.issues == ()
    result = materialize_compiled_pit_ex(admitted, later, base=base)
    statute = require_materialized_statute(result, consumer="test")
    assert [(node.label, node.text) for node in statute.body.children] == (
        [("1", "Later wording"), ("2", "Independent later wording")]
        if later_action is StructuralAction.REPLACE
        else [("2", "Independent later wording")]
    )


@pytest.mark.parametrize("range_write", [False, True])
def test_ambiguous_exact_destination_prevents_all_renumber_writes(range_write: bool) -> None:
    base = _small_statute()
    source = LegalAddress(path=(("section", "1"),))
    occupied = LegalAddress(path=(("section", "2"),))
    free = LegalAddress(path=(("section", "3"),))
    other_source = LegalAddress(path=(("section", "4"),))
    base = dc_replace(base, body=dc_replace(
        base.body,
        children=(*base.body.children, IRNode(kind=IRNodeKind.SECTION, label="4", text="Four")),
    ))
    claims = [
        _writer_operation(
            f"claim-{index}", occupied, statute=f"2021/{index}", effective="2021-02-01",
            action=StructuralAction.REPLACE,
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text=f"Prior claim {index}"),
        )
        for index in (1, 2)
    ]
    steps = (
        RangeMigrationStep(source=source, destination=free),
        RangeMigrationStep(source=other_source, destination=occupied),
    ) if range_write else (RangeMigrationStep(source=source, destination=occupied),)
    effective = "2021-02-15"
    migration_events = tuple(
        MigrationEvent(
            event_id=f"move-{index}", kind="renumber", source_statute="2021/3",
            effective=effective, from_address=step.source, to_address=step.destination,
        )
        for index, step in enumerate(steps)
    )
    move = _writer_operation(
        "move-into-contended-section", source, statute="2021/3", effective=effective,
        action=StructuralAction.RENUMBER, destination=steps[0].destination,
        range_migration=RangeMigrationSpec(steps=steps) if range_write else None,
    )
    operations = [*claims, move]
    compiled = compile_timelines_ex(
        base, operations, migration_events=migration_events,
        temporal_events=tuple(_writer_commencement(base, op) for op in operations),
    )
    assert len(compiled.issues) == 1
    (issue,) = compiled.issues
    assert issue.rule_id == "timeline.ambiguous_write_prestate" and issue.blocking
    assert issue.address == source and "section:2 has 2 competing versions" in issue.message
    assert [v.source for v in compiled.timelines[source].versions] == [None]
    assert [v.source for v in compiled.timelines[other_source].versions] == [None]
    assert free not in compiled.timelines
    result = materialize_compiled_pit_ex(
        compiled, effective, base=base, migration_events=migration_events,
    )
    assert occupied in result.ambiguous_addresses
    with pytest.raises(MaterializationUnavailableError):
        require_materialized_statute(result, consumer="test")
    assert result.tombstones == ()


def test_ambiguous_ancestor_cannot_fall_back_to_an_older_outer_payload() -> None:
    base = _small_statute()
    part = LegalAddress(path=(("part", "5"),))
    chapter = LegalAddress(path=(*part.path, ("chapter", "4")))
    section = LegalAddress(path=(*chapter.path, ("section", "8")))
    base_chapter = IRNode(
        kind=IRNodeKind.CHAPTER, label="4",
        children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="Earlier embedded text"),),
    )
    inserted = _writer_operation(
        "insert-part", part, statute="2021/1", effective="2021-01-15",
        action=StructuralAction.INSERT,
        payload=IRNode(kind=IRNodeKind.PART, label="5", children=(base_chapter,)),
    )
    chapters = [
        _writer_operation(
            f"replace-chapter-{index}", chapter, statute=f"2021/{index}", effective="2021-02-01",
            action=StructuralAction.REPLACE,
            payload=dc_replace(
                base_chapter, children=(IRNode(kind=IRNodeKind.SECTION, label=str(index)),),
            ),
        )
        for index in (2, 3)
    ]
    change = _writer_operation(
        "replace-former-child", section, statute="2021/4", effective="2021-02-15",
        action=StructuralAction.REPLACE,
        payload=IRNode(kind=IRNodeKind.SECTION, label="8", text="Later embedded text"),
    )
    operations = [inserted, *chapters, change]
    compiled = compile_timelines_ex(
        base, operations, temporal_events=tuple(_writer_commencement(base, op) for op in operations),
    )
    (issue,) = compiled.issues
    assert issue.rule_id == "timeline.ambiguous_write_prestate" and issue.blocking
    assert issue.address == section and "part:5/chapter:4 has 2 competing versions" in issue.message
    assert section not in compiled.timelines
    result = materialize_compiled_pit_ex(compiled, "2021-02-15", base=base)
    assert result.ambiguous_addresses == (chapter,)
    assert "Later embedded text" not in irnode_to_text(result.statute.body)
    assert "Toinen pykala." in irnode_to_text(result.statute.body)


def _anchored_absence_subject() -> tuple[
    IRStatute,
    LegalAddress,
    LegalOperation,
    TemporalEvent,
]:
    base = _small_statute()
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="anchored-absence-version-state",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(
            statute_id="2009/1",
            effective="2009-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="sha256:" + ("a" * 64),
                byte_offset=12,
                byte_len=8,
                quote_hash="sha256:" + ("b" * 64),
            ),
        ),
        group_id="anchored-absence-version-state-group",
    )
    event = TemporalEvent(
        event_id="anchored-absence-version-state-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2009-01-01",
        ),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    return base, address, operation, event


def _absence_binding_roots(
    result: TimelineCompilationResult,
) -> tuple[str, tuple[str, ...]]:
    context = result.absence_admission_context
    assert context is not None
    return (
        context.write_bindings_root(),
        tuple(binding.version_state_root for binding in context.write_bindings),
    )


def _assert_unchanged_anchored_absence(
    *,
    baseline: MaterializationResult,
    candidate: MaterializationResult,
    address: LegalAddress,
) -> None:
    assert candidate == baseline
    assert canonical_json_bytes(candidate.statute.to_jsonable_dict()) == (
        canonical_json_bytes(baseline.statute.to_jsonable_dict())
    )
    assert candidate.tombstones == baseline.tombstones
    assert candidate.issues == baseline.issues
    assert not any(
        issue.kind == "selected_absence_write_binding_mismatch"
        for issue in candidate.issues
    )
    assert not any(
        child.kind is IRNodeKind.SECTION and child.label == address.path[-1][1]
        for child in candidate.statute.body.children
    )


@pytest.mark.parametrize(
    "replacement_timing",
    ["before_compile", "before_materialize"],
)
def test_source_anchor_member_replacement_does_not_cross_absence_waist(
    monkeypatch: pytest.MonkeyPatch,
    replacement_timing: str,
) -> None:
    base, address, operation, event = _anchored_absence_subject()
    baseline_compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    baseline_context = baseline_compiled.absence_admission_context
    assert baseline_context is not None
    baseline_materialized = materialize_pit_ex(
        baseline_compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=baseline_context,
    )
    baseline_roots = _absence_binding_roots(baseline_compiled)
    original = SourceAnchor.as_jsonable
    replacement_calls = 0

    def changed_anchor(anchor: SourceAnchor) -> dict[str, Any]:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(anchor)
        projection["quote_hash"] = "sha256:" + ("c" * 64)
        return projection

    candidate_results: list[MaterializationResult] = []
    if replacement_timing == "before_compile":
        with monkeypatch.context() as replacement:
            replacement.setattr(SourceAnchor, "as_jsonable", changed_anchor)
            candidate_compiled = compile_timelines_ex(
                base,
                [operation],
                temporal_events=(event,),
            )
            candidate_context = candidate_compiled.absence_admission_context
            assert candidate_context is not None
            candidate_results.append(
                materialize_pit_ex(
                    candidate_compiled.timelines,
                    "2010-01-01",
                    base=base,
                    admission_context=candidate_context,
                )
            )
        candidate_results.append(
            materialize_pit_ex(
                candidate_compiled.timelines,
                "2010-01-01",
                base=base,
                admission_context=candidate_context,
            )
        )
    else:
        candidate_compiled = compile_timelines_ex(
            base,
            [operation],
            temporal_events=(event,),
        )
        candidate_context = candidate_compiled.absence_admission_context
        assert candidate_context is not None
        with monkeypatch.context() as replacement:
            replacement.setattr(SourceAnchor, "as_jsonable", changed_anchor)
            candidate_results.append(
                materialize_pit_ex(
                    candidate_compiled.timelines,
                    "2010-01-01",
                    base=base,
                    admission_context=candidate_context,
                )
            )
        candidate_results.append(
            materialize_pit_ex(
                candidate_compiled.timelines,
                "2010-01-01",
                base=base,
                admission_context=candidate_context,
            )
        )

    assert replacement_calls == 0
    assert _absence_binding_roots(candidate_compiled) == baseline_roots
    assert candidate_compiled.timelines == baseline_compiled.timelines
    for candidate in candidate_results:
        _assert_unchanged_anchored_absence(
            baseline=baseline_materialized,
            candidate=candidate,
            address=address,
        )


def test_version_state_root_binding_replacement_does_not_cross_absence_waist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_materialization as materialization_module
    import lawvm.core.timeline_results as results_module

    base, address, operation, event = _anchored_absence_subject()
    baseline_compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    baseline_context = baseline_compiled.absence_admission_context
    assert baseline_context is not None
    baseline_materialized = materialize_pit_ex(
        baseline_compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=baseline_context,
    )
    baseline_roots = _absence_binding_roots(baseline_compiled)
    producer_binding_calls = 0
    consumer_binding_calls = 0

    def changed_producer_root(_version: ProvisionVersion) -> str:
        nonlocal producer_binding_calls
        producer_binding_calls += 1
        return "sha256:" + ("d" * 64)

    def changed_consumer_root(_version: ProvisionVersion) -> str:
        nonlocal consumer_binding_calls
        consumer_binding_calls += 1
        return "sha256:" + ("e" * 64)

    monkeypatch.setattr(
        results_module,
        "timeline_version_state_root",
        changed_producer_root,
    )
    monkeypatch.setattr(
        materialization_module,
        "timeline_version_state_root",
        changed_consumer_root,
    )
    candidate_compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    candidate_context = candidate_compiled.absence_admission_context
    assert candidate_context is not None
    candidate_materialized = materialize_pit_ex(
        candidate_compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=candidate_context,
    )

    assert producer_binding_calls == 0
    assert consumer_binding_calls == 0
    assert _absence_binding_roots(candidate_compiled) == baseline_roots
    assert candidate_compiled.timelines == baseline_compiled.timelines
    _assert_unchanged_anchored_absence(
        baseline=baseline_materialized,
        candidate=candidate_materialized,
        address=address,
    )


def test_absence_binding_collector_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module

    base, address, operation, event = _anchored_absence_subject()
    baseline_compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    baseline_context = baseline_compiled.absence_admission_context
    assert baseline_context is not None
    baseline_roots = _absence_binding_roots(baseline_compiled)
    assert len(baseline_context.write_bindings) == 1
    baseline_materialized = materialize_pit_ex(
        baseline_compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=baseline_context,
    )
    original = timeline_module.absence_write_bindings_from_timelines
    replacement_calls = 0

    def changed_collector(
        timelines: Mapping[LegalAddress, ProvisionTimeline],
    ) -> tuple[TimelineAbsenceWriteBinding, ...]:
        nonlocal replacement_calls
        replacement_calls += 1
        return tuple(
            dc_replace(
                binding,
                version_state_root="sha256:" + ("d" * 64),
            )
            for binding in original(timelines)
        )

    monkeypatch.setattr(
        timeline_module,
        "absence_write_bindings_from_timelines",
        changed_collector,
    )
    candidate_compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    candidate_context = candidate_compiled.absence_admission_context
    assert candidate_context is not None
    candidate_materialized = materialize_pit_ex(
        candidate_compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=candidate_context,
    )

    assert replacement_calls == 0
    assert len(candidate_context.write_bindings) == 1
    assert _absence_binding_roots(candidate_compiled) == baseline_roots
    assert candidate_compiled.timelines == baseline_compiled.timelines
    _assert_unchanged_anchored_absence(
        baseline=baseline_materialized,
        candidate=candidate_materialized,
        address=address,
    )


def test_absence_admission_owner_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module

    base, address, operation, event = _anchored_absence_subject()
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    context = compiled.absence_admission_context
    assert context is not None
    assert len(context.write_bindings) == 1
    baseline_roots = _absence_binding_roots(compiled)
    baseline_materialized = materialize_pit_ex(
        compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=context,
    )
    original = timeline_module._admit_replay_bound_absences
    replacement_calls = 0
    replacement_root_calls = 0

    def changed_root(_version: ProvisionVersion) -> str:
        nonlocal replacement_root_calls
        replacement_root_calls += 1
        return "sha256:" + ("e" * 64)

    def changed_admission(
        active: dict[LegalAddress, IRNode | None],
        active_versions: dict[LegalAddress, ProvisionVersion],
        *,
        as_of: str,
        migration_events: Sequence[MigrationEvent],
        admission_context: TimelineAbsenceAdmissionContext | None,
        timeline_issue_sink: list[TimelineIssue] | None,
    ) -> None:
        nonlocal replacement_calls
        replacement_calls += 1
        original(
            active,
            active_versions,
            as_of=as_of,
            migration_events=migration_events,
            admission_context=admission_context,
            timeline_issue_sink=timeline_issue_sink,
            _version_state_root=changed_root,
        )

    monkeypatch.setattr(
        timeline_module,
        "_admit_replay_bound_absences",
        changed_admission,
    )
    candidate_materialized = materialize_pit_ex(
        compiled.timelines,
        "2010-01-01",
        base=base,
        admission_context=context,
    )

    assert replacement_calls == 0
    assert replacement_root_calls == 0
    assert _absence_binding_roots(compiled) == baseline_roots
    _assert_unchanged_anchored_absence(
        baseline=baseline_materialized,
        candidate=candidate_materialized,
        address=address,
    )


def test_materialization_selection_state_rejects_unowned_combinations() -> None:
    address = LegalAddress(path=(("section", "1"),))
    with pytest.raises(ValueError, match="materialization_status"):
        MaterializationSelectionState(
            address=address,
            materialization_status=cast(Any, "python_order_won"),
        )
    with pytest.raises(ValueError, match="requires a version"):
        MaterializationSelectionState(
            address=address,
            materialization_status="selected",
        )
    version = ProvisionVersion(
        effective="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="selected"),
    )
    with pytest.raises(ValueError, match="cannot carry a version"):
        MaterializationSelectionState(
            address=address,
            materialization_status="inactive",
            version=version,
        )
    # Equal-rank precedence is an explicit ambiguity, not a Python-order
    # winner.  The production PIT materializer emits this state and it must be
    # admitted by the carrier with no version selected.
    equal_rank = MaterializationSelectionState(
        address=address,
        materialization_status="ambiguous_equal_rank",
    )
    assert equal_rank.version is None


def test_selected_typed_repeal_placeholder_emits_sourced_tombstone() -> None:
    address = LegalAddress(
        path=(
            ("section", "31"),
            ("subsection", "1"),
            ("paragraph", "5"),
        )
    )
    placeholder = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label="5",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    version = ProvisionVersion(
        effective="2009-01-01",
        content=placeholder,
        source=OperationSource(
            statute_id="2008/886",
            effective="2009-01-01",
        ),
    )

    tombstones = collect_tombstones(
        {address: None},
        {address: version},
    )

    assert len(tombstones) == 1
    assert tombstones[0].address == address
    assert tombstones[0].source_statute == "2008/886"
    assert tombstones[0].disposition == "repeal"
    assert collect_tombstones(
        {address: None},
        {address: dc_replace(version, source=None)},
    ) == ()


@pytest.mark.parametrize("action", [StructuralAction.RENUMBER, StructuralAction.REPLACE])
def test_unowned_or_non_repeal_absence_never_mints_repeal_tombstone(
    action: StructuralAction,
) -> None:
    address = LegalAddress(path=(("section", "31"),))
    version = ProvisionVersion(
        effective="2009-01-01",
        source=OperationSource(statute_id="2008/886", effective="2009-01-01"),
        replay_origin=ProvisionWriteOrigin(
            op_id=f"{action.value}-2008-886-31",
            action=action,
            original_target=address,
            landed_target=address,
        ),
    )
    assert collect_tombstones({address: None}, {address: version}) == ()
    assert collect_tombstones(
        {address: None},
        {address: dc_replace(version, replay_origin=None)},
    ) == ()


@pytest.mark.parametrize(
    ("origin", "issue_kind"),
    [
        (None, "selected_absence_missing_replay_origin"),
        ("non_repeal", "selected_absence_unchecked_replay_origin"),
        ("wrong_target", "selected_absence_unchecked_replay_origin"),
        ("renumber", "selected_absence_unchecked_replay_origin"),
        ("correct_repeal", "selected_absence_operation_context_missing"),
        ("sealed_target_tamper", "selected_absence_replay_origin_target_mismatch"),
    ],
)
def test_materialization_guard_liveness_rejects_unbound_absence(
    origin: object,
    issue_kind: str,
) -> None:
    """A forged absence must not suppress base text on the production path."""

    base = _small_statute()
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="repeal-guard-liveness",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(
            statute_id="2009/1",
            effective="2009-01-01",
        ),
        group_id="repeal-guard-liveness-group",
    )
    event = TemporalEvent(
        event_id="repeal-guard-liveness-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        source=OperationSource(
            statute_id="2009/1",
            effective="2009-01-01",
        ),
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2009-01-01",
        ),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    timelines = compile_timelines(base, [operation], temporal_events=(event,))
    version = timelines[address].versions[-1]
    if origin == "non_repeal":
        forged_origin = ProvisionWriteOrigin(
            op_id="repeal-guard-liveness",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
        )
    elif origin == "renumber":
        forged_origin = ProvisionWriteOrigin(
            op_id="repeal-guard-liveness",
            action=StructuralAction.RENUMBER,
            original_target=address,
            landed_target=address,
        )
    elif origin == "wrong_target":
        forged_origin = ProvisionWriteOrigin(
            op_id="repeal-guard-liveness",
            action=StructuralAction.REPEAL,
            original_target=address,
            landed_target=LegalAddress(path=(("section", "2"),)),
        )
    elif origin == "correct_repeal":
        forged_origin = ProvisionWriteOrigin(
            op_id="repeal-guard-liveness",
            action=StructuralAction.REPEAL,
            original_target=address,
            landed_target=address,
        )
    elif origin == "sealed_target_tamper":
        stamped_origin = version.replay_origin
        assert stamped_origin is not None
        with pytest.raises(ValueError, match="immutable compile seal"):
            dc_replace(
                stamped_origin,
                landed_target=LegalAddress(path=(("section", "2"),)),
            )
        return
    else:
        forged_origin = None
    forged_timeline = dc_replace(
        timelines[address],
        versions=(
            *timelines[address].versions[:-1],
            dc_replace(version, replay_origin=forged_origin),
        ),
    )
    tampered_timelines = dict(timelines)
    tampered_timelines[address] = forged_timeline

    admission_context = (
        None
        if origin == "correct_repeal"
        else build_timeline_absence_admission_context(
            base,
            (operation,),
            temporal_events=(event,),
        )
    )
    result = materialize_pit_ex(
        tampered_timelines,
        "2010-01-01",
        base=base,
        admission_context=admission_context,
    )

    assert any(issue.kind == issue_kind for issue in result.issues)
    assert any(
        child.kind is IRNodeKind.SECTION and child.label == "1"
        for child in result.statute.body.children
    )
    assert not any(
        tomb.address == address and tomb.disposition == "repeal"
        for tomb in result.tombstones
    )


def test_absence_context_rejects_curated_or_altered_operation_population() -> None:
    """A compile-owned absence context cannot be narrowed or sequence-edited."""

    base = _small_statute()
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="repeal-context-population",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
        group_id="repeal-context-population-group",
    )
    event = TemporalEvent(
        event_id="repeal-context-population-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        activation_rule=ActivationRule(
            kind="fixed_date", effective_date="2009-01-01"
        ),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    context = compiled.absence_admission_context
    assert context is not None
    with pytest.raises(ValueError, match="accepted operation root"):
        dc_replace(context, operations=(), accepted_operation_root=context.accepted_operation_root)
    altered = dc_replace(operation, sequence=2)
    with pytest.raises(ValueError, match="accepted operation root"):
        dc_replace(
            context,
            operations=(altered,),
            accepted_operation_root=context.accepted_operation_root,
        )


def test_post_compile_retarget_cannot_authorize_absence_at_unrelated_address() -> None:
    """A lineage/presentation copy must not mint a new repeal occurrence."""

    base = _small_statute()
    section_one = LegalAddress(path=(("section", "1"),))
    section_two = LegalAddress(path=(("section", "2"),))
    operation = LegalOperation(
        op_id="repeal-retarget-guard",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=section_one,
        source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
        group_id="repeal-retarget-guard-group",
    )
    event = TemporalEvent(
        event_id="repeal-retarget-guard-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2009-01-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,))
    context = compiled.absence_admission_context
    assert context is not None
    original = compiled.timelines[section_one].versions[-1]
    origin = original.replay_origin
    assert origin is not None
    assert type(origin) is ProvisionWriteOrigin
    assert origin.compile_context_root()

    retargeted_origin = origin._retarget_for_compilation(section_two)
    assert retargeted_origin.compile_context_root() == ""
    forged_version = dc_replace(original, replay_origin=retargeted_origin)
    forged_timelines = dict(compiled.timelines)
    forged_timelines[section_two] = ProvisionTimeline(
        address=section_two,
        versions=(forged_version,),
    )

    result = materialize_pit_ex(
        forged_timelines,
        "2010-01-01",
        base=base,
        admission_context=context,
    )

    assert any(
        issue.kind in {
            "selected_absence_unchecked_replay_origin",
            "selected_absence_replay_origin_target_mismatch",
        }
        and issue.address == section_two
        for issue in result.issues
    )
    assert any(
        child.kind is IRNodeKind.SECTION and child.label == "2"
        for child in result.statute.body.children
    )


def test_absence_binding_rejects_selection_state_tampering() -> None:
    """Applicability and other selection fields are bound by the write row."""

    base = _small_statute()
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="repeal-selection-state-guard",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
        group_id="repeal-selection-state-guard-group",
    )
    event = TemporalEvent(
        event_id="repeal-selection-state-guard-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2009-01-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,))
    context = compiled.absence_admission_context
    assert context is not None
    version = compiled.timelines[address].versions[-1]
    tampered = dc_replace(
        version,
        applicability=(
            # The original compile row has no scope predicate.  Adding one
            # after the fold must invalidate its immutable version-state root.
            ScopePredicate(dimension="territory", includes=frozenset({"FI"})),
        ),
    )
    tampered_timelines = dict(compiled.timelines)
    tampered_timelines[address] = ProvisionTimeline(
        address=address,
        versions=(*compiled.timelines[address].versions[:-1], tampered),
    )

    result = materialize_pit_ex(
        tampered_timelines,
        "2010-01-01",
        base=base,
        territory="FI",
        admission_context=context,
    )

    assert any(
        issue.kind == "selected_absence_write_binding_mismatch"
        and issue.address == address
        for issue in result.issues
    )
    assert any(
        child.kind is IRNodeKind.SECTION and child.label == "1"
        for child in result.statute.body.children
    )


def test_timeline_cli_as_of_requires_checked_repeal_context(capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI must not print stale base text when absence authority is missing."""

    base = _small_statute()
    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="timeline-cli-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
        group_id="timeline-cli-repeal-group",
    )
    event = TemporalEvent(
        event_id="timeline-cli-repeal-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2009-01-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2009-01-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,))
    context = compiled.absence_admission_context
    assert context is not None

    _cmd_as_of(
        compiled.timelines,
        "2010-01-01",
        base,
        lambda node: node.text,
        materialize_pit_ex,
        admission_context=context,
        required_effect_influence_account=None,
    )
    assert "Ensimmainen" not in capsys.readouterr().out

    with pytest.raises(SystemExit, match="2"):
        _cmd_as_of(
            compiled.timelines,
            "2010-01-01",
            base,
            lambda node: node.text,
            materialize_pit_ex,
            required_effect_influence_account=None,
        )
    assert "selected_absence_operation_context_missing" in capsys.readouterr().err


def test_timeline_cli_as_of_ordinary_none_influence_stays_materialized(
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = _small_statute()
    compiled = compile_timelines_ex(base, [])
    assert compiled.required_effect_influence_account is None

    _cmd_as_of(
        compiled.timelines,
        "2010-01-01",
        base,
        irnode_to_text,
        materialize_pit_ex,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    captured = capsys.readouterr()
    assert "Ensimmainen pykala." in captured.out
    assert "timeline materialization withheld" not in captured.err


def test_timeline_cli_main_forwards_active_influence_and_withholds_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Production ``_main`` must forward the exact Core-produced account."""

    import asyncio
    from types import SimpleNamespace

    base = IRStatute(
        statute_id=_AFFECTED,
        title="Checked influence CLI",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="3",
                    children=(
                        IRNode(kind=IRNodeKind.CONTENT, text="3 § Live wording."),
                    ),
                ),
            ),
        ),
    )
    history = _account((_unresolved(),), ())
    compiled = compile_timelines_ex(
        base,
        [],
        checked_transition_history_input=history,
    )
    influence = compiled.required_effect_influence_account
    assert influence is history.influence_account
    assert influence is not None
    assert influence.influence_count > 0

    master = SimpleNamespace(
        timelines=compiled.timelines,
        title=base.title,
        ctx=SimpleNamespace(base_ir=base.body),
        products=SimpleNamespace(
            absence_admission_context=compiled.absence_admission_context,
            required_effect_influence_account=influence,
        ),
    )
    forwarded: dict[str, object] = {}
    real_materialize = materialize_pit_ex

    def _spy_materialize(*args: Any, **kwargs: Any) -> Any:
        forwarded["required_effect_influence_account"] = kwargs.get(
            "required_effect_influence_account"
        )
        return real_materialize(*args, **kwargs)

    monkeypatch.setattr(
        "lawvm.finland.replay_request.call_replay_xml",
        lambda *_args, **_kwargs: master,
    )
    monkeypatch.setattr("lawvm.core.timeline.materialize_pit_ex", _spy_materialize)

    args = SimpleNamespace(
        statute_id=_AFFECTED,
        list=False,
        provision=None,
        as_of="2026-01-26",
        export=None,
        query_type="governing",
    )
    with pytest.raises(SystemExit, match="2"):
        asyncio.run(timeline_main(args))
    captured = capsys.readouterr()
    assert forwarded["required_effect_influence_account"] is influence
    assert "timeline materialization withheld: degraded_timeline_issues" in captured.err
    assert "required_effect_influence_active" in captured.err
    assert "3 § Live wording." not in captured.out
    assert f"=== {_AFFECTED} at 2026-01-26" not in captured.out


def test_materialize_pit_ex_admits_move_event_source_vacancy() -> None:
    """A proved move MigrationEvent may vacate the RENUMBER source in PIT.

    2010/182 §33/§34 reparent as ``move`` events.  The compile waist writes a
    RENUMBER source tombstone; withholding that absence because the event kind
    is not the string ``renumber`` rehydrates the old chapter address.
    """

    source = LegalAddress(path=(("chapter", "6"), ("section", "33")))
    destination = LegalAddress(path=(("chapter", "5"), ("section", "33")))
    base = IRStatute(
        statute_id="2010/182",
        title="Move vacancy",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="31", text="kept"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="33", text="old home"),
                    ),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="move-33",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        source=OperationSource(
            statute_id="2020/766",
            enacted="2020-11-13",
            effective="2021-01-01",
        ),
        group_id="move-33-group",
    )
    event = TemporalEvent(
        event_id="move-33-commence",
        group_id=operation.group_id,
        kind="commence",
        effective="2021-01-01",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2021-01-01",
        ),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        migration_events=(
            MigrationEvent(
                event_id="move-33-event",
                kind="move",
                from_address=source,
                to_address=destination,
                effective="2021-01-01",
                source_statute="2020/766",
            ),
        ),
    )
    assert compiled.absence_admission_context is not None
    result = materialize_pit_ex(
        compiled.timelines,
        "2021-06-01",
        base=base,
        migration_events=(
            MigrationEvent(
                event_id="move-33-event",
                kind="move",
                from_address=source,
                to_address=destination,
                effective="2021-01-01",
                source_statute="2020/766",
            ),
        ),
        admission_context=compiled.absence_admission_context,
        version_index_account=compiled.version_index_account,
    )
    chapters = {
        child.label: [
            grand.label
            for grand in child.children
            if grand.kind is IRNodeKind.SECTION
        ]
        for child in result.statute.body.children
        if child.kind is IRNodeKind.CHAPTER
    }
    assert chapters.get("5") == ["31", "33"]
    assert "33" not in chapters.get("6", [])
    assert not any(
        issue.kind == "selected_absence_migration_evidence_missing"
        for issue in result.issues
    )


def test_materialize_pit_ex_complete_section_does_not_rehydrate_prior_siblings() -> None:
    """A later complete section plus a later mom2 overlay must not revive mom3.

    1989/819 §15: 1995/1595 is a source-complete whole-section replace;
    1998/1103 overlays subsection 2 only.  If the 1995 version is not named
    ``complete_subtree``, the older mom3 sibling rehydrates beside the new
    heading and mom1.
    """

    section = LegalAddress(path=(("section", "15"),))
    mom1 = LegalAddress(path=(("section", "15"), ("subsection", "1")))
    mom2 = LegalAddress(path=(("section", "15"), ("subsection", "2")))
    mom3 = LegalAddress(path=(("section", "15"), ("subsection", "3")))

    def _subsection(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)

    prior_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="15",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="prior heading"),
            _subsection("1", "prior mom1"),
            _subsection("2", "prior mom2"),
            _subsection("3", "prior mom3"),
        ),
    )
    complete_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="15",
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="complete heading"),
            _subsection("1", "complete mom1"),
            _subsection("2", "complete mom2"),
        ),
    )
    later_mom2 = _subsection("2", "later mom2 overlay")
    base = IRStatute(
        statute_id="1989/819",
        title="Complete section residual",
        body=IRNode(kind=IRNodeKind.BODY, children=(prior_section,)),
    )
    prior_source = OperationSource(statute_id="1993/7", effective="1993-01-15")
    complete_source = OperationSource(statute_id="1995/1595", effective="1996-01-01")
    later_source = OperationSource(statute_id="1998/1103", effective="1999-03-01")

    def _version(
        *,
        effective: str,
        content: IRNode,
        source: OperationSource,
        ownership: str = "unresolved",
    ) -> ProvisionVersion:
        return ProvisionVersion(
            effective=effective,
            enacted=effective,
            content=content,
            source=source,
            snapshot_ownership=ownership,
        )

    timelines = {
        section: ProvisionTimeline(
            address=section,
            versions=(
                _version(
                    effective="1993-01-15",
                    content=prior_section,
                    source=prior_source,
                    ownership="complete_subtree",
                ),
                _version(
                    effective="1996-01-01",
                    content=complete_section,
                    source=complete_source,
                    ownership="complete_subtree",
                ),
            ),
        ),
        mom1: ProvisionTimeline(
            address=mom1,
            versions=(
                _version(
                    effective="1993-01-15",
                    content=_subsection("1", "prior mom1"),
                    source=prior_source,
                ),
                _version(
                    effective="1996-01-01",
                    content=_subsection("1", "complete mom1"),
                    source=complete_source,
                ),
            ),
        ),
        mom2: ProvisionTimeline(
            address=mom2,
            versions=(
                _version(
                    effective="1993-01-15",
                    content=_subsection("2", "prior mom2"),
                    source=prior_source,
                ),
                _version(
                    effective="1996-01-01",
                    content=_subsection("2", "complete mom2"),
                    source=complete_source,
                ),
                _version(
                    effective="1999-03-01",
                    content=later_mom2,
                    source=later_source,
                    ownership="node_only",
                ),
            ),
        ),
        mom3: ProvisionTimeline(
            address=mom3,
            versions=(
                _version(
                    effective="1993-01-15",
                    content=_subsection("3", "prior mom3"),
                    source=prior_source,
                ),
            ),
        ),
    }
    result = materialize_pit_ex(timelines, "1999-06-01", base=base)
    materialized = result.statute.body.children[0]
    assert materialized.kind is IRNodeKind.SECTION
    text = " ".join(irnode_to_text(materialized).split())
    assert "complete heading" in text
    assert "complete mom1" in text
    assert "later mom2 overlay" in text
    assert "prior mom1" not in text
    assert "prior mom2" not in text
    assert "prior mom3" not in text
    assert "prior heading" not in text
    children = [
        (child.kind, child.label, child.text)
        for child in materialized.children
        if child.kind is IRNodeKind.SUBSECTION
    ]
    assert children == [
        (IRNodeKind.SUBSECTION, "1", "complete mom1"),
        (IRNodeKind.SUBSECTION, "2", "later mom2 overlay"),
    ]


def test_materialize_pit_ex_complete_chapter_does_not_rehydrate_omitted_placeholder() -> None:
    """A complete chapter snapshot must not rehydrate an omitted section shell.

    2010/76 chapter 7: 2021/674 replaces the chapter with sections 1 and 2 and
    emits a same-wave repeal placeholder for omitted §3.  If that placeholder
    stays selected beside the complete parent, PIT shows a hollow section 3.
    """

    chapter = LegalAddress(path=(("chapter", "7"),))
    section_1 = LegalAddress(path=(("chapter", "7"), ("section", "1")))
    section_2 = LegalAddress(path=(("chapter", "7"), ("section", "2")))
    section_3 = LegalAddress(path=(("chapter", "7"), ("section", "3")))

    def _section(label: str, text: str, *, placeholder: bool = False) -> IRNode:
        attrs = (
            {
                "lawvm_repeal_placeholder": "1",
                "lawvm_materialize_as_absent_under_detached_horizon": "1",
            }
            if placeholder
            else {}
        )
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            text="" if placeholder else text,
            attrs=attrs,
        )

    prior_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            _section("1", "prior 1"),
            _section("2", "prior 2"),
            _section("3", "prior 3"),
        ),
    )
    complete_chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="7",
        children=(
            _section("1", "complete 1"),
            _section("2", "complete 2"),
        ),
    )
    base = IRStatute(
        statute_id="2010/76",
        title="Complete chapter omission",
        body=IRNode(kind=IRNodeKind.BODY, children=(prior_chapter,)),
    )
    prior_source = OperationSource(statute_id="2010/76", effective="2010-01-01")
    complete_source = OperationSource(statute_id="2021/674", effective="2021-08-01")

    def _version(
        *,
        effective: str,
        content: IRNode,
        source: OperationSource,
        ownership: str = "unresolved",
    ) -> ProvisionVersion:
        return ProvisionVersion(
            effective=effective,
            enacted=effective,
            content=content,
            source=source,
            snapshot_ownership=ownership,
        )

    timelines = {
        chapter: ProvisionTimeline(
            address=chapter,
            versions=(
                _version(
                    effective="2010-01-01",
                    content=prior_chapter,
                    source=prior_source,
                ),
                _version(
                    effective="2021-08-01",
                    content=complete_chapter,
                    source=complete_source,
                    ownership="complete_subtree",
                ),
            ),
        ),
        section_1: ProvisionTimeline(
            address=section_1,
            versions=(
                _version(
                    effective="2010-01-01",
                    content=_section("1", "prior 1"),
                    source=prior_source,
                ),
                _version(
                    effective="2021-08-01",
                    content=_section("1", "complete 1"),
                    source=complete_source,
                ),
            ),
        ),
        section_2: ProvisionTimeline(
            address=section_2,
            versions=(
                _version(
                    effective="2010-01-01",
                    content=_section("2", "prior 2"),
                    source=prior_source,
                ),
                _version(
                    effective="2021-08-01",
                    content=_section("2", "complete 2"),
                    source=complete_source,
                ),
            ),
        ),
        section_3: ProvisionTimeline(
            address=section_3,
            versions=(
                _version(
                    effective="2010-01-01",
                    content=_section("3", "prior 3"),
                    source=prior_source,
                ),
                _version(
                    effective="2021-08-01",
                    content=_section("3", "", placeholder=True),
                    source=complete_source,
                    ownership="tombstone",
                ),
            ),
        ),
    }
    result = materialize_pit_ex(timelines, "2021-08-01", base=base)
    materialized = result.statute.body.children[0]
    assert materialized.kind is IRNodeKind.CHAPTER
    sections = [
        (child.label, child.text, child.attrs.get("lawvm_repeal_placeholder"))
        for child in materialized.children
        if child.kind is IRNodeKind.SECTION
    ]
    assert sections == [("1", "complete 1", None), ("2", "complete 2", None)]


def test_materialize_pit_ex_same_day_marked_repeal_is_shell_not_prior_text() -> None:
    """A detached-horizon repeal on its effective day keeps a tombstone shell.

    1998/461 §§16–19 and 1990/845 §31a sit on the official as_of day.  The
    prior live body must not win, and the address must not disappear.
    """

    address = LegalAddress(path=(("section", "16"),))
    prior = IRNode(kind=IRNodeKind.SECTION, label="16", text="Tukisopimus")
    base = IRStatute(
        statute_id="1998/461",
        title="Same-day repeal shell",
        body=IRNode(kind=IRNodeKind.BODY, children=(prior,)),
    )
    operation = LegalOperation(
        op_id="repeal-16",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(
            statute_id="2003/750",
            enacted="2003-08-14",
            effective="2003-09-01",
        ),
        group_id="repeal-16-group",
        provenance_tags=("lawvm:materialize_as_absent_under_detached_horizon",),
        snapshot_ownership="tombstone",
    )
    event = TemporalEvent(
        event_id="repeal-16-commence",
        group_id=operation.group_id,
        kind="commence",
        effective="2003-09-01",
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2003-09-01",
        ),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
    )
    result = materialize_pit_ex(
        compiled.timelines,
        "2003-09-01",
        base=base,
        expires_as_of="2003-08-14",
        admission_context=compiled.absence_admission_context,
        version_index_account=compiled.version_index_account,
    )
    section = result.statute.body.children[0]
    assert section.kind is IRNodeKind.SECTION
    assert section.label == "16"
    assert section.attrs.get("lawvm_repeal_placeholder") == "1"
    assert "Tukisopimus" not in irnode_to_text(section)
    indexed = [
        item
        for item in (compiled.version_index_account.operation_items if compiled.version_index_account else ())
        if item.address == address
    ]
    assert indexed
    assert indexed[0].snapshot_ownership is TimelineSnapshotOwnership.TOMBSTONE


def test_materialize_pit_ex_complete_parent_keeps_owned_child_at_temporary_expiry() -> None:
    """A named complete parent at a temporary child's expiry keeps its payload.

    Attrs on the parent payload are not proof that the parent owns the complete
    waist must carry ``snapshot_ownership=complete_subtree`` onto the version
    that materialize_pit_ex consumes.
    """

    section = LegalAddress(path=(("section", "4"),))
    child = LegalAddress(path=(("section", "4"), ("subsection", "2")))
    base = IRStatute(
        statute_id="test/complete-parent-handoff",
        title="Complete parent handoff",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="4",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="base child"),
                    ),
                ),
            ),
        ),
    )
    temp_op = LegalOperation(
        op_id="temp-child",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=child,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="temporary child"),
        source=OperationSource(
            statute_id="2022/1018",
            enacted="2022-12-08",
            effective="2023-01-01",
            expires="2026-01-01",
        ),
        group_id="temp-child-group",
    )
    complete_op = LegalOperation(
        op_id="complete-parent",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=section,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="4",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="2",
                    text="permanent replacement",
                ),
            ),
        ),
        source=OperationSource(
            statute_id="2025/1024",
            enacted="2025-11-20",
            effective="2026-01-01",
        ),
        group_id="complete-parent-group",
        snapshot_ownership="complete_subtree",
    )
    events = (
        TemporalEvent(
            event_id="temp-commence",
            group_id=temp_op.group_id,
            kind="commence",
            effective="2023-01-01",
            activation_rule=ActivationRule(
                kind="fixed_date",
                effective_date="2023-01-01",
            ),
            scope=TemporalScope(target_statute=base.statute_id),
        ),
        TemporalEvent(
            event_id="complete-commence",
            group_id=complete_op.group_id,
            kind="commence",
            effective="2026-01-01",
            activation_rule=ActivationRule(
                kind="fixed_date",
                effective_date="2026-01-01",
            ),
            scope=TemporalScope(target_statute=base.statute_id),
        ),
    )
    compiled = compile_timelines_ex(
        base,
        [temp_op, complete_op],
        temporal_events=events,
    )
    result = materialize_pit_ex(
        compiled.timelines,
        "2026-01-01",
        base=base,
        admission_context=compiled.absence_admission_context,
        version_index_account=compiled.version_index_account,
    )
    text = " ".join(irnode_to_text(result.statute.body).split())
    assert "permanent replacement" in text
    assert "temporary child" not in text
    parent_versions = compiled.timelines[section].versions
    assert any(
        version.snapshot_ownership == "complete_subtree"
        and version.source is not None
        and version.source.statute_id == "2025/1024"
        for version in parent_versions
    )


def _project_moved_timelines(timelines, migration_events, *, as_of: str):
    def _resolve(address, events, as_of_date):
        return current_address_with_prefix_migrations_from_events(
            address,
            events,
            as_of_date=as_of_date,
        )

    rekeyed = rekey_timelines_with_migration_events(
        timelines,
        migration_events,
        as_of_date=as_of,
        current_address_with_prefix_migrations_fn=_resolve,
        address_prefix_matches=_address_prefix_matches,
    )
    classification = classify_materialization_lineage_bridge(
        timelines,
        migration_events,
        as_of_date=as_of,
        address_prefix_matches=_address_prefix_matches,
    )
    decision = choose_materialization_lineage_decision(
        raw_timelines=dict(timelines),
        rekeyed_timelines=rekeyed,
        migration_events=migration_events,
        native_rebirth_after_renumber=classification.native_rebirth_after_renumber,
        leaf_stable_scope_renumber=classification.leaf_stable_scope_renumber,
        noncolliding_scope_migrations=classification.noncolliding_scope_migrations,
        destination_occupancy_collision=classification.destination_occupancy_collision,
    )
    return rekeyed, decision


def test_retarget_preserves_snapshot_ownership_through_materialization() -> None:
    """A moved complete snapshot drops omitted children; a sparse one keeps base text.

    Both the raw migration projection and rekey call the same retarget adapter.
    The assembled statute is the observation, not the helper's field copy.
    """

    section = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    base = IRStatute(
        statute_id="test/retarget-snapshot-ownership",
        title="Retarget snapshot ownership",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="2",
                            children=(
                                IRNode(kind=IRNodeKind.NUM, text="2"),
                                IRNode(kind=IRNodeKind.CONTENT, text="Old text"),
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    text="Retired rule",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    complete = LegalOperation(
        op_id="complete-section",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=section,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="2",
            children=(
                IRNode(kind=IRNodeKind.NUM, text="2"),
                IRNode(kind=IRNodeKind.CONTENT, text="New complete text"),
            ),
        ),
        source=OperationSource(
            statute_id="2020/1",
            enacted="2020-01-01",
            effective="2020-01-01",
        ),
        group_id="g-complete-section",
        snapshot_ownership="complete_subtree",
    )
    compiled = compile_timelines_ex(
        base,
        [complete],
        base_date="1990-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="ev-complete-section",
                group_id="g-complete-section",
                kind="commence",
                effective="2020-01-01",
                activation_rule=ActivationRule(
                    kind="fixed_date",
                    effective_date="2020-01-01",
                ),
                scope=TemporalScope(target_statute=base.statute_id),
                source=complete.source,
            ),
        ),
    )
    assert compiled.version_index_account is not None
    assert any(
        item.snapshot_ownership is TimelineSnapshotOwnership.COMPLETE_SUBTREE
        for item in compiled.version_index_account.operation_items
    )
    chapter_move = (
        MigrationEvent(
            event_id="mig:chapter-1-to-2",
            kind="renumber",
            from_address=LegalAddress(path=(("chapter", "1"),)),
            to_address=LegalAddress(path=(("chapter", "2"),)),
            effective="2021-01-01",
            source_statute="2021/1",
        ),
    )
    raw = materialize_pit_ex(
        compiled.timelines,
        "2022-01-01",
        base=base,
        migration_events=chapter_move,
        version_index_account=compiled.version_index_account,
    )
    _rekeyed, decision = _project_moved_timelines(
        compiled.timelines,
        chapter_move,
        as_of="2022-01-01",
    )
    moved_section = LegalAddress(path=(("chapter", "2"), ("section", "2")))
    assert any(
        version.snapshot_ownership == "complete_subtree"
        for version in _rekeyed[moved_section].versions
    )
    rekeyed = materialize_pit_ex(
        decision.timelines,
        "2022-01-01",
        base=base,
        lineage_plan=decision.lineage_plan,
        version_index_account=compiled.version_index_account,
    )
    finland_rekeyed = _finland_rekey_timelines(
        dict(compiled.timelines),
        chapter_move,
        as_of="2022-01-01",
    )
    finland = materialize_pit_ex(
        finland_rekeyed,
        "2022-01-01",
        base=base,
        lineage_plan=decision.lineage_plan,
        version_index_account=compiled.version_index_account,
    )
    for result in (raw, rekeyed):
        text = " ".join(irnode_to_text(result.statute.body).split())
        assert text == "2 New complete text"
    finland_text = " ".join(irnode_to_text(finland.statute.body).split())
    assert "Retired rule" not in finland_text
    assert "New complete text" in finland_text

    sparse_source = LegalAddress(path=(("section", "9"),))
    sparse_base = IRStatute(
        statute_id="test/retarget-sparse-overlay",
        title="Retarget sparse overlay",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.NUM, text="2"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Kept base"),
                        IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Old two"),
                    ),
                ),
            ),
        ),
    )
    sparse_timelines = {
        sparse_source: ProvisionTimeline(
            address=sparse_source,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION,
                        label="9",
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="9"),
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="2",
                                text="Overlay two",
                            ),
                        ),
                    ),
                    source=OperationSource(
                        statute_id="2020/2",
                        enacted="2020-01-01",
                        effective="2020-01-01",
                    ),
                    snapshot_ownership="sparse_overlay",
                ),
            ),
        ),
    }
    section_move = (
        MigrationEvent(
            event_id="mig:section-9-to-2",
            kind="renumber",
            from_address=sparse_source,
            to_address=LegalAddress(path=(("section", "2"),)),
            effective="2021-01-01",
            source_statute="2021/1",
        ),
    )
    sparse_raw = materialize_pit_ex(
        sparse_timelines,
        "2022-01-01",
        base=sparse_base,
        migration_events=section_move,
    )
    _sparse_rekeyed, sparse_decision = _project_moved_timelines(
        sparse_timelines,
        section_move,
        as_of="2022-01-01",
    )
    assert (
        _sparse_rekeyed[LegalAddress(path=(("section", "2"),))].versions[0].snapshot_ownership
        == "sparse_overlay"
    )
    sparse_rekeyed = materialize_pit_ex(
        sparse_decision.timelines,
        "2022-01-01",
        base=sparse_base,
        lineage_plan=sparse_decision.lineage_plan,
    )
    for result in (sparse_raw, sparse_rekeyed):
        text = " ".join(irnode_to_text(result.statute.body).split())
        assert text == "2 Kept base Overlay two"
        assert "Old two" not in text


def test_timeline_cli_provision_does_not_call_every_absence_repealed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Raw absence display distinguishes renumber vacancy from repeal."""

    address = LegalAddress(path=(("section", "1"),))
    operation = LegalOperation(
        op_id="timeline-cli-renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=address,
        destination=LegalAddress(path=(("section", "2"),)),
        source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
    )
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(
                    effective="2009-01-01",
                    content=None,
                    source=operation.source,
                    operation_sequence=1,
                    replay_origin=ProvisionWriteOrigin.from_operation(
                        operation,
                        address,
                        resolved_effective="2009-01-01",
                    ),
                ),
            ),
        ),
    }

    _cmd_provision(timelines, "section:1")
    output = capsys.readouterr().out
    assert "VACANCY (renumber; not a repeal)" in output
    assert "TOMBSTONE (repeal)" not in output


def test_timeline_cli_provision_shows_checked_contribution_grouping_work(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Checked landed contribution keeps its grouping work in lineage display."""

    _terminal, _producer, candidate, address, workspace = _contribution_land_fixture()
    _land_contribution_primary(workspace, _producer, candidate, address)
    bundle = workspace.finish()
    verification = verify_timeline_frozen_output(bundle.frozen_product)
    assert type(verification) is TimelineOutputVerificationAgreement

    version = bundle.timelines[address].versions[0]
    assert version.source is None
    assert version.content is not None

    _cmd_provision(bundle.timelines, "section:3")
    output = capsys.readouterr().out
    # ``2026/87`` is the canonical fixture affecting work (``_AFFECTING``),
    # read off the rendered row — not computed from any narrowing helper.
    assert "2026/87" in output
    assert "TOMBSTONE" not in output
    assert "unowned" not in output
    assert "NO CONTENT" not in output
    assert "repeal" not in output


def test_timeline_cli_provision_none_contribution_renders_factual_row(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Synthetic content-None contribution adverse: no crash, provenance kept.

    Constructor-admitted only (not a CORE-4 generated output, which copies
    ``terminal.landed_section``); it cannot witness absence bindings or a
    repeal tombstone. Same consumer and matching target/date as the checked
    positive.
    """

    address = LegalAddress(path=(("section", "3"),))
    origin = _origin_derivation().origin
    assert type(origin) is CommittedContributionWriteOrigin
    version = ProvisionVersion(
        effective="2026-01-26", content=None, replay_origin=origin
    )
    timelines = {
        address: ProvisionTimeline(address=address, versions=(version,)),
    }

    _cmd_provision(timelines, "section:3")
    output = capsys.readouterr().out
    assert "NO CONTENT (committed contribution origin)" in output
    assert "2026/87" in output
    assert "unowned" not in output
    assert "TOMBSTONE" not in output
    assert "VACANCY" not in output
    assert "repeal" not in output


def test_timeline_cli_provision_preserves_operation_and_unowned_rows(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Existing operation/unowned/content-present rows render unchanged."""

    address = LegalAddress(path=(("section", "1"),))

    def _operation_version(
        action: StructuralAction, op_id: str, effective: str
    ) -> ProvisionVersion:
        operation = LegalOperation(
            op_id=op_id,
            sequence=1,
            action=action,
            target=address,
            source=OperationSource(statute_id="2009/1", effective="2009-01-01"),
        )
        return ProvisionVersion(
            effective=effective,
            content=None,
            source=operation.source,
            operation_sequence=1,
            replay_origin=ProvisionWriteOrigin.from_operation(
                operation,
                address,
                resolved_effective=effective,
            ),
        )

    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(effective="2009-01-01", content=None),
                _operation_version(StructuralAction.REPLACE, "", "2010-01-01"),
                _operation_version(StructuralAction.REPEAL, "x:repeal", "2011-01-01"),
                _operation_version(StructuralAction.REPLACE, "x:replace", "2012-01-01"),
                ProvisionVersion(
                    effective="2013-01-01",
                    content=IRNode(kind=IRNodeKind.SECTION, label="1", children=()),
                    source=OperationSource(
                        statute_id="2009/1", effective="2009-01-01"
                    ),
                    operation_sequence=1,
                    replay_origin=None,
                ),
            ),
        ),
    }

    _cmd_provision(timelines, "section:1")
    output = capsys.readouterr().out
    assert output.count("ABSENCE (unowned; not a repeal)") == 2
    assert "TOMBSTONE (repeal)" in output
    assert "ABSENCE (replace; not a repeal)" in output
    assert "[2009/1]" in output
    assert "NO CONTENT" not in output
    assert "source-grouping work" not in output

    with pytest.raises(SystemExit) as exc:
        _cmd_provision(timelines, "section:9")
    assert exc.value.code == 2
    assert "LAWVM_TIMELINE_PROVISION_UNRESOLVED" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# (a) statute identity + partition (no corpus required)
# ---------------------------------------------------------------------------


def test_staged_value_equals_plain_materialize_pit() -> None:
    statute = _small_statute()
    timelines = compile_timelines(statute, [])
    as_of = "2020-01-01"

    staged = materialize_pit_staged(timelines, as_of, base=statute)
    plain = materialize_pit(timelines, as_of, base=statute)

    assert isinstance(staged, StageResult)
    # The value path is byte-identical: the un-sever only ADDS the account.
    assert staged.value == plain


def test_compile_timelines_label_normalizer_preserves_noop_labels_and_applies_changes() -> None:
    statute = _small_statute()

    unchanged = compile_timelines(statute, [], label_norm=lambda label: label)
    unchanged_paths = {address.path for address in unchanged}
    assert (("section", "1"),) in unchanged_paths
    assert (("section", "2"),) in unchanged_paths

    normalized = compile_timelines(
        statute,
        [],
        label_norm=lambda label: f"normalized-{label}",
    )
    normalized_paths = {address.path for address in normalized}
    assert (("section", "normalized-1"),) in normalized_paths
    assert (("section", "normalized-2"),) in normalized_paths
    assert (("section", "1"),) not in normalized_paths


def test_staged_coverage_is_a_partition() -> None:
    statute = _small_statute()
    timelines = compile_timelines(statute, [])
    staged = materialize_pit_staged(timelines, "2020-01-01", base=statute)

    coverage = staged.coverage
    assert coverage.unit == "addresses"
    assert coverage.totality_claimed is True
    # owned + benign + residual + violation == total (no leak).
    assert coverage.is_partition()
    # A clean compile selects addresses with no ambiguity and no blocking issue.
    assert coverage.owned == coverage.total
    assert coverage.residual == 0


# ---------------------------------------------------------------------------
# (b) clean materialization -> violation 0, clean guard passes
# ---------------------------------------------------------------------------


def test_clean_materialization_passes_the_clean_guard() -> None:
    statute = _small_statute()
    timelines = compile_timelines(statute, [])
    staged = materialize_pit_staged(timelines, "2020-01-01", base=statute)

    assert staged.coverage.violation == 0
    assert not staged.has_blocking_residual()
    # The cert self-check guard accepts a clean materialization.
    _require_clean_materialization_stage(staged)


def test_incomplete_materialization_partition_forbids_clean_guard() -> None:
    """Zero known violations do not certify an incomplete denominator."""
    staged = StageResult(
        value=None,
        coverage=CoverageCertificate(
            unit="addresses",
            total=2,
            owned=1,
        ),
    )

    assert staged.coverage.violation == 0
    assert staged.coverage.is_partition() is False
    assert not staged.has_blocking_residual()
    with pytest.raises(BundleSelfCheckError, match="complete total partition"):
        _require_clean_materialization_stage(staged)


def test_incomplete_materialization_partition_forbids_verify_consumer() -> None:
    """The committed-row verifier repeats the totality gate, not just hashes."""
    row = build_stage_account_row(
        STAGE_TIMELINE_MATERIALIZATION,
        StageResult(
            value=None,
            coverage=CoverageCertificate(
                unit="addresses",
                total=2,
                owned=1,
            ),
        ),
    )
    committed = json.loads(canonical_json_bytes(row).decode("ascii"))

    with pytest.raises(
        BundleSelfCheckError,
        match="coverage claims totality|complete total partition",
    ):
        _verify_materialization_stage_clean([committed])


def test_plain_materialization_refuses_any_degraded_result() -> None:
    """The shared value waist refuses timeline degradation as well as scope gaps."""
    statute = IRStatute(
        statute_id="test/duplicate-parts",
        title="Duplicate parts",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    text="First part",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="1",
                            text="Chapter",
                        ),
                    ),
                ),
                IRNode(kind=IRNodeKind.PART, label="2", text="Second part"),
            ),
        ),
    )
    timelines = compile_timelines(statute, [])

    staged = materialize_pit_staged(
        timelines,
        "2025-01-01",
        base=statute,
    )
    with pytest.raises(MaterializationUnavailableError) as excinfo:
        materialize_pit(
            timelines,
            "2025-01-01",
            base=statute,
        )

    assert excinfo.value.materialization_status == "degraded_timeline_issues"
    assert excinfo.value.http_status == 503
    assert "timeline.duplicate_same_label_child_carried_continuity" in (
        issue.rule_id for issue in excinfo.value.blocking_issues
    )
    continuity_residuals = tuple(
        residual
        for residual in staged.residuals
        if residual.reason == "timeline.duplicate_same_label_child_carried_continuity"
    )
    assert staged.has_blocking_residual()
    assert len(continuity_residuals) == 1
    assert tuple(
        (child.label, child.text)
        for child in staged.value.body.children
        if child.kind is IRNodeKind.PART
    ) == (("2", "First part"), ("2", "Second part"))


def test_refusal_selector_override_cannot_diverge_from_certificate() -> None:
    """A caller cannot relabel a refusal with a different PIT selector."""
    statute = IRStatute(
        statute_id="test/selector",
        title="Selector",
        body=IRNode(kind=IRNodeKind.BODY, children=()),
    )
    result = MaterializationResult(
        materialization_status="degraded_timeline_issues",
        statute=statute,
        issues=(
            TimelineIssue(
                kind="selected_absence_missing_replay_origin",
                message="selected absence has no sealed replay origin",
            ),
        ),
        certificate=MaterializationCoverage(
            as_of="2025-01-01",
            query_type="governing",
            selected_address_count=0,
            ambiguous_address_count=0,
        ),
    )
    with pytest.raises(MaterializationSelectorContextMismatch, match="query_type"):
        require_materialized_statute(
            result,
            consumer="tests.selector",
            as_of="2025-01-01",
            query_type="in_force",
        )


def test_noop_body_reconstruction_keeps_profile_owned_fields() -> None:
    """An unchanged body keeps the fields the BODY profile already owns."""

    base = IRStatute(
        statute_id="synthetic/body-fields",
        title="Body fields",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label="owned-label",
            attrs={"eId": "body_1", "source_ref": "src"},
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="section"),),
        ),
    )
    result = materialize_pit_ex({}, "2021-01-01", base=base)
    body = result.statute.body
    assert body.label == "owned-label"
    assert dict(body.attrs) == {"eId": "body_1", "source_ref": "src"}
    assert [child.text for child in body.children] == ["section"]


def test_body_reconstruction_keeps_profile_fields_when_a_child_changes() -> None:
    """A child overlay does not clear profile-owned fields on the body."""

    base = IRStatute(
        statute_id="synthetic/body-fields-change",
        title="Body fields",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label="owned-label",
            attrs={"eId": "body_1"},
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    address = LegalAddress(path=(("section", "1"),))
    result = materialize_pit_ex(
        {
            address: ProvisionTimeline(
                address=address,
                versions=(
                    ProvisionVersion(
                        effective="2020-01-01",
                        enacted="2020-01-01",
                        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
                    ),
                ),
            )
        },
        "2021-01-01",
        base=base,
    )
    body = result.statute.body
    assert body.label == "owned-label"
    assert dict(body.attrs) == {"eId": "body_1"}
    assert [child.text for child in body.children] == ["new"]


def test_body_reconstruction_rejects_unsupported_attribute() -> None:
    base = IRStatute(
        statute_id="synthetic/body-unsupported",
        title="Body fields",
        body=IRNode(kind=IRNodeKind.BODY, attrs={"surprise": "no"}),
    )
    with pytest.raises(ValueError, match="unsupported field: surprise"):
        materialize_pit_ex({}, "2021-01-01", base=base)


def test_body_reconstruction_rejects_text_outside_the_body_profile() -> None:
    base = IRStatute(
        statute_id="synthetic/body-text",
        title="Body fields",
        body=IRNode(kind=IRNodeKind.BODY, text="not owned"),
    )
    with pytest.raises(ValueError, match="unsupported field: text"):
        materialize_pit_ex({}, "2021-01-01", base=base)


def test_explicit_appendix_stays_when_base_supplements_are_only_schedules() -> None:
    """A schedule-only base must not whitelist away an explicit appendix."""

    appendix = IRNode(kind=IRNodeKind.APPENDIX, label="A", text="appendix text")
    base = IRStatute(
        statute_id="synthetic/schedule-base-appendix",
        title="Schedule base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),),
        ),
        supplements=(IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="schedule text"),),
    )
    address = LegalAddress(path=(("appendix", "A"),), root="supplements")
    result = materialize_pit_ex(
        {
            address: ProvisionTimeline(
                address=address,
                versions=(
                    ProvisionVersion(
                        effective="2020-01-01",
                        enacted="2020-01-01",
                        content=appendix,
                    ),
                ),
            )
        },
        "2021-01-01",
        base=base,
    )

    assert {
        (node.kind, node.text) for node in result.statute.supplements
    } == {
        (IRNodeKind.SCHEDULE, "schedule text"),
        (IRNodeKind.APPENDIX, "appendix text"),
    }
    assert [child.text for child in result.statute.body.children] == ["body"]


def test_explicit_schedule_stays_when_base_supplements_are_only_appendices() -> None:
    """An appendix-only base must not whitelist away an explicit schedule."""

    schedule = IRNode(kind=IRNodeKind.SCHEDULE, label="1", text="schedule text")
    base = IRStatute(
        statute_id="synthetic/appendix-base-schedule",
        title="Appendix base",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(IRNode(kind=IRNodeKind.APPENDIX, label="A", text="appendix text"),),
    )
    address = LegalAddress(path=(("schedule", "1"),), root="supplements")
    result = materialize_pit_ex(
        {
            address: ProvisionTimeline(
                address=address,
                versions=(
                    ProvisionVersion(
                        effective="2020-01-01",
                        enacted="2020-01-01",
                        content=schedule,
                    ),
                ),
            )
        },
        "2021-01-01",
        base=base,
    )

    assert {
        (node.kind, node.text) for node in result.statute.supplements
    } == {
        (IRNodeKind.APPENDIX, "appendix text"),
        (IRNodeKind.SCHEDULE, "schedule text"),
    }


def test_rooted_supplement_duplicate_continuity_keeps_root_and_both_siblings() -> None:
    """The production supplements path emits one rooted blocking residual."""

    statute = IRStatute(
        statute_id="test/rooted-duplicate-schedule-parts",
        title="Rooted duplicate schedule parts",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(kind=IRNodeKind.PART, label="2", text="First schedule part"),
            IRNode(kind=IRNodeKind.PART, label="2", text="Second schedule part"),
        ),
    )
    timelines = compile_timelines(statute, [])

    result = materialize_pit_ex(timelines, "2025-01-01", base=statute)
    continuity_issues = tuple(
        issue
        for issue in result.issues
        if issue.kind == "duplicate_same_label_child_carried_continuity"
    )

    assert len(continuity_issues) == 1
    assert continuity_issues[0].blocking
    assert continuity_issues[0].address == LegalAddress(
        path=(("part", "2"),),
        root="supplements",
    )
    assert tuple(
        (child.label, child.text) for child in result.statute.supplements
    ) == (("2", "First schedule part"), ("2", "Second schedule part"))


# ---------------------------------------------------------------------------
# (c) FIRE-DRILL: a degraded materialization forbids a clean claim
# ---------------------------------------------------------------------------


def _degraded_materialization_result() -> MaterializationResult:
    """A synthetic ``degraded_missing_scope`` PIT materialization result.

    This is what ``materialize_pit_ex`` returns when PIT selection could not be
    resolved without explicit scope — the case the plain ``materialize_pit`` path
    raises on and the discarding wrapper would have thrown the coverage away.
    """
    statute = IRStatute(
        statute_id="test/1",
        title="Testilaki",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    return MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=statute,
        required_dimensions=("territory",),
        certificate=MaterializationCoverage(
            as_of="2020-01-01",
            query_type="governing",
            selected_address_count=1,
            ambiguous_address_count=0,
            required_dimensions=("territory",),
        ),
    )


def test_degraded_materialization_account_carries_a_blocking_violation() -> None:
    staged = materialization_result_to_stage_account(_degraded_materialization_result())
    # The missing-scope degradation is an unowned-signal violation, not silent.
    assert staged.coverage.violation == 1
    assert staged.has_blocking_residual()
    blocking = [r for r in staged.residuals if r.blocking]
    assert blocking and blocking[0].kind == "unowned_violation"
    assert blocking[0].reason == "materialization_degraded_missing_scope"


def test_degraded_materialization_forbids_clean_guard() -> None:
    """The load-bearing branch fires on a degraded materialization."""
    staged = materialization_result_to_stage_account(_degraded_materialization_result())
    with pytest.raises(BundleSelfCheckError):
        _require_clean_materialization_stage(staged)


def test_missing_materialization_certificate_withholds_totality() -> None:
    """A result without its denominator cannot become a clean stage account."""
    statute = IRStatute(
        statute_id="test/missing-certificate",
        title="Missing certificate",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    result = MaterializationResult(
        materialization_status="materialized",
        statute=statute,
    )

    staged = materialization_result_to_stage_account(result)

    assert staged.coverage.violation == 1
    assert staged.coverage.totality_claimed is False
    assert staged.coverage.is_partition() is False
    blocking = [residual for residual in staged.residuals if residual.blocking]
    assert [residual.reason for residual in blocking] == [
        MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
    ]
    with pytest.raises(BundleSelfCheckError):
        _require_clean_materialization_stage(staged)


def test_not_asserted_default_stage_fails_clean_guard() -> None:
    """Wave A2: anonymous StageResult defaults are NOT_ASSERTED, never clean.

    A severed/discarded path that collapses to ``StageResult(value=...)`` must
    fail the clean-materialization guard — silence is not a totality claim.
    """
    severed_like = StageResult(value=None)
    assert severed_like.coverage.is_clean() is False
    assert severed_like.coverage.is_partition() is False
    with pytest.raises(BundleSelfCheckError):
        _require_clean_materialization_stage(severed_like)


def test_ambiguous_addresses_are_nonblocking_typed_residue() -> None:
    statute = IRStatute(
        statute_id="test/1",
        title="Testilaki",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    ambiguous = LegalAddress(path=(("section", "1"),))
    result = MaterializationResult(
        materialization_status="materialized",
        statute=statute,
        ambiguous_addresses=(ambiguous,),
        certificate=MaterializationCoverage(
            as_of="2020-01-01",
            query_type="governing",
            selected_address_count=2,
            ambiguous_address_count=1,
        ),
    )
    staged = materialization_result_to_stage_account(result)
    # Ambiguity is the tag-don't-guess frontier: residual, not violation.
    assert staged.coverage.violation == 0
    assert staged.coverage.residual == 1
    assert staged.coverage.is_partition()
    assert not staged.has_blocking_residual()
    typed = [r for r in staged.residuals if r.kind == "typed_residual"]
    assert typed and typed[0].reason == "ambiguous_address"


def test_lineage_branch_is_withheld_as_typed_materialization_residual() -> None:
    address = LegalAddress(path=(("section", "5"), ("subsection", "1")))
    version = ProvisionVersion(
        effective="2020-01-01",
        content=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="branch"),
    )
    events = (
        MigrationEvent(
            event_id="mig:test:5-to-5a",
            kind="renumber",
            from_address=address,
            to_address=LegalAddress(path=(("section", "5a"), ("subsection", "1"))),
            effective="2021-01-01",
        ),
        MigrationEvent(
            event_id="mig:test:5-to-5b",
            kind="renumber",
            from_address=address,
            to_address=LegalAddress(path=(("section", "5b"), ("subsection", "1"))),
            effective="2021-01-01",
        ),
    )
    issues = []
    projection = project_materialization_selection_states(
        (
            MaterializationSelectionState(
                address=address,
                materialization_status="selected",
                version=version,
            ),
        ),
        events,
        as_of="2022-01-01",
        timeline_issue_sink=issues,
    )
    active = projection.active
    active_versions = projection.active_versions
    ambiguous = projection.ambiguous_addresses

    assert active[address] is None
    assert address not in active_versions
    assert ambiguous == (address,)
    assert len(issues) == 1
    assert issues[0].kind == "ambiguous_migration_branch"
    assert "LINEAGE.BRANCH_AMBIGUITY" in issues[0].message


def test_materialization_selection_projection_freezes_selection_maps() -> None:
    """MaterializationSelectionProjection owns active/active_versions via MappingProxyType."""
    address = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="2020-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="owned"),
    )
    active_in: dict[LegalAddress, IRNode | None] = {address: version.content}
    versions_in: dict[LegalAddress, ProvisionVersion] = {address: version}
    projection = MaterializationSelectionProjection(
        active=active_in,
        active_versions=versions_in,
        ambiguous_addresses=(),
    )
    active_in[LegalAddress(path=(("section", "2"),))] = None
    versions_in[LegalAddress(path=(("section", "2"),))] = version
    assert set(projection.active) == {address}
    assert set(projection.active_versions) == {address}
    assert type(projection.active) is MappingProxyType
    assert type(projection.active_versions) is MappingProxyType
    with pytest.raises(TypeError):
        cast(Any, projection.active)[address] = None
    with pytest.raises(TypeError):
        cast(Any, projection.active_versions)[address] = version
def test_sparse_overlay_child_selection_freezes_selection_maps() -> None:
    """_SparseOverlayChildSelection owns unique/ambiguous via MappingProxyType."""
    unique_node = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="unique")
    amb_a = IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="amb-a")
    amb_b = IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="amb-b")
    unique_key = ("subsection", "1")
    amb_key = ("subsection", "2")
    unique_in: dict[tuple[str, str], IRNode] = {unique_key: unique_node}
    ambiguous_in: dict[tuple[str, str], tuple[IRNode, ...]] = {
        amb_key: (amb_a, amb_b),
    }
    selection = _SparseOverlayChildSelection(
        unique=unique_in,
        ambiguous=ambiguous_in,
    )
    unique_in[("subsection", "3")] = IRNode(
        kind=IRNodeKind.SUBSECTION, label="3", text="later"
    )
    ambiguous_in[("subsection", "4")] = (amb_a,)
    assert set(selection.unique) == {unique_key}
    assert set(selection.ambiguous) == {amb_key}
    assert type(selection.unique) is MappingProxyType
    assert type(selection.ambiguous) is MappingProxyType
    with pytest.raises(TypeError):
        cast(Any, selection.unique)[unique_key] = unique_node
    with pytest.raises(TypeError):
        cast(Any, selection.ambiguous)[amb_key] = (amb_a,)
    # Factory path also freezes.
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(unique_node, amb_a, amb_b),
    )
    from_factory = _sparse_overlay_child_map(parent)
    assert type(from_factory.unique) is MappingProxyType
    assert type(from_factory.ambiguous) is MappingProxyType
    assert set(from_factory.unique) == {unique_key}
    assert set(from_factory.ambiguous) == {amb_key}


def test_sparse_overlay_unlabeled_selection_freezes_selection_maps() -> None:
    """_SparseOverlayUnlabeledSelection owns unique/ambiguous via MappingProxyType."""
    unique_node = IRNode(kind=IRNodeKind.PARAGRAPH, text="unique")
    amb_a = IRNode(kind=IRNodeKind.HEADING, text="amb-a")
    amb_b = IRNode(kind=IRNodeKind.HEADING, text="amb-b")
    unique_in: dict[str, IRNode] = {"paragraph": unique_node}
    ambiguous_in: dict[str, tuple[IRNode, ...]] = {"heading": (amb_a, amb_b)}
    selection = _SparseOverlayUnlabeledSelection(
        unique=unique_in,
        ambiguous=ambiguous_in,
    )
    unique_in["num"] = IRNode(kind=IRNodeKind.NUM, text="later")
    ambiguous_in["omission"] = (amb_a,)
    assert set(selection.unique) == {"paragraph"}
    assert set(selection.ambiguous) == {"heading"}
    assert type(selection.unique) is MappingProxyType
    assert type(selection.ambiguous) is MappingProxyType
    with pytest.raises(TypeError):
        cast(Any, selection.unique)["paragraph"] = unique_node
    with pytest.raises(TypeError):
        cast(Any, selection.ambiguous)["heading"] = (amb_a,)
    parent = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(unique_node, amb_a, amb_b),
    )
    from_factory = _sparse_overlay_unlabeled_by_kind(parent)
    assert type(from_factory.unique) is MappingProxyType
    assert type(from_factory.ambiguous) is MappingProxyType
    assert set(from_factory.unique) == {"paragraph"}
    assert set(from_factory.ambiguous) == {"heading"}


def test_materialize_pit_ex_surfaces_lineage_branch_without_abort() -> None:
    address = LegalAddress(path=(("section", "5"), ("subsection", "1")))
    version = ProvisionVersion(
        effective="2020-01-01",
        content=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="branch"),
    )
    events = (
        MigrationEvent(
            event_id="mig:test:5-to-5a",
            kind="renumber",
            from_address=address,
            to_address=LegalAddress(path=(("section", "5a"), ("subsection", "1"))),
            effective="2021-01-01",
        ),
        MigrationEvent(
            event_id="mig:test:5-to-5b",
            kind="renumber",
            from_address=address,
            to_address=LegalAddress(path=(("section", "5b"), ("subsection", "1"))),
            effective="2021-01-01",
        ),
    )
    result = materialize_pit_ex(
        {
            address: ProvisionTimeline(address=address, versions=(version,)),
        },
        "2022-01-01",
        migration_events=events,
    )

    assert result.materialization_status == "degraded_timeline_issues"
    assert address in result.ambiguous_addresses
    assert [issue.kind for issue in result.issues if issue.blocking] == [
        "ambiguous_migration_branch"
    ]
    assert [issue.kind for issue in result.issues if not issue.blocking] == [
        "missing_materialization_base_identity"
    ]


@pytest.mark.parametrize("case", [
    "local", "incoming", "separate_acts", "competing_destinations", "source_frame_cycle",
])
def test_dated_state_composes_only_proved_migration_frames(case: str) -> None:
    def address(chapter: str, section: str = "") -> LegalAddress:
        path = (("chapter", chapter),)
        return LegalAddress(path=path + (("section", section),) if section else path)

    def renumber(source: LegalAddress, target: LegalAddress, instrument: str = "2020/1") -> MigrationEvent:
        return MigrationEvent(
            event_id=f"mig:{instrument}:{source}:{target}",
            kind="renumber",
            from_address=source,
            to_address=target,
            effective="2020-01-01",
            source_statute=instrument,
        )

    first = address("1", "1")
    second = address("2", "1")
    unchanged = address("5", "9")
    destination = address("2", "2")
    occupant_moved = second if case == "incoming" else first
    chapter_move = renumber(address("1"), address("2"))
    section_move = renumber(occupant_moved, address("1", "2"), "2020/2" if case == "separate_acts" else "2020/1")
    events = (chapter_move, section_move)
    if case == "incoming":
        events += (renumber(address("2"), address("3")),)
    if case == "competing_destinations":
        events += (renumber(first, address("4", "2")),)
    if case == "source_frame_cycle":
        events = (renumber(first, second), renumber(address("2"), address("1")))

    texts = {first: "first occupant", second: "second occupant", unchanged: "independent section"}
    timelines = {
        slot: ProvisionTimeline(
            address=slot,
            versions=(ProvisionVersion(
                effective="2018-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label=slot.path[-1][1], text=text),
            ),),
        )
        for slot, text in texts.items()
    }

    def sections_on(as_of: str, wave: tuple[MigrationEvent, ...]) -> tuple[MaterializationResult, dict[LegalAddress, str]]:
        result = materialize_pit_ex(timelines, as_of, migration_events=wave, base=IRStatute(
            statute_id="2018/1",
            title="Test law",
            body=IRNode(kind=IRNodeKind.BODY),
        ))
        sections = {
            address(chapter.label or "", section.label or ""): section.text
            for chapter in result.statute.body.children
            for section in chapter.children
            if section.kind == IRNodeKind.SECTION
        }
        return result, sections

    assert sections_on("2019-12-31", events)[1] == texts
    for wave in (events, events[::-1]):
        result, sections = sections_on("2020-01-01", wave)
        if case in {"local", "incoming"}:
            assert result.materialization_status == "materialized"
            assert not result.ambiguous_addresses
            expected = {
                second: texts[first if case == "incoming" else second],
                destination: texts[occupant_moved],
                unchanged: texts[unchanged],
            }
            assert sections == expected
            assert current_address_from_migration_events(occupant_moved, wave) == destination
            assert current_address_with_prefix_migrations_from_events(occupant_moved, wave) == destination
        elif case == "source_frame_cycle":
            assert sections == {unchanged: texts[unchanged]}
            assert result.ambiguous_addresses == (first,)
            issues = tuple(issue for issue in result.issues if issue.blocking)
            assert {issue.kind for issue in issues} == {"ambiguous_migration_branch"}
            assert any("LINEAGE.CYCLE" in issue.message for issue in issues)
            assert any("occupant is present before the move" in issue.message for issue in issues)
            with pytest.raises(LineageCycleError):
                current_address_with_prefix_migrations_from_events(first, wave)
        else:
            assert sections == {second: texts[second], unchanged: texts[unchanged]}
            assert result.ambiguous_addresses == (first,)
            issues = tuple(issue for issue in result.issues if issue.blocking)
            (issue,) = issues
            assert issue.kind == "ambiguous_migration_branch"
            competing = address("4", "2") if case == "competing_destinations" else address("2", "1")
            assert str(competing) in issue.message
            assert "chapter:1/section:2" in issue.message
            with pytest.raises(LineageBranchAmbiguityError):
                current_address_from_migration_events(first, wave)
            with pytest.raises(LineageBranchAmbiguityError):
                current_address_with_prefix_migrations_from_events(first, wave)


@pytest.mark.parametrize("outer_frame", ["same_act", "other_act", "competing", "occupied", "two_arrivals"])
def test_dated_migration_follows_each_new_enclosing_frame(outer_frame: str) -> None:
    def address(part: str, chapter: str = "", section: str = "") -> LegalAddress:
        return LegalAddress(path=tuple(
            (kind, label) for kind, label in (("part", part), ("chapter", chapter), ("section", section))
            if label
        ))

    def move(source: LegalAddress, destination: LegalAddress, act: str = "2020/1") -> MigrationEvent:
        return MigrationEvent(
            event_id=f"mig:{act}:{source}:{destination}",
            kind="move",
            from_address=source,
            to_address=destination,
            effective="2020-01-01",
            source_statute=act,
        )

    origin = address("A", "1", "1")
    independent = address("Z", "1", "1")
    destination = address("D", "4", "2")
    events = (
        move(origin, address("B", "3", "2")),
        move(address("B", "3"), address("C", "4")),
        move(address("C"), address("D"), "2020/2" if outer_frame == "other_act" else "2020/1"),
    )
    if outer_frame == "competing":
        events += (move(address("C"), address("E")),)

    occupants = {origin: "moving occupant", independent: "independent occupant"}
    if outer_frame == "occupied":
        occupants[destination] = "native occupant"
    if outer_frame == "two_arrivals":
        other_origin = address("Q", "2", "3")
        occupants[other_origin] = "separately moving occupant"
        events += (move(other_origin, address("B", "3", "2")),)
    timelines = {
        slot: ProvisionTimeline(
            address=slot,
            versions=(ProvisionVersion(
                effective="2019-01-01" if slot == destination else "2018-01-01",
                content=IRNode(kind=IRNodeKind.SECTION, label=slot.path[-1][1], text=text),
            ),),
        )
        for slot, text in occupants.items()
    }
    base = IRStatute(statute_id="2018/1", title="Test law", body=IRNode(kind=IRNodeKind.BODY))
    for wave in (events, events[::-1]):
        reader = materialize_pit_ex(timelines, "2020-01-01", base=base, migration_events=wave)
        sections = {
            address(part.label or "", chapter.label or "", section.label or ""): section.text
            for part in reader.statute.body.children if part.kind == IRNodeKind.PART
            for chapter in part.children if chapter.kind == IRNodeKind.CHAPTER
            for section in chapter.children if section.kind == IRNodeKind.SECTION
        }
        assert sections[independent] == "independent occupant"
        if outer_frame == "same_act":
            assert reader.materialization_status == "materialized"
            assert sections == {destination: "moving occupant", independent: "independent occupant"}
            assert current_address_from_migration_events(origin, wave) == destination
            assert current_address_with_prefix_migrations_from_events(origin, wave) == destination
            trace = lineage_segments(origin, wave, address_prefix_matches=_address_prefix_matches)
            assert trace[-1].to_address == destination
            assert trace[-1].event == events[0]
            assert trace[-1].enclosing_events == events[1:]
        elif outer_frame in {"occupied", "two_arrivals"}:
            assert sections == {independent: "independent occupant"}
            assert reader.ambiguous_addresses == (destination,)
            (issue,) = tuple(issue for issue in reader.issues if issue.blocking)
            assert issue.kind == "ambiguous_migration_branch"
            assert issue.address == destination
            assert set(issue.witness_event_ids) == {event.event_id for event in events}
            assert "several current occupants" in issue.message
        else:
            assert sections == {independent: "independent occupant"}
            assert reader.ambiguous_addresses == (origin,)
            (issue,) = tuple(issue for issue in reader.issues if issue.blocking)
            assert issue.kind == "ambiguous_migration_branch"
            assert str(destination) in issue.message
            other = address("C" if outer_frame == "other_act" else "E", "4", "2")
            assert str(other) in issue.message
            with pytest.raises(LineageBranchAmbiguityError):
                current_address_with_prefix_migrations_from_events(origin, wave)


@pytest.mark.parametrize("case", [
    "base", "covered", "masked", "masked_timeline", "vacated", "direct",
    "other_arrival", "carried_arrival", "carried_extraction", "copied_source", "later_wave", "detached",
    "independent_earlier", "later_replacement", "later_replacement_reintroduces", "same_day_replacement",
    "independent_earlier_enclosing", "independent_earlier_collision", "independent_later_collision",
    "related_earlier_enclosing", "base_only_coarrival",
])
def test_dated_migration_uses_pre_wave_occupants(case: str) -> None:
    def address(part: str, chapter: str = "", section: str = "") -> LegalAddress:
        return LegalAddress(path=tuple(
            (kind, label) for kind, label in (("part", part), ("chapter", chapter), ("section", section))
            if label
        ))

    def move(name: str, source: LegalAddress, destination: LegalAddress, *, act: str = "2020/1", day: str = "2020-01-01") -> MigrationEvent:
        return MigrationEvent(
            event_id=name, kind="move", from_address=source,
            to_address=destination, effective=day, source_statute=act,
        )

    def section(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)

    def part(label: str, chapter: str, *sections: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label=label, children=(
            IRNode(kind=IRNodeKind.CHAPTER, label=chapter, children=sections),
        ))

    def row(slot: LegalAddress, content: IRNode, *, day: str = "2018-01-01", whole: bool = False) -> ProvisionTimeline:
        return ProvisionTimeline(address=slot, versions=(ProvisionVersion(
            effective=day, enacted=day, source=OperationSource(statute_id="2018/1"),
            content=content, snapshot_ownership="complete_subtree" if whole else "node_only",
        ),))

    source = address("A", "1", "1")
    destination = address("D", "4", "2")
    free = address("G", "8", "1")
    outside = address("Z", "1", "1")
    earlier_destination = address("U", "9", "4")
    events = (
        move("section", source, address("B", "3", "2")),
        move("chapter", address("B", "3"), address("C", "4")),
        move("part", address("C"), address("D")),
    )
    retained = section("2", "native wording")
    timelines = {
        source: row(source, section("1", "moving wording")),
        outside: row(outside, section("1", "independent wording")),
    }
    base_nodes: tuple[IRNode, ...] = ()
    if case in {"base", "masked", "masked_timeline"}:
        base_nodes = (part("D", "4", retained),)
    if case in {"covered", "masked", "masked_timeline"}:
        payload = retained if case == "covered" else section("3", "covering sibling")
        slot = address("D")
        timelines[slot] = row(slot, part("D", "4", payload), day="2019-01-01", whole=True)
    if case in {"vacated", "direct", "masked_timeline"}:
        timelines[destination] = row(destination, retained)
    if case == "vacated":
        events += (move("outgoing", destination, free, act="2020/2"),)
    if case == "direct":
        events = (move("direct", source, destination), move("origin_part", address("A"), address("B")))
    if case == "base_only_coarrival":
        base_nodes = (part("F", "8", section("9", "other base occupant")),)
        events = (
            move("direct", source, destination), move("origin_part", address("A"), address("B")),
            move("other", address("F", "8", "9"), destination, act="2020/2"),
        )
    if case == "other_arrival":
        other = address("F", "8", "9")
        timelines[other] = row(other, section("9", "independent arrival"))
        events += (move("other", other, destination, act="2020/2"),)
    if case == "carried_arrival":
        other = address("C")
        timelines[other] = row(other, part("C", "4", retained, section("3", "covering sibling")), whole=True)
    if case == "carried_extraction":
        other = address("C")
        outgoing = address("C", "4", "2")
        timelines[other] = row(other, part("C", "4", retained, section("3", "covering sibling")), whole=True)
        timelines[outgoing] = row(outgoing, retained)
        events = (
            dc_replace(events[0], to_address=address("B", "3", "7")),
            *events[1:],
            move("extract", outgoing, free),
        )
    if case == "copied_source":
        timelines.pop(source)
        base_nodes = (part("A", "1", section("1", "base-only source")),)
    if case == "later_wave":
        events += (move("later", destination, free, day="2021-01-01"),)
    if case == "independent_earlier":
        other = address("R", "8", "1")
        timelines[other] = row(other, section("1", "disjoint earlier rule"))
        events += (move("earlier", other, free, day="2019-01-01"),)
    if case in {
        "independent_earlier_enclosing", "independent_earlier_collision", "independent_later_collision",
        "related_earlier_enclosing",
    }:
        earlier_origin = address("R", "8", "1")
        timelines[earlier_origin] = row(earlier_origin, section("1", "earlier moved text"))
        if case == "related_earlier_enclosing":
            earlier_destination = source
            timelines.pop(source)
        if case == "independent_earlier_collision":
            timelines[earlier_destination] = row(earlier_destination, section("4", "other occupant"))
        if case == "independent_later_collision":
            timelines[destination] = row(destination, retained)
        part_label, chapter_label, section_label = (label for _, label in earlier_destination.path)
        events += (
            move("earlier child", earlier_origin, address("Q", "7", section_label), day="2019-01-01"),
            move("earlier chapter", address("Q", "7"), address("T", chapter_label), day="2019-01-01"),
            move("earlier part", address("T"), address(part_label), day="2019-01-01"),
        )
    if case in {"later_replacement", "later_replacement_reintroduces", "same_day_replacement"}:
        day = "2020-01-01" if case == "same_day_replacement" else "2020-02-01"
        children = (section("3", "covering sibling"),)
        if case == "later_replacement_reintroduces":
            children += (section("2", "new wording at reused label"),)
        slot = address("D")
        timelines[slot] = row(slot, part("D", "4", *children), day=day, whole=True)

    base = IRStatute(statute_id="2018/1", title="Test law", body=IRNode(kind=IRNodeKind.BODY, children=base_nodes))

    def sections(result: MaterializationResult) -> dict[LegalAddress, str]:
        return {
            address(p.label or "", c.label or "", s.label or ""): s.text
            for p in result.statute.body.children
            for c in p.children
            for s in c.children if s.kind is IRNodeKind.SECTION
        }

    before = materialize_pit_ex(timelines, "2019-12-31", base=base, migration_events=events)
    if case in {"base", "covered", "vacated", "direct"}:
        assert sections(before)[destination] == "native wording"
    if case in {"masked", "masked_timeline"}:
        assert destination not in sections(before)
        assert sections(before)[address("D", "4", "3")] == "covering sibling"
    if case == "base_only_coarrival":
        assert sections(before)[address("F", "8", "9")] == "other base occupant"

    for wave in (events, events[::-1]):
        plan = choose_materialization_lineage_decision(
            raw_timelines=timelines, rekeyed_timelines={}, migration_events=wave,
            native_rebirth_after_renumber=True,
        )
        assert plan.timeline_source == "raw"
        after = materialize_pit_ex(
            plan.timelines, "2021-01-01" if case == "later_wave" else "2020-03-01",
            base=base, lineage_plan=plan.lineage_plan if case != "detached" else MaterializationLineagePlan(
                mode="rekeyed_only", migration_events=wave,
            ),
        )
        expected = {outside: "independent wording"}
        if case == "independent_earlier":
            expected.update({destination: "moving wording", free: "disjoint earlier rule"})
            assert after.materialization_status == "materialized"
        elif case == "independent_earlier_enclosing":
            assert before.materialization_status == "materialized"
            assert sections(before)[earlier_destination] == "earlier moved text"
            expected.update({destination: "moving wording", earlier_destination: "earlier moved text"})
            assert after.materialization_status == "materialized"
        elif case == "independent_earlier_collision":
            assert before.ambiguous_addresses == (earlier_destination,)
            assert after.ambiguous_addresses == (earlier_destination,)
            assert [i for i in after.issues if i.blocking] == [i for i in before.issues if i.blocking]
            expected[destination] = "moving wording"
        elif case == "independent_later_collision":
            assert before.materialization_status == "materialized"
            assert sections(before)[earlier_destination] == "earlier moved text"
            assert after.ambiguous_addresses == (destination,)
            (issue,) = [i for i in after.issues if i.blocking]
            assert set(issue.witness_event_ids) == {"section", "chapter", "part"}
            expected[earlier_destination] = "earlier moved text"
        elif case == "related_earlier_enclosing":
            assert before.materialization_status == "materialized"
            assert sections(before)[source] == "earlier moved text"
            assert after.materialization_status == "degraded_timeline_issues"
            assert after.ambiguous_addresses == (destination,)
            (issue,) = [i for i in after.issues if i.blocking]
            assert set(issue.witness_event_ids) == {event.event_id for event in wave}
        elif case in {"later_replacement", "later_replacement_reintroduces"}:
            immediate = materialize_pit_ex(plan.timelines, "2020-01-01", base=base, lineage_plan=plan.lineage_plan)
            assert immediate.materialization_status == "materialized"
            assert sections(immediate)[destination] == "moving wording"
            assert after.materialization_status == "materialized"
            expected[address("D", "4", "3")] = "covering sibling"
            if case == "later_replacement_reintroduces":
                expected[destination] = "new wording at reused label"
        elif case == "carried_extraction":
            expected.update({
                free: "native wording",
                address("D", "4", "3"): "covering sibling",
                address("D", "4", "7"): "moving wording",
            })
            assert after.materialization_status == "materialized"
        elif case in {"masked", "masked_timeline", "vacated"}:
            expected[destination] = "moving wording"
            if case == "vacated":
                expected[free] = "native wording"
            else:
                expected[address("D", "4", "3")] = "covering sibling"
            assert after.materialization_status == "materialized"
        else:
            if case in {"carried_arrival", "same_day_replacement"}:
                expected[address("D", "4", "3")] = "covering sibling"
            assert after.materialization_status == "degraded_timeline_issues"
            if case == "same_day_replacement":
                immediate = materialize_pit_ex(plan.timelines, "2020-01-01", base=base, lineage_plan=plan.lineage_plan)
                assert immediate.ambiguous_addresses == after.ambiguous_addresses
                assert sections(immediate) == expected
            if case != "detached":
                withheld = free if case == "later_wave" else destination
                assert withheld in after.ambiguous_addresses
                issue = next(i for i in after.issues if i.blocking and i.address == withheld)
                assert issue.kind == "ambiguous_migration_branch"
                expected_witnesses = {event.event_id for event in wave}
                if case == "base_only_coarrival":
                    expected_witnesses = {"direct", "other"}
                elif case == "direct":
                    expected_witnesses = {"direct"}
                assert set(issue.witness_event_ids) == expected_witnesses
            else:
                assert any("from rekeyed timelines" in issue.message for issue in after.issues if issue.blocking)
        assert sections(after) == expected


@pytest.mark.parametrize("root", [None, "supplements"])
def test_dated_arrival_preserves_the_exact_ordinal_and_compartment(root: str | None) -> None:
    from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address

    kind = IRNodeKind.PART if root is None else IRNodeKind.APPENDIX

    def address(*labels: str) -> LegalAddress:
        return LegalAddress(path=tuple(zip((kind.value, "chapter", "section"), labels, strict=False)), root=root)

    def container(label: str, chapter: str, *nodes: IRNode) -> IRNode:
        return IRNode(kind=kind, label=label, children=(IRNode(kind=IRNodeKind.CHAPTER, label=chapter, children=nodes),))

    source, destination, sibling = address("A", "1", "1"), address("D", "4", "2"), address("D", "4", "3")
    moving = IRNode(kind=IRNodeKind.SECTION, label="1", text="Moving text")
    peer = IRNode(kind=IRNodeKind.SECTION, label="1", text="Ordinal peer")
    retained = IRNode(kind=IRNodeKind.SECTION, label="3", text="Unrelated sibling")
    origin = container("A", "1", moving, peer) if root is None else container("A", "1", moving)
    if root is None:
        source = dc_replace(source, ordinals=((2, 1),))
    target = container("D", "4", retained)
    base = IRStatute(
        statute_id="2018/1", title="Test law",
        body=IRNode(kind=IRNodeKind.BODY, children=(origin, target) if root is None else ()),
        supplements=(origin, target) if root is not None else (),
    )
    timelines = {
        slot: ProvisionTimeline(address=slot, versions=(ProvisionVersion(
            content=node, effective="2018-01-01", source=OperationSource(statute_id="2018/1"),
            snapshot_ownership="node_only" if slot == source else "complete_subtree",
        ),))
        for slot, node in ((source, moving), (address("A"), origin), (address("D"), target))
    }
    events = tuple(MigrationEvent(
        event_id=f"move-{index}", kind="move", from_address=old, to_address=new,
        effective="2020-01-01", source_statute="2020/1",
    ) for index, (old, new) in enumerate((
        (source, address("B", "3", "2")),
        (address("B", "3"), address("C", "4")),
        (address("C"), address("D")),
    )))

    def sections(day: str, wave: tuple[MigrationEvent, ...]) -> dict[LegalAddress, str]:
        result = materialize_pit_ex(timelines, day, base=base, migration_events=wave)
        assert result.materialization_status == "materialized"
        return {
            slot: node.text
            for slot, node in _iter_statute_nodes_with_address(result.statute, preserve_compartment_roots=True)
            if node.kind is IRNodeKind.SECTION
        }

    expected_before = {source: moving.text, sibling: retained.text}
    expected_after = {destination: moving.text, sibling: retained.text}
    if root is None:
        expected_before[dc_replace(source, ordinals=((2, 2),))] = peer.text
        expected_after[address("A", "1", "1")] = peer.text
    for wave in (events, events[::-1]):
        assert sections("2019-12-31", wave) == expected_before
        assert sections("2020-01-01", wave) == expected_after


def test_dated_section_heading_does_not_follow_a_chapter_heading_move() -> None:
    source = LegalAddress(path=(("chapter", "1"), ("section", "1")), special=FacetKind.HEADING)
    destination = LegalAddress(path=(("chapter", "2"), ("section", "2")), special=FacetKind.HEADING)
    events = (
        MigrationEvent(
            event_id="mig:section-heading",
            kind="move",
            from_address=source,
            to_address=destination,
            effective="2020-01-01",
            source_statute="2020/1",
        ),
        MigrationEvent(
            event_id="mig:chapter-heading",
            kind="move",
            from_address=LegalAddress(path=(("chapter", "2"),), special=FacetKind.HEADING),
            to_address=LegalAddress(path=(("chapter", "3"),), special=FacetKind.HEADING),
            effective="2020-01-01",
            source_statute="2020/1",
        ),
    )
    independent = LegalAddress(path=(("chapter", "5"), ("section", "1")))
    timelines = {
        source: ProvisionTimeline(address=source, versions=(ProvisionVersion(
            effective="2018-01-01", content=IRNode(kind=IRNodeKind.HEADING, text="Moved section heading"),
        ),)),
        independent: ProvisionTimeline(address=independent, versions=(ProvisionVersion(
            effective="2018-01-01", content=IRNode(kind=IRNodeKind.SECTION, label="1", text="Independent section"),
        ),)),
    }
    base = IRStatute(statute_id="2018/1", title="Test law", body=IRNode(kind=IRNodeKind.BODY))
    reader = materialize_pit_ex(timelines, "2020-01-01", base=base, migration_events=events)
    assert reader.materialization_status == "materialized"
    sections = {
        (chapter.label, section.label): irnode_to_text(section)
        for chapter in reader.statute.body.children if chapter.kind == IRNodeKind.CHAPTER
        for section in chapter.children if section.kind == IRNodeKind.SECTION
    }
    assert sections == {("2", "2"): "Moved section heading", ("5", "1"): "Independent section"}
    assert current_address_with_prefix_migrations_from_events(source, events) == destination


# ---------------------------------------------------------------------------
# real-corpus dossier feeder + verify_bundle branch (the production consumer)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle_482(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    root = tmp_path_factory.mktemp("matstage")
    out = root / "482_2024"
    # This original has section-owned numbers outside its subsections.
    # The subsection graph correctly refuses that loss.
    build_certificate_bundle(
        "482/2024", out, granularity="section", graph_store_root=root / "provenance_graph",
    )
    return out


@_corpus_skip
def test_live_materialization_stage_feeds_the_dossier(bundle_482: Path) -> None:
    rows = [
        json.loads(line)
        for line in (bundle_482 / "stages/stage_accounts.jsonl").read_text().splitlines()
    ]
    stages = {row["stage"] for row in rows}
    assert STAGE_TIMELINE_MATERIALIZATION in stages
    mat = next(r for r in rows if r["stage"] == STAGE_TIMELINE_MATERIALIZATION)
    cov = mat["coverage_row"]
    assert cov["unit"] == "selected_state_locus" and cov["total"] > 0
    assert cov["is_partition"] is True
    # The green corpus materializes cleanly -> no unowned-signal violation.
    assert cov["violation"] == 0


@_corpus_skip
def test_real_bundle_verifies(bundle_482: Path) -> None:
    # The real dossier verifies end-to-end (the materialization branch is part of
    # the writer-side self-check and does not regress an otherwise-valid bundle).
    verify_bundle(bundle_482)


@_corpus_skip
def test_real_committed_materialization_rows_pass_the_verify_consumer(
    bundle_482: Path,
) -> None:
    # The PRODUCTION verify consumer (`_verify_materialization_stage_clean`, the
    # function `verify_bundle` calls) accepts the REAL committed stage-account
    # rows: the routed materialization coverage reached the dossier clean.
    rows = [
        json.loads(line)
        for line in (bundle_482 / "stages/stage_accounts.jsonl").read_text().splitlines()
    ]
    assert any(r["stage"] == STAGE_TIMELINE_MATERIALIZATION for r in rows)
    _verify_materialization_stage_clean(rows)  # must NOT raise


def test_materialize_pit_ex_keeps_selected_sparse_ownership_across_territories() -> None:
    """Ownership lookup must follow the selected version, not a sibling territory."""
    section = LegalAddress(path=(("section", "1"),))
    heading = IRNode(kind=IRNodeKind.HEADING, text="New heading.")
    overlay = IRNode(kind=IRNodeKind.SECTION, label="1", children=(heading,))
    retained = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Retained rule.")
    base = IRStatute(
        statute_id="test/ownership-join",
        title="Ownership join",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.HEADING, text="Old heading."),
                        retained,
                    ),
                ),
            ),
        ),
    )
    source = OperationSource(statute_id="2024/1", effective="2024-01-01")

    def _version(territory: str, ownership: str) -> ProvisionVersion:
        return ProvisionVersion(
            effective="2024-01-01",
            enacted="2024-01-01",
            content=overlay,
            source=source,
            operation_sequence=1,
            applicability=(ScopePredicate(dimension="territory", includes=frozenset({territory})),),
            snapshot_ownership=ownership,
        )

    for ordering in (
        (_version("A", "complete_subtree"), _version("B", "sparse_overlay")),
        (_version("B", "sparse_overlay"), _version("A", "complete_subtree")),
    ):
        result = materialize_pit_ex(
            {section: ProvisionTimeline(address=section, versions=ordering)},
            "2024-06-01",
            base=base,
            territory="B",
        )
        texts = []
        stack = list(result.statute.body.children)
        while stack:
            node = stack.pop()
            if node.text:
                texts.append(node.text)
            stack.extend(node.children)
        assert "New heading." in texts
        assert "Retained rule." in texts
        assert "Old heading." not in texts


def test_snapshot_ownership_join_uses_address_ordinals_and_selected_version() -> None:
    from lawvm.core.timeline_occurrence import (
        TimelineSnapshotOwnership,
        selected_timeline_snapshot_ownership,
    )

    first = LegalAddress(path=(("section", "1"),), ordinals=((0, 1),))
    second = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="New heading.")
    source = OperationSource(statute_id="2024/1")

    def _version(ownership: str) -> ProvisionVersion:
        return ProvisionVersion(
            effective="2024-01-01",
            enacted="2024-01-01",
            content=content,
            source=source,
            operation_sequence=1,
            content_hash="same-text",
            snapshot_ownership=ownership,
        )

    complete = _version("complete_subtree")
    sparse = _version("sparse_overlay")
    timelines = {
        first: ProvisionTimeline(address=first, versions=(complete,)),
        second: ProvisionTimeline(address=second, versions=(sparse,)),
    }
    owned = selected_timeline_snapshot_ownership(
        {second: sparse},
        timelines=timelines,
    )
    assert owned[second] is TimelineSnapshotOwnership.SPARSE_OVERLAY

    reversed_timelines = {
        second: ProvisionTimeline(address=second, versions=(sparse,)),
        first: ProvisionTimeline(address=first, versions=(complete,)),
    }
    owned_reversed = selected_timeline_snapshot_ownership(
        {second: sparse},
        timelines=reversed_timelines,
    )
    assert owned_reversed[second] is TimelineSnapshotOwnership.SPARSE_OVERLAY


@_corpus_skip
def test_degraded_materialization_fails_the_verify_consumer(bundle_482: Path) -> None:
    """FIRE-DRILL through the PRODUCTION verify consumer: replace the routed
    materialization stage account with a degraded one (a real
    ``degraded_missing_scope`` materialization) and assert the exact consumer
    ``verify_bundle`` calls REFUSES to certify it clean.

    RED if the coverage is severed back to the discard: with the un-sever
    reverted the converter yields an identity-clean account, the degraded row
    carries ``violation == 0``, and this consumer cannot raise the
    materialization diagnostic (proven by reverting the converter -> "DID NOT
    RAISE" / message mismatch)."""
    real_rows = [
        json.loads(line)
        for line in (bundle_482 / "stages/stage_accounts.jsonl").read_text().splitlines()
    ]
    degraded_row = build_stage_account_row(
        STAGE_TIMELINE_MATERIALIZATION,
        materialization_result_to_stage_account(_degraded_materialization_result()),
    )
    # Round-trip the row through JSON exactly as verify_bundle reads it from disk.
    degraded_row = json.loads(canonical_json_bytes(degraded_row).decode("ascii"))
    rows = [
        degraded_row if r["stage"] == STAGE_TIMELINE_MATERIALIZATION else r
        for r in real_rows
    ]
    with pytest.raises(
        BundleSelfCheckError, match="degraded materialization cannot be certified clean"
    ):
        _verify_materialization_stage_clean(rows)


def test_prefix_index_keeps_cross_root_descendants_and_drops_filtered_rows() -> None:
    """Path-prefix lookup must not drop a root the unindexed scan kept.

    A structural miss stays out. A row removed from the active map stays out
    even when the index was built from the larger map, and its content is the
    active map's object rather than the indexed one.
    """

    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="kept"),
            IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="other"),
        ),
    )
    child_path = (("section", "1"),)
    present = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    absent = LegalAddress(path=(("section", "1"), ("subsection", "9")))
    other_root = LegalAddress(
        path=(("section", "1"), ("subsection", "1")),
        root="supplements",
    )
    unrelated = LegalAddress(path=(("section", "2"), ("subsection", "1")))
    shorter = LegalAddress(path=(("section", "1"),))
    indexed_node = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="indexed")
    active = {
        present: indexed_node,
        absent: indexed_node,
        other_root: indexed_node,
        unrelated: indexed_node,
        shorter: indexed_node,
    }
    overrides = _build_active_child_overrides(active)
    indexed, indexed_prefixes = _filtered_active_for_base_child(
        section,
        child_path,
        active,
        active_child_overrides=overrides,
    )
    scanned, scanned_prefixes = _filtered_active_for_base_child(
        section,
        child_path,
        active,
    )
    assert tuple(indexed) == (present, other_root)
    assert tuple(scanned) == tuple(indexed)
    assert list(indexed.values()) == list(scanned.values())
    assert indexed_prefixes == scanned_prefixes == {child_path}

    rooted, _rooted_prefixes = _filtered_active_for_base_child(
        section,
        child_path,
        active,
        child_address=LegalAddress(path=child_path),
        active_child_overrides=overrides,
    )
    assert tuple(rooted) == (present,)

    subset_node = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="subset")
    subset = {other_root: subset_node, absent: indexed_node}
    filtered_subset, _subset_prefixes = _filtered_active_for_base_child(
        section,
        child_path,
        subset,
        active_child_overrides=overrides,
    )
    assert tuple(filtered_subset) == (other_root,)
    assert filtered_subset[other_root] is subset_node
