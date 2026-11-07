"""Selected legal-state cut and pure assembly (materialization contract §5-§12).

Real-path subjects use the archived ``2023/127`` base and the controlled
checked-source histories of ``test_verified_checked_parent_timeline_compilation``
(the separate protected-family setup guard disabled there, as in that file).
The compatibility base title is the ``Unknown`` default, so the honest real
value is a BODY_FRAGMENT. Its checked-base slot is asserted by these tests;
the one src minter (the Finnish checked-origin adapter) is exercised in
``test_fi_original_package_scope.py``. None of this is genesis, a checked
origin, or a protected W2D positive.
"""

import ast
from collections.abc import Iterator
from typing import Literal
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

import lawvm.core.selected_legal_state_cut as owner
from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedClosureRefusalCode,
    AddressClosedClosureUnavailable,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AttachmentCompleteness,
    LegalStateScope,
    TitleNotEstablished,
    close_address_closed_legal_state,
    same_address_closed_legal_value,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole as Role
from lawvm.core.selected_legal_state_cut import (
    BaseOriginMode,
    BaseOriginUnavailable,
    CandidateDisposition,
    CheckedBaseLegalState,
    HistoryNotCompiled,
    LocusOutcome,
    MaterializationCompleted,
    MaterializationUnavailable,
    MaterializationWithheld,
    SelectedLegalStatePrerequisite,
    SelectedLegalStateRequest,
    SnapshotRelationKind,
    check_selected_legal_state,
    compute_selected_legal_state,
)
from lawvm.core.timeline_results import VerifiedTimelineCompilation
from tests.test_verified_checked_parent_timeline_compilation import _run

_ASSERTED_ORIGIN = "test-asserted-base-origin:archived-2023-127-body"


@dataclass(frozen=True)
class _Subject:
    compiled: VerifiedTimelineCompilation
    base: IRStatute
    served_body: IRNode


def _capture(control: Literal["single", "dependent"]) -> _Subject:
    with pytest.MonkeyPatch.context() as monkeypatch:
        run = _run(monkeypatch, control=control)
    return _Subject(run.compiled, run.query.base, run.materialization.statute.body)


@pytest.fixture(scope="module")
def single() -> Iterator[_Subject]:
    yield _capture("single")


@pytest.fixture(scope="module")
def dependent() -> Iterator[_Subject]:
    yield _capture("dependent")


def _forest(base: IRStatute, scope: LegalStateScope, body: IRNode | None = None) -> AddressClosedForestInput:
    return AddressClosedForestInput(
        work_reference=base.statute_id,
        expression_reference=f"{base.statute_id}@fin",
        scope=scope,
        title=TitleNotEstablished(reason="compatibility base title default"),
        body=base.body if body is None else body,
        attachments=base.supplements,
        attachment_completeness=AttachmentCompleteness.UNRESOLVED,
        documentary=(),
    )


def _fragment(base: IRStatute, body: IRNode | None = None) -> AddressClosedLegalStateValue:
    outcome = close_address_closed_legal_state(_forest(base, LegalStateScope.BODY_FRAGMENT, body))
    assert type(outcome) is AddressClosedClosureProduced
    return outcome.value


def _asserted(value: AddressClosedLegalStateValue) -> CheckedBaseLegalState:
    """Test-asserted base-origin premise, not the Finnish checked-origin adapter's."""

    return CheckedBaseLegalState(
        value=value, origin_mode=BaseOriginMode.IMPORTED_SNAPSHOT, origin_root=_ASSERTED_ORIGIN
    )


def _request(
    subject: _Subject,
    instant: str,
    *,
    base: CheckedBaseLegalState | BaseOriginUnavailable | None = None,
    scope: LegalStateScope = LegalStateScope.BODY_FRAGMENT,
) -> SelectedLegalStateRequest:
    if base is None:
        base = _asserted(_fragment(subject.base))
    return SelectedLegalStateRequest(
        work_id=subject.base.statute_id, instant=instant, scope=scope, base=base, history=subject.compiled
    )


