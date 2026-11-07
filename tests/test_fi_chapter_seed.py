"""Unit tests for lawvm.finland.chapter_seed — chapter-seeding helpers."""

from typing import Any, Dict, Optional, Tuple, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    IRStateSnapshotError,
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import check_invariants
from lawvm.corpus_store import CorpusStore
from lawvm.finland.chapter_seed import (
    ChapterSeedDiagnostic,
    _AMBIGUOUS_CONTAINER_PATH_RULE_ID,
    _chapters_in_gap,
    _chapter_missing_span_notice,
    _find_chapter_containers_with_omissions,
    _labels_in_missing_span,
    _last_chapter_label,
    _next_chapter_label,
    _op_targets_chapter,
    _rebuild_at_path,
    _strip_trailing_missing_span_notice,
    seed_missing_chapters,
)
from lawvm.finland.chapter_seed_targets import ChapterSeedSkip
from lawvm.finland.ops import OpType, AmendmentOp, ReplayProfile
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.replay_pipeline import ReplayPlan, execute_replay_plan
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.target_selector_facades import fi_chapter_target, fi_section_target

# ---------------------------------------------------------------------------
# IRNode fixture helpers
# ---------------------------------------------------------------------------


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=tuple(children))


def _omission() -> IRNode:
    return IRNode(kind=IRNodeKind.OMISSION)


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _hcontainer(label: str = "", *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.HCONTAINER, label=label or None, children=tuple(children))


def _section(label: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label)


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _subsection(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=tuple(children))


def _seedable(*pairs: Tuple[str, IRNode]) -> Dict[str, Tuple[str, IRNode]]:
    """Build a seedable dict from (label, ir_node) pairs, using 'dummy_mid' as amendment ID."""
    return {label: ("dummy_mid", node) for label, node in pairs}


class _FakeCorpus:
    def __init__(self, payloads: Dict[str, bytes]) -> None:
        self._payloads = payloads

    def read_source(self, statute_id: str) -> Optional[bytes]:
        return self._payloads.get(statute_id)


def _chapter_xml(label: str, section_label: str) -> bytes:
    return f"""
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <body>
      <chapter eId="chp_{label}">
        <num>{label} luku</num>
        <section eId="chp_{label}__sec_{section_label}">
          <num>{section_label} §</num>
        </section>
      </chapter>
    </body>
  </act>
</akomaNtoso>
""".encode()


# ---------------------------------------------------------------------------
# _find_chapter_containers_with_omissions
# ---------------------------------------------------------------------------


def test_find_chapter_containers_direct_body() -> None:
    tree = _body(_chapter("1"), _omission(), _chapter("3"))
    results = _find_chapter_containers_with_omissions(tree)
    assert len(results) == 1
    path, node = results[0]
    assert path == []
    assert node is tree


def test_find_chapter_containers_no_result_when_no_omission() -> None:
    tree = _body(_chapter("1"), _chapter("2"), _chapter("3"))
    results = _find_chapter_containers_with_omissions(tree)
    assert results == []


def test_find_chapter_containers_no_result_when_no_chapter() -> None:
    tree = _body(_section("1"), _omission())
    results = _find_chapter_containers_with_omissions(tree)
    assert results == []


def test_find_chapter_containers_nested_hcontainer() -> None:
    inner = _hcontainer("wrapper", _chapter("2"), _omission(), _chapter("5"))
    tree = _body(inner)
    results = _find_chapter_containers_with_omissions(tree)
    assert len(results) == 1
    path, node = results[0]
    assert node is inner
    # Path should have one step: (hcontainer, wrapper)
    assert path == [("hcontainer", "wrapper")]


def test_find_chapter_containers_does_not_recurse_into_chapter_children() -> None:
    # A chapter containing an omission but no sibling chapter — not a container
    ch = _chapter("1", _omission())
    tree = _body(ch)
    results = _find_chapter_containers_with_omissions(tree)
    # body has only a chapter, no omission at body level -> no match
    assert results == []