def test_real_compatibility_base_is_no_full_work_value() -> None:
    """The real base carries the default title and no attachment claim."""

    archive = Path(__file__).resolve().parents[1] / "data" / "finlex.farchive"
    if not archive.exists():
        pytest.skip("archived base data/finlex.farchive missing")
    with pytest.MonkeyPatch.context() as monkeypatch:
        base = _run(monkeypatch).query.base
    assert base.title == "Unknown"
    outcome = close_address_closed_legal_state(_forest(base, LegalStateScope.FULL_WORK))
    assert type(outcome) is AddressClosedClosureUnavailable
    assert {refusal.code for refusal in outcome.refusals} == {
        AddressClosedClosureRefusalCode.TITLE_NOT_ESTABLISHED,
        AddressClosedClosureRefusalCode.ATTACHMENTS_UNRESOLVED,
    }


def test_controlled_history_assembles_one_fragment_value_that_the_checker_accepts(single: _Subject) -> None:
    request = _request(single, "2100-01-01")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    assert check_selected_legal_state(request, outcome) == ()
    by_label = {row.address.path[-1][1] if row.address.path else "facet": row for row in outcome.cut.loci}
    assert by_label["3"].outcome is LocusOutcome.SELECTED_VERSION
    assert by_label["4"].outcome is LocusOutcome.SELECTED_VERSION
    assert {by_label[label].outcome for label in ("1", "5", "6")} == {LocusOutcome.RETAIN_BASE_STATE}
    assert by_label["facet"].outcome is LocusOutcome.OUTSIDE_QUERY_SCOPE
    assert [c.disposition for c in by_label["3"].candidates] == [
        CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
        CandidateDisposition.ELIGIBLE_SELECTED,
    ]
    # Every candidate occurrence has exactly one disposition.
    assert sum(len(row.candidates) for row in outcome.cut.loci) == sum(
        len(timeline.versions) for timeline in single.compiled.timelines.values()
    )
    assert outcome.relations.relations == ()
    value = outcome.value
    assert value.scope is LegalStateScope.BODY_FRAGMENT
    # Structural sharing: unchanged sections are the base objects themselves.
    for position in (0, 3, 4):
        assert value.body.children[position] is single.base.body.children[position]
    # Comparison evidence only: the incumbent served body has the same tree.
    assert value.body == single.served_body


def test_zero_output_query_is_completed_and_equals_the_base(single: _Subject) -> None:
    request = _request(single, "2099-12-31")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    assert check_selected_legal_state(request, outcome) == ()
    assert same_address_closed_legal_value(outcome.value, _fragment(single.base))
    assert {row.outcome for row in outcome.cut.loci} == {
        LocusOutcome.RETAIN_BASE_STATE,
        LocusOutcome.OUTSIDE_QUERY_SCOPE,
    }
    later = compute_selected_legal_state(_request(single, "2100-01-01"))
    assert type(later) is MaterializationCompleted
    assert not same_address_closed_legal_value(outcome.value, later.value)


def test_unresolved_equal_rank_locus_is_withheld_not_zero_output() -> None:
    """Synthetic subject rows: an unresolved frontier never completes."""

    node = IRNode(kind=IRNodeKind.SECTION, label="1")
    base_version = ProvisionVersion(effective="0000-00-00", content=node)
    one = ProvisionVersion(
        effective="2100-01-01", content=replace(node, text="a"), snapshot_ownership="complete_subtree"
    )
    two = ProvisionVersion(
        effective="2100-01-01", content=replace(node, text="b"), snapshot_ownership="complete_subtree"
    )

    def row(*versions: ProvisionVersion) -> owner._SubjectLocus:
        roles = (Role.BASE_STRUCTURAL_SEED,) + (Role.OPERATION_PRIMARY,) * (len(versions) - 1)
        return owner._SubjectLocus(
            address=LegalAddress(path=(("section", "1"),)),
            state_locus="body:0",
            crosswalk_reasons=(),
            base_node=node,
            base_title=None,
            candidates=tuple(
                owner._SubjectCandidate(
                    output_occurrence_id=f"sha256:{index}", role=role, enriched=False, version=version
                )
                for index, (role, version) in enumerate(zip(roles, versions, strict=True))
            ),
        )

    zero = row(base_version)
    unresolved = row(base_version, one, two)
    for subject in (zero, unresolved):
        assert owner._select_locus(subject, "2100-01-01") == owner._check_locus(subject, "2100-01-01")
    assert owner._select_locus(zero, "2100-01-01").outcome is LocusOutcome.RETAIN_BASE_STATE
    withheld = owner._select_locus(unresolved, "2100-01-01")
    assert withheld.outcome is LocusOutcome.WITHHELD_AMBIGUOUS
    assert [c.disposition for c in withheld.candidates] == [
        CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
        CandidateDisposition.WITHHELD_CONFLICT,
        CandidateDisposition.WITHHELD_CONFLICT,
    ]


def test_later_complete_snapshot_supersedes_and_each_instant_has_its_own_value(dependent: _Subject) -> None:
    first = compute_selected_legal_state(_request(dependent, "2101-06-01"))
    second = compute_selected_legal_state(_request(dependent, "2102-01-01"))
    assert type(first) is MaterializationCompleted and type(second) is MaterializationCompleted
    for instant, outcome in (("2101-06-01", first), ("2102-01-01", second)):
        assert check_selected_legal_state(_request(dependent, instant), outcome) == ()
    assert not same_address_closed_legal_value(first.value, second.value)
    section_3 = next(row for row in second.cut.loci if row.address.path == (("section", "3"),))
    assert [c.disposition for c in section_3.candidates][-1] is CandidateDisposition.ELIGIBLE_SELECTED
    assert second.value.body == dependent.served_body


def test_history_locus_without_base_topology_is_unavailable(single: _Subject) -> None:
    """A checked base that lacks a history locus gives no placement to assemble."""

    narrowed = _fragment(single.base, replace(single.base.body, children=single.base.body.children[:-1]))
    request = _request(single, "2100-01-01", base=_asserted(narrowed))
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.prerequisites == (SelectedLegalStatePrerequisite.LOCUS_UNAVAILABLE,)
    assert outcome.cut is not None
    orphan = next(row for row in outcome.cut.loci if row.address.path == (("section", "6"),))
    assert orphan.outcome is LocusOutcome.UNAVAILABLE and orphan.reasons == ("missing_topology",)
    assert check_selected_legal_state(request, outcome) == ()


def test_missing_prerequisites_are_named_and_never_positive(single: _Subject) -> None:
    unavailable = BaseOriginUnavailable(evidence_root="sha256:account")
    premise_only = SelectedLegalStateRequest(
        work_id="2023/127",
        instant="2100-01-01",
        scope=LegalStateScope.FULL_WORK,
        base=unavailable,
        history=HistoryNotCompiled(),
    )
    outcome = compute_selected_legal_state(premise_only)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.prerequisites == (
        SelectedLegalStatePrerequisite.MISSING_CHECKED_BASE_ORIGIN,
        SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,
    )
    assert check_selected_legal_state(premise_only, outcome) == ()
    missing_base = _request(single, "2100-01-01", base=unavailable)
    assert compute_selected_legal_state(missing_base) == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.MISSING_CHECKED_BASE_ORIGIN,), cut=None
    )
    # A fragment base cannot fill the full-work slot the protected consumer asks for.
    fragment_in_full = _request(single, "2100-01-01", scope=LegalStateScope.FULL_WORK)
    assert compute_selected_legal_state(fragment_in_full) == MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.BASE_SCOPE_MISMATCH,), cut=None
    )


def test_history_compiled_against_another_base_is_unavailable(single: _Subject) -> None:
    first = single.base.body.children[0]
    edited = replace(first, children=(*first.children, IRNode(kind=first.children[-1].kind, text="lisätty")))
    other = _fragment(single.base, replace(single.base.body, children=(edited, *single.base.body.children[1:])))
    request = _request(single, "2100-01-01", base=_asserted(other))
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationUnavailable
    assert outcome.cut is not None
    section_1 = next(row for row in outcome.cut.loci if row.address.path == (("section", "1"),))
    assert section_1.reasons == ("history_base_mismatch",)
    assert check_selected_legal_state(request, outcome) == ()