# ---------------------------------------------------------------------------
# _last_chapter_label
# ---------------------------------------------------------------------------


def test_last_chapter_label_returns_last() -> None:
    children = [_chapter("1"), _chapter("2"), _chapter("3")]
    assert _last_chapter_label(children) == "3"


def test_last_chapter_label_returns_none_when_no_chapters() -> None:
    children = [_omission(), _section("1")]
    assert _last_chapter_label(children) is None


def test_last_chapter_label_skips_non_chapter_at_end() -> None:
    children = [_chapter("2"), _omission()]
    assert _last_chapter_label(children) == "2"


# ---------------------------------------------------------------------------
# _next_chapter_label
# ---------------------------------------------------------------------------


def test_next_chapter_label_returns_immediately_following() -> None:
    c1 = _chapter("1")
    omit = _omission()
    c3 = _chapter("3")
    children = [c1, omit, c3]
    assert _next_chapter_label(omit, children) == "3"


def test_next_chapter_label_returns_none_when_last() -> None:
    c1 = _chapter("1")
    c2 = _chapter("2")
    children = [c1, c2]
    assert _next_chapter_label(c2, children) is None


def test_next_chapter_label_skips_non_chapter_nodes() -> None:
    c1 = _chapter("1")
    omit = _omission()
    sec = _section("5")
    c3 = _chapter("3")
    children = [c1, omit, sec, c3]
    assert _next_chapter_label(omit, children) == "3"


# ---------------------------------------------------------------------------
# _chapters_in_gap
# ---------------------------------------------------------------------------


def test_chapters_in_gap_returns_labels_between_bounds() -> None:
    seedable = _seedable(
        ("2", _chapter("2")),
        ("3", _chapter("3")),
        ("5", _chapter("5")),
    )
    result = _chapters_in_gap(seedable, prev_label="1", next_label="4")
    assert set(result) == {"2", "3"}


def test_chapters_in_gap_no_bound_includes_everything_before_next() -> None:
    seedable = _seedable(("1", _chapter("1")), ("2", _chapter("2")))
    result = _chapters_in_gap(seedable, prev_label=None, next_label="3")
    assert set(result) == {"1", "2"}


def test_chapters_in_gap_no_next_bound_includes_everything_after_prev() -> None:
    seedable = _seedable(("5", _chapter("5")), ("7", _chapter("7")))
    result = _chapters_in_gap(seedable, prev_label="4", next_label=None)
    assert set(result) == {"5", "7"}


def test_chapters_in_gap_empty_when_none_in_range() -> None:
    seedable = _seedable(("10", _chapter("10")))
    result = _chapters_in_gap(seedable, prev_label="1", next_label="3")
    assert result == []


def test_labels_in_missing_span_filters_declared_range() -> None:
    result = _labels_in_missing_span(["7", "8", "10"], start_label="7", end_label="10")
    assert result == ["7", "8"]


def test_chapter_missing_span_notice_reads_trailing_placeholder_text() -> None:
    chapter = _chapter(
        "6",
        IRNode(
            kind=IRNodeKind.SECTION,
            label="32",
            children=(
                _subsection("1", _content("Real content.")),
                _subsection("4", _content("Puuttuu luvut 7-11")),
                _omission(),
            ),
        ),
    )
    assert _chapter_missing_span_notice(chapter) == ("7", "11")


def test_strip_trailing_missing_span_notice_removes_placeholder_tail() -> None:
    chapter = _chapter(
        "6",
        IRNode(
            kind=IRNodeKind.SECTION,
            label="32",
            children=(
                _subsection("1", _content("Real content.")),
                _subsection("4", _content("Puuttuu luvut 7-11")),
                _omission(),
            ),
        ),
    )
    stripped = _strip_trailing_missing_span_notice(chapter)
    section = next(child for child in stripped.children if child.kind == IRNodeKind.SECTION)
    assert [child.kind for child in section.children] == [IRNodeKind.SUBSECTION]
    assert section.children[0].label == "1"


# ---------------------------------------------------------------------------
# _rebuild_at_path
# ---------------------------------------------------------------------------


def test_rebuild_at_path_empty_path_returns_replacement() -> None:
    tree = _body(_chapter("1"))
    replacement = _body(_chapter("2"))
    result = _rebuild_at_path(tree, [], replacement)
    assert result is replacement


def test_rebuild_at_path_one_level_replaces_matching_child() -> None:
    hc = _hcontainer("wrapper", _chapter("1"))
    tree = _body(hc)
    new_hc = _hcontainer("wrapper", _chapter("1"), _chapter("2"))
    result = _rebuild_at_path(tree, [("hcontainer", "wrapper")], new_hc)
    # The hcontainer should be replaced
    assert result.children[0] is new_hc


def test_rebuild_at_path_leaves_siblings_unchanged() -> None:
    hc1 = _hcontainer("a", _chapter("1"))
    hc2 = _hcontainer("b", _chapter("2"))
    tree = _body(hc1, hc2)
    new_hc1 = _hcontainer("a", _chapter("1"), _chapter("3"))
    result = _rebuild_at_path(tree, [("hcontainer", "a")], new_hc1)
    assert result.children[0] is new_hc1
    assert result.children[1] is hc2


def _conclusions_hcontainer() -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        label=None,
        text="Johtopäätös.",
        children=(_content("säilyy"),),
    )


def test_rebuild_at_path_replaces_located_unlabeled_hcontainer_once() -> None:
    provisions = _hcontainer("", _chapter("1"), _omission(), _chapter("3"))
    conclusions = _conclusions_hcontainer()
    tree = _body(provisions, conclusions)
    replacement = _hcontainer("", _chapter("1"), _chapter("2"), _chapter("3"))
    result = _rebuild_at_path(
        tree,
        [("hcontainer", "")],
        replacement,
        located=provisions,
    )
    assert result.children[0] is replacement
    assert result.children[1] is conclusions
    assert result.children[0] is not result.children[1]
    assert conclusions.text == "Johtopäätös."
    assert conclusions.children[0].text == "säilyy"
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=result)
    assert snapshot.node_count >= 1


def test_rebuild_at_path_replaces_located_nested_unlabeled_hcontainer_once() -> None:
    inner = _hcontainer("", _chapter("1"))
    provisions = _hcontainer("", inner)
    conclusions = _conclusions_hcontainer()
    tree = _body(provisions, conclusions)
    replacement = _hcontainer("", _chapter("1"), _chapter("2"))
    result = _rebuild_at_path(
        tree,
        [("hcontainer", ""), ("hcontainer", "")],
        replacement,
        located=inner,
    )
    assert result.children[0] is not result.children[1]
    assert result.children[0].children[0] is replacement
    assert result.children[1] is conclusions
    assert conclusions.text == "Johtopäätös."
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=result)
    assert snapshot.node_count >= 1


def test_rebuild_at_path_ambiguous_without_located_identity_leaves_tree_unchanged() -> None:
    provisions = _hcontainer("", _chapter("1"), _omission())
    conclusions = _conclusions_hcontainer()
    tree = _body(provisions, conclusions)
    replacement = _hcontainer("", _chapter("1"), _chapter("2"))
    diagnostics: list[ChapterSeedDiagnostic] = []
    missing = _rebuild_at_path(
        tree,
        [("hcontainer", "")],
        replacement,
        diagnostics_out=diagnostics,
    )
    foreign = _hcontainer("", _chapter("9"))
    foreign_diagnostics: list[ChapterSeedDiagnostic] = []
    unidentified = _rebuild_at_path(
        tree,
        [("hcontainer", "")],
        replacement,
        located=foreign,
        diagnostics_out=foreign_diagnostics,
    )
    for result, recorded in (
        (missing, diagnostics),
        (unidentified, foreign_diagnostics),
    ):
        assert result is tree
        assert result.children[0] is provisions
        assert result.children[1] is conclusions
        assert result.children[0] is not result.children[1]
        assert conclusions.text == "Johtopäätös."
        assert replacement not in result.children
        assert [diagnostic.rule_id for diagnostic in recorded] == [
            _AMBIGUOUS_CONTAINER_PATH_RULE_ID
        ]
        assert recorded[0].family == "source_pathology"
        assert recorded[0].blocking is True
        assert recorded[0].strict_disposition == "block"
        assert recorded[0].quirks_disposition == "record_failure"
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=result)
        assert snapshot.node_count >= 1