def test_checker_is_independent_of_selector_relation_and_assembly(
    single: _Subject, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _request(single, "2100-01-01")
    outcome = compute_selected_legal_state(request)
    assert type(outcome) is MaterializationCompleted
    zero = compute_selected_legal_state(_request(single, "2099-12-31"))
    assert type(zero) is MaterializationCompleted

    def poisoned(*args: object, **kwargs: object) -> None:
        raise AssertionError("checker called a producer step")

    for name in (
        "_select_locus",
        "_selected_outcome",
        "_relate",
        "_assemble",
        "_install",
        "close_address_closed_legal_state",
    ):
        monkeypatch.setattr(owner, name, poisoned)
    assert check_selected_legal_state(request, outcome) == ()
    # Coherently rehashed substitutions still fail on the relation they break.
    assert "value_root" in check_selected_legal_state(request, replace(outcome, value=zero.value))
    flipped = tuple(
        replace(row, outcome=LocusOutcome.RETAIN_BASE_STATE) if row.outcome is LocusOutcome.SELECTED_VERSION else row
        for row in outcome.cut.loci
    )
    tampered = owner.selected_legal_state_cut(
        request_root=outcome.cut.request_root,
        base_value_root=outcome.cut.base_value_root,
        loci=flipped,
        active_influence_roots=(),
    )
    assert "locus_decision" in check_selected_legal_state(request, replace(outcome, cut=tampered))
    withheld = MaterializationWithheld(cut=outcome.cut, relations=outcome.relations)
    assert "outcome" in check_selected_legal_state(request, withheld)


def test_masking_relation_is_explicit_and_overlay_is_withheld() -> None:
    """Synthetic cut rows over one nested pair: older descendant masked, newer withheld."""

    def cut_row(locus: str, outcome: LocusOutcome) -> owner.CutLocus:
        return owner.CutLocus(
            address=LegalAddress(path=(("section", locus),)),
            state_locus=locus,
            outcome=outcome,
            reasons=(),
            candidates=(
                owner.CutCandidate(
                    output_occurrence_id="sha256:x", disposition=CandidateDisposition.ELIGIBLE_SELECTED, reasons=()
                ),
            ),
        )

    def source(locus: str, effective: str) -> owner._SubjectLocus:
        version = ProvisionVersion(effective=effective, content=IRNode(kind=IRNodeKind.SECTION, label=locus))
        candidate = owner._SubjectCandidate(
            output_occurrence_id="sha256:x", role=Role.OPERATION_PRIMARY, enriched=False, version=version
        )
        return owner._SubjectLocus(
            address=LegalAddress(path=(("section", locus),)),
            state_locus=locus,
            crosswalk_reasons=(),
            base_node=None,
            base_title=None,
            candidates=(candidate,),
        )

    def relate(descendant_effective: str) -> owner.SnapshotRelationSet:
        sources = (source("body:0", "2100-01-01"), source("body:0/1", descendant_effective))
        return owner._relate(cut, owner._Subject(loci=sources, active_influence_roots=()))

    rows = (cut_row("body:0", LocusOutcome.SELECTED_VERSION), cut_row("body:0/1", LocusOutcome.RETAIN_BASE_STATE))
    cut = owner.selected_legal_state_cut(request_root="r", base_value_root="b", loci=rows, active_influence_roots=())
    masked = relate("0000-00-00")
    assert [r.kind for r in masked.relations] == [SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT]
    assert owner.assembled_snapshot_loci(masked) == ("body:0",)
    assert [r.kind for r in relate("2100-01-01").relations] == [SnapshotRelationKind.CONFLICT_WITHHELD]


_SLOT = "CheckedBaseLegalState"
_COPY_NAMES = frozenset({"replace", "copy", "deepcopy"})


def _slot_routes(tree: ast.AST) -> list[tuple[str, str | None]]:
    """Every route that can produce a slot value: a construction, an alias of
    the class (renamed import, binding, ``getattr``), or a dataclass
    replace/copy inside a function that names the slot."""

    routes: list[tuple[str, str | None]] = []

    def names_slot(node: ast.AST) -> bool:
        return any(
            (isinstance(item, ast.Name) and item.id == _SLOT)
            or (isinstance(item, ast.Attribute) and item.attr == _SLOT)
            or (isinstance(item, ast.Constant) and isinstance(item.value, str) and _SLOT in item.value)
            for item in ast.walk(node)
        )

    def is_slot(node: ast.AST | None) -> bool:
        return (isinstance(node, ast.Name) and node.id == _SLOT) or (isinstance(node, ast.Attribute) and node.attr == _SLOT)

    def is_copy(func: ast.AST) -> bool:
        if isinstance(func, ast.Name):
            return func.id in _COPY_NAMES
        return isinstance(func, ast.Attribute) and (
            func.attr == "__replace__"
            or (func.attr in _COPY_NAMES and isinstance(func.value, ast.Name) and func.value.id in {"dataclasses", "copy"}))

    def visit(node: ast.AST, function: str | None, slot_scope: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function, slot_scope = node.name, names_slot(node)
        if isinstance(node, ast.Call):
            if is_slot(node.func):
                routes.append(("construct", function))
            elif (isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) > 1
                  and isinstance(node.args[1], ast.Constant) and node.args[1].value == _SLOT):
                routes.append(("getattr", function))
            elif slot_scope and is_copy(node.func):
                routes.append(("copy", function))
        elif isinstance(node, ast.ImportFrom):
            if any(alias.name == _SLOT and alias.asname not in (None, _SLOT) for alias in node.names):
                routes.append(("alias_import", function))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and is_slot(node.value):
            routes.append(("alias_binding", function))
        for child in ast.iter_child_nodes(node):
            visit(child, function, slot_scope)

    visit(tree, None, False)
    return routes


@pytest.mark.parametrize(
    "source, route",
    [
        ("def f(v):\n    return CheckedBaseLegalState(value=v)\n", "construct"),
        ("from lawvm.core.selected_legal_state_cut import CheckedBaseLegalState as Slot\n", "alias_import"),
        ("def f(m):\n    Slot = m.CheckedBaseLegalState\n    return Slot\n", "alias_binding"),
        ("def f(m):\n    return getattr(m, 'CheckedBaseLegalState')\n", "getattr"),
        ("def f(base: 'CheckedBaseLegalState'):\n    return replace(base, origin_root='x')\n", "copy"),
        ("import dataclasses\ndef f(base: CheckedBaseLegalState):\n    return dataclasses.replace(base)\n", "copy"),
        ("import copy\ndef f(base: CheckedBaseLegalState):\n    return copy.copy(base)\n", "copy"),
        ("def f(base: CheckedBaseLegalState):\n    return base.__replace__(origin_root='x')\n", "copy"),
    ],
)
def test_slot_route_scan_sees_every_minting_route(source: str, route: str) -> None:
    assert [kind for kind, _function in _slot_routes(ast.parse(source))] == [route]


def test_slot_route_scan_ignores_reads_and_unrelated_copies() -> None:
    source = (
        "def f(base: CheckedBaseLegalState, text: str):\n"
        "    return type(base) is CheckedBaseLegalState and text.replace('a', 'b')\n"
        "def g(x):\n    return replace(x, y=1)\n"
    )
    assert _slot_routes(ast.parse(source)) == []


def test_only_the_base_origin_owner_mints_the_checked_base_slot() -> None:
    """A secondary ratchet: exactly one src route produces a slot, the Finnish
    checked-origin adapter's construction. The primary guard is the receiver
    ``receive_checked_base_legal_state``, which recomputes the slot
    (``test_cut_consumer_receives_only_the_recomputed_slot``). The
    transparent-family cut premise calls that receiver when the account
    origin is filled."""

    root = Path(owner.__file__).resolve().parents[1]
    routes = [
        (kind, str(path.relative_to(root)), function)
        for path in sorted(root.rglob("*.py"))
        for kind, function in _slot_routes(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert routes == [
        ("construct", "finland/enactment_genesis/whole_work_original_consumption.py", "checked_base_legal_state"),
    ]