def test_seed_missing_chapters_does_not_alias_unlabeled_conclusions_sibling() -> None:
    provisions = _hcontainer("", _chapter("1"), _omission(), _chapter("3"))
    conclusions = _conclusions_hcontainer()
    tree = _body(provisions, conclusions)
    corpus = _FakeCorpus({"1929/237": _chapter_xml("2", "4")})
    diagnostics: list[ChapterSeedDiagnostic] = []

    updated, seeded = seed_missing_chapters(
        tree,
        ["1929/237"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    assert seeded == {ChapterSeedSkip(chapter_label="2", amendment_id="1929/237")}
    assert updated.children[0] is not updated.children[1]
    assert updated.children[1] is conclusions
    assert conclusions.text == "Johtopäätös."
    assert conclusions.children[0].text == "säilyy"
    provision_chapters = [
        child.label
        for child in updated.children[0].children
        if child.kind == IRNodeKind.CHAPTER
    ]
    assert provision_chapters == ["1", "2", "3"]
    assert _AMBIGUOUS_CONTAINER_PATH_RULE_ID not in {
        diagnostic.rule_id for diagnostic in diagnostics
    }
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=updated)
    assert snapshot.node_count >= 1


def test_seed_missing_chapters_refused_ambiguous_container_records_no_seed() -> None:
    """The same container in two slots is unidentified, so the seed is refused.

    Deleting the post-rebuild rollback still leaves ``_rebuild_at_path``
    returning the original tree. This test fails unless that refusal also
    drops the skip and the insertion diagnostic.
    """
    provisions = _hcontainer("", _chapter("1"), _omission(), _chapter("3"))
    tree = _body(provisions, provisions)
    corpus = _FakeCorpus({"1929/237": _chapter_xml("2", "4")})
    diagnostics: list[ChapterSeedDiagnostic] = []

    updated, seeded = seed_missing_chapters(
        tree,
        ["1929/237"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    assert updated is tree
    assert updated.children[0] is provisions
    assert updated.children[1] is provisions
    assert [
        child.label
        for child in provisions.children
        if child.kind == IRNodeKind.CHAPTER
    ] == ["1", "3"]
    assert seeded == set()
    assert [diagnostic.rule_id for diagnostic in diagnostics] == [
        _AMBIGUOUS_CONTAINER_PATH_RULE_ID,
        _AMBIGUOUS_CONTAINER_PATH_RULE_ID,
    ]
    assert "fi_chapter_seed_inserted_from_amendment_body" not in {
        diagnostic.rule_id for diagnostic in diagnostics
    }
    assert all(diagnostic.family == "source_pathology" for diagnostic in diagnostics)
    assert all(diagnostic.blocking is True for diagnostic in diagnostics)
    assert all(diagnostic.strict_disposition == "block" for diagnostic in diagnostics)
    assert all(diagnostic.quirks_disposition == "record_failure" for diagnostic in diagnostics)
    with pytest.raises(IRStateSnapshotError, match="repeats a node identity"):
        ImmutableIRStateSnapshot(exclusively_owned_root=updated)


def test_execute_replay_plan_surfaces_refused_ambiguous_chapter_seed() -> None:
    """Replay records the refusal and does not keep a chapter that was not inserted.

    A repeated node is not snapshot state, so it is not the plan's initial tree.
    ``execute_replay_plan`` still consumes the skip set and diagnostics returned
    by ``seed_missing_chapters`` for that tree.
    """
    provisions = _hcontainer("", _chapter("1"), _omission(), _chapter("3"))
    ambiguous = _body(provisions, provisions)
    replay_tree = _body()
    corpus = _FakeCorpus({"1991/1": _chapter_xml("2", "4")})
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=ReplayProfile(
            mode="legal_pit",
            synthesize_repeal_placeholders=False,
            replace_same_numbered_section_insert=False,
            replace_same_numbered_container_insert=False,
            normalize_replay_text=False,
        ),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=replay_tree,
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=replay_tree),
        amendment_records=[
            {
                "statute_id": "1991/1",
                "effective_date": "1991-01-01",
                "source_parent_id": "test/1",
                "edge_kind": "oracle_amendedBy",
            }
        ],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    compiled_ops: list[dict[str, object]] = []
    observed: list[tuple[IRNode, set[ChapterSeedSkip]]] = []

    def seed_refused_ambiguous_container(ir, mids, corpus_store, diagnostics_out=None):
        assert ir is replay_tree
        assert mids == ["1991/1"]
        updated, seeded = seed_missing_chapters(
            ambiguous,
            mids,
            corpus_store,
            diagnostics_out=diagnostics_out,
        )
        observed.append((updated, seeded))
        return ir, seeded

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.chapter_seed_skip == set()
        assert request.state.ir is replay_tree
        return PhaseResult(output=request.state)

    result = execute_replay_plan(
        plan,
        corpus=cast(CorpusStore, corpus),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=seed_refused_ambiguous_container,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
        compiled_ops_out=compiled_ops,
    )

    assert observed[0][0] is ambiguous
    assert observed[0][1] == set()
    assert result.ir is replay_tree
    assert [
        child.label
        for child in provisions.children
        if child.kind == IRNodeKind.CHAPTER
    ] == ["1", "3"]
    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        ("ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY", "obligation", True),
        ("ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY", "obligation", True),
    ]
    assert [finding.detail["rule_id"] for finding in findings] == [
        _AMBIGUOUS_CONTAINER_PATH_RULE_ID,
        _AMBIGUOUS_CONTAINER_PATH_RULE_ID,
    ]
    assert "fi_chapter_seed_inserted_from_amendment_body" not in {
        finding.detail["rule_id"] for finding in findings
    }
    assert compiled_ops == []


# ---------------------------------------------------------------------------
# _op_targets_chapter
# ---------------------------------------------------------------------------


def test_op_targets_chapter_true_for_chapter_level_op() -> None:
    op = AmendmentOp(op_id="", op_type=OpType.REPLACE, **fi_chapter_target("3"))
    assert _op_targets_chapter(op, {"3", "4"}) is True


def test_op_targets_chapter_true_for_section_scoped_to_chapter() -> None:
    op = AmendmentOp(
        op_id="", op_type=OpType.REPLACE, **fi_section_target("12", chapter="3")
    )
    assert _op_targets_chapter(op, {"3", "4"}) is True


def test_op_targets_chapter_false_when_chapter_not_in_set() -> None:
    op = AmendmentOp(op_id="", op_type=OpType.REPLACE, **fi_chapter_target("9"))
    assert _op_targets_chapter(op, {"3", "4"}) is False


def test_op_targets_chapter_false_for_unscoped_section_op() -> None:
    op = AmendmentOp(op_id="", op_type=OpType.REPLACE, **fi_section_target("5"))
    assert _op_targets_chapter(op, {"3", "4", "5"}) is False


def test_op_targets_chapter_uses_typed_selector_without_legacy_projection(monkeypatch: Any) -> None:
    op = AmendmentOp(
        op_id="",
        op_type=OpType.REPLACE,
        **fi_section_target("12", chapter="3"),
    )

    def _forbidden_projection(_selector: Any) -> Any:
        raise AssertionError("chapter-seed target predicate must not project target_cols")

    monkeypatch.setattr(
        "lawvm.finland.target_selector_codec.TargetSelectorCodecV1.to_legacy",
        staticmethod(_forbidden_projection),
    )

    assert _op_targets_chapter(op, {"3", "4"}) is True


def test_seed_missing_chapters_seeds_textual_gap_notice() -> None:
    tree = _body(
        _chapter(
            "6",
            IRNode(
                kind=IRNodeKind.SECTION,
                label="32",
                children=(
                    _subsection("1", _content("Existing section content.")),
                    _subsection("4", _content("Puuttuu luvut 7-11")),
                    _omission(),
                ),
            ),
        ),
        _chapter("11", _section("55")),
    )
    corpus = _FakeCorpus(
        {
            "1993/700": _chapter_xml("7", "33"),
            "1993/701": _chapter_xml("8", "38"),
            "1993/999": b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><act><body/></act></akomaNtoso>',
        }
    )
    diagnostics: list[ChapterSeedDiagnostic] = []

    updated, seeded = seed_missing_chapters(
        tree,
        ["1993/700", "1993/701", "1993/999"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    chapters = [child for child in updated.children if child.kind == IRNodeKind.CHAPTER]
    assert [child.label for child in chapters] == ["6", "7", "8", "11"]
    assert seeded == {
        ChapterSeedSkip(chapter_label="7", amendment_id="1993/700"),
        ChapterSeedSkip(chapter_label="8", amendment_id="1993/701"),
    }
    seeded_diagnostics = [
        diagnostic
        for diagnostic in diagnostics
        if diagnostic.rule_id == "fi_chapter_seed_inserted_from_amendment_body"
    ]
    assert [(diagnostic.chapter_label, diagnostic.source_statute) for diagnostic in seeded_diagnostics] == [
        ("7", "1993/700"),
        ("8", "1993/701"),
    ]
    assert all(diagnostic.family == "ontology_normalization" for diagnostic in seeded_diagnostics)
    assert all(diagnostic.phase == "payload_normalization" for diagnostic in seeded_diagnostics)
    assert all(diagnostic.blocking is False for diagnostic in seeded_diagnostics)
    assert all(diagnostic.strict_disposition == "block" for diagnostic in seeded_diagnostics)
    assert all(diagnostic.quirks_disposition == "apply" for diagnostic in seeded_diagnostics)
    # Every chapter in the declared span 7-11 is flagged unreconstructable: the
    # partially-seeded 7 and 8 (an amendment restored some sections but not the
    # original bodies the oracle carries) plus 9 and 10 that no amendment body
    # carries at all.
    assert [
        diagnostic.chapter_label
        for diagnostic in diagnostics
        if diagnostic.rule_id == "fi_chapter_seed_abridged_base_chapter_unreconstructable"
    ] == ["7", "8", "9", "10"]
    section32 = next(child for child in chapters[0].children if child.kind == IRNodeKind.SECTION)
    assert len(section32.children) == 1
    assert "Puuttuu luvut" not in str(section32.children[0].text or "")


def test_unmaterializable_span_chapters_covers_whole_span_and_skips_non_integer() -> None:
    from lawvm.finland.chapter_seed import _unmaterializable_span_chapters

    # Declared span 7-11, present next chapter 11: every chapter in the span is
    # unreconstructable, regardless of whether a partial seed was possible — a
    # seed from an amendment body restores at most newly-added sections, never
    # the original bodies the oracle carries.
    assert _unmaterializable_span_chapters(("7", "11"), "11") == ["7", "8", "9", "10"]
    # A non-integer endpoint yields no guesses rather than fabricating a range.
    assert _unmaterializable_span_chapters(("7", "11"), "11a") == []


def test_seed_missing_chapters_flags_unseedable_span_chapters() -> None:
    tree = _body(
        _chapter(
            "6",
            IRNode(
                kind=IRNodeKind.SECTION,
                label="32",
                children=(
                    _subsection("1", _content("Existing section content.")),
                    _subsection("4", _content("Puuttuu luvut 7-11")),
                    _omission(),
                ),
            ),
        ),
        _chapter("11", _section("55")),
    )
    # Chapter 8 is carried by an amendment body; 7, 9, 10 stay absent.
    corpus = _FakeCorpus({"1993/701": _chapter_xml("8", "38")})
    diagnostics: list[ChapterSeedDiagnostic] = []

    _updated, seeded = seed_missing_chapters(
        tree,
        ["1993/701"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    # The partial seed is still applied (section 38 is restored)...
    assert seeded == {ChapterSeedSkip(chapter_label="8", amendment_id="1993/701")}
    unreconstructable = [
        diagnostic
        for diagnostic in diagnostics
        if diagnostic.rule_id == "fi_chapter_seed_abridged_base_chapter_unreconstructable"
    ]
    # ...but every chapter in the declared span — including the partially-seeded
    # chapter 8 — is reported unreconstructable, because no amendment body
    # restates the chapter's original section bodies.
    assert [diagnostic.chapter_label for diagnostic in unreconstructable] == ["7", "8", "9", "10"]
    assert all(diagnostic.family == "source_pathology" for diagnostic in unreconstructable)
    assert all(diagnostic.phase == "acquisition" for diagnostic in unreconstructable)
    assert all(diagnostic.blocking is False for diagnostic in unreconstructable)
    assert all("Puuttuu luvut 7-11" in diagnostic.reason for diagnostic in unreconstructable)
    # The partially-seeded chapter's reason names the subset-restatement limit.
    by_label = {d.chapter_label: d for d in unreconstructable}
    assert "newly added section" in by_label["8"].reason


def test_seed_missing_chapters_flags_unseeded_implicit_numeric_gap_chapters() -> None:
    tree = _body(
        _chapter("3", _section("13")),
        _chapter("8", _section("49")),
    )
    corpus = _FakeCorpus(
        {
            "1992/163": _chapter_xml("5", "32"),
            "1994/328": _chapter_xml("6", "46"),
        }
    )
    diagnostics: list[ChapterSeedDiagnostic] = []

    _updated, seeded = seed_missing_chapters(
        tree,
        ["1992/163", "1994/328"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    assert seeded == set()
    unreconstructable = [
        diagnostic
        for diagnostic in diagnostics
        if diagnostic.rule_id == "fi_chapter_seed_abridged_base_chapter_unreconstructable"
    ]
    assert [diagnostic.chapter_label for diagnostic in unreconstructable] == ["4", "7"]
    assert all("jumps from chapter 3 to chapter 8" in diagnostic.reason for diagnostic in unreconstructable)
    by_label = {d.chapter_label: d for d in unreconstructable}
    assert "no amendment body carries chapter 7" in by_label["7"].reason


def test_seed_missing_chapters_records_source_scan_failures() -> None:
    tree = _body(_chapter("1"), _omission(), _chapter("3"))
    corpus = _FakeCorpus({"1993/bad": b"<akomaNtoso><broken></akomaNtoso>"})
    diagnostics: list[ChapterSeedDiagnostic] = []

    updated, seeded = seed_missing_chapters(
        tree,
        ["1993/missing", "1993/bad"],
        cast(Any, corpus),
        diagnostics_out=diagnostics,
    )

    assert updated is tree
    assert seeded == set()
    assert [diagnostic.rule_id for diagnostic in diagnostics] == [
        "fi_chapter_seed_source_missing",
        "fi_chapter_seed_source_xml_parse_failed",
    ]
    assert [diagnostic.source_statute for diagnostic in diagnostics] == [
        "1993/missing",
        "1993/bad",
    ]
    assert all(diagnostic.family == "source_pathology" for diagnostic in diagnostics)
    assert all(diagnostic.phase == "acquisition" for diagnostic in diagnostics)
    assert all(diagnostic.blocking is True for diagnostic in diagnostics)
    assert all(diagnostic.strict_disposition == "block" for diagnostic in diagnostics)
    assert diagnostics[0].as_detail()["rule_id"] == "fi_chapter_seed_source_missing"
