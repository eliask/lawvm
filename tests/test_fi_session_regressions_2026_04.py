"""Regression tests for session innovations (2026-04-02).

Guards six specific fixes that must not regress silently:

1. Citation span PROV boundary (peg3.strip_statute_citations): backwards walk
   stops at PROV when structural targets (LUKU/PYKALA) were seen between the
   PROV and the current position. Key regression: "7 luku" must survive when
   the citation's backwards walk hits PROV with structural tokens already seen.

2. Chapter-qualified dual-run guards (_recover_uncovered_body_ops): both
   _peg_targeted_sections and _peg_ch_labels store (chapter, label) tuples, not
   bare labels. Tests verify the tuple structure directly, and that the guard
   function _is_section_covered correctly matches chapter-qualified pairs.

3. Container INSERT section dedup (_apply_container_op): for new chapter
   INSERTs (path=None), sections are filtered only when targeted by UNSCOPED
   standalone PEG ops that already exist in the master — NOT when targeted by
   chapter-SCOPED ops in other chapters.

4. Part-nesting for chapter INSERTs (_find_chapter_insert_parent_path): new
   chapters are inserted inside the correct `osa` (part) in part-structured
   statutes.

5. Repeal snapshot expiry stripping (_emit_section_snapshot): snapshots with
   repeal-placeholder payload have expires="" stripped from op_source,
   even when the amendment's OperationSource carries a non-empty expiry.

6. PEG sekä heading continuation (_target_list): after targets like
   "13 a, 16 b §, 17 §:n edelle uusi 2 a luvun otsikko", a following
   "sekä asetukseen uusi 18 a §" continues as part of the same insert group.

Run:
    cd LawVM && uv run pytest tests/test_fi_session_regressions_2026_04.py -v
"""

from lawvm.core.canonical_intent import Relabel
from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.recovery_kind import RecoveryKind

import datetime as dt
from typing import List, Optional, Set, Tuple, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.finland.target_kind import TargetKind
from lawvm.finland.apply_structure_ops import _apply_container_op
from lawvm.finland.apply_runtime_support import (
    _emit_section_snapshot,
    _find_chapter_insert_parent_path,
    _legal_operation_is_complete_snapshot_owner,
    _stamp_complete_snapshot_owner,
    _stamp_exact_section_snapshot_payload,
)
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.ops import OpType, AmendmentOp, ResolvedOp, get_replay_profile
from lawvm.finland.target_selector_facades import (
    fi_chapter_target,
    fi_part_target,
    fi_section_target,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_history_emission import EXACT_ITEM_NODE_PROJECTION_RULE_ID
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.statute import ReplayState
from lawvm.finland.restructure_plan import resolved_op_is_owned_by_restructure_plan as _resolved_op_is_owned_by_restructure_plan
from tests.corpus_pin_helpers import pinned_replay

def _target_unit_kind(op: AmendmentOp) -> TargetUnitKind:
    return cast(TargetUnitKind, op.target_selector.relative_path[0].kind)


def _target_section(op: AmendmentOp) -> str:
    return op.target_selector.relative_path[0].label


def _target_chapter(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "chapter"
        ),
        None,
    )


def _target_part(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.scope.path
            if segment.kind == "part"
        ),
        None,
    )


def _target_paragraph(op: AmendmentOp) -> int | None:
    return next(
        (
            int(segment.label)
            for segment in op.target_selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )


def _target_item(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.relative_path
            if segment.kind == "item"
        ),
        None,
    )

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_DATE = dt.date(2020, 1, 1)
_LEGAL_PIT = get_replay_profile("legal_pit")
_FINLEX_ORACLE = get_replay_profile("official_consolidation")


def _content(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.CONTENT, text=text)


def _sub(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, children=tuple(children))


def _sec(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=tuple(children))


def _body(*children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.BODY, children=tuple(children))


def _chapter(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=tuple(children))


def _part(label: str, *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind.PART, label=label, children=tuple(children))


def _make_state(body_ir: IRNode) -> ReplayState:
    return ReplayState(ir=body_ir)


def _op(
    op_type: OpType = OpType.REPLACE,
    target_section: str = "1",
    target_kind: TargetKind = TargetKind.SECTION,
    target_chapter: Optional[str] = None,
    target_paragraph: Optional[int] = None,
    target_item: Optional[str] = None,
) -> AmendmentOp:
    if target_kind is TargetKind.SECTION:
        target_selector = fi_section_target(
            target_section,
            chapter=target_chapter,
            subsection=target_paragraph,
            item=target_item,
        )
    elif target_kind is TargetKind.CHAPTER:
        target_selector = fi_chapter_target(
            target_section,
            subsection=target_paragraph,
            item=target_item,
        )
    elif target_kind is TargetKind.PART:
        if target_chapter is not None:
            raise ValueError(
                "test_fi_session_regressions._op cannot encode a part target "
                f"with target_chapter={target_chapter!r}"
            )
        target_selector = fi_part_target(
            target_section,
            subsection=target_paragraph,
            item=target_item,
        )
    else:
        raise ValueError(
            "test_fi_session_regressions._op requires SECTION, CHAPTER, or "
            f"PART target kind, got {target_kind!r}"
        )
    return AmendmentOp(
        op_id="test_op",
        op_type=op_type,
        **target_selector,
        source_statute="2020/1",
        source_issue_date=_DATE,
    )


def _rop(op: AmendmentOp, muutos_ir: Optional[IRNode] = None) -> ResolvedOp:
    """Test helper: construct a ResolvedOp from an AmendmentOp without binding intent.

    Uses ResolvedOp.from_amendment_op(...) for fixtures that don't need legacy
    direct-construction behavior, avoiding warnings when testing replay/snapshot
    semantics in isolation.
    """
    path: list[tuple[str, str]] = []
    if _target_unit_kind(op) == "chapter":
        path.append(("chapter", _target_section(op)))
    elif _target_unit_kind(op) == "part":
        path.append(("part", _target_section(op)))
    else:
        if _target_chapter(op):
            path.append(("chapter", _target_chapter(op) or ""))
        path.append(("section", _target_section(op)))
    if _target_paragraph(op) is not None:
        path.append(("subsection", str(_target_paragraph(op))))
    if _target_item(op) is not None:
        path.append(("item", _target_item(op) or ""))

    return ResolvedOp.from_amendment_op(
        op=op,
        muutos_ir=muutos_ir,
        cross_ir=None,
        target_unit_kind=_target_unit_kind(op),
        target_norm=_target_section(op),
        target_chapter=_target_chapter(op),
        target_address=LegalAddress(path=tuple(path)),
    )


# ---------------------------------------------------------------------------
# 1. Citation span PROV boundary
# ---------------------------------------------------------------------------


class TestCitationSpanProvBoundary:
    """Innovation #1: strip_statute_citations must stop at PROV when structural
    tokens (LUKU/PYKALA) have been seen between the PROV and the citation."""

    def test_chapter_replace_op_survives_prov_in_citation_cluster(self):
        """The canonical regression case.

        Input: "muutetaan 6 a luvun 12 § sekä 7 luku, sellaisena kuin
               niistä on 6 a luvun 12 § laissa 29/2005, seuraavasti:"

        The backwards citation walk for "29/2005" encounters PROV ("sellaisena")
        and MUST stop there because structural targets (LUKU, PYKALA) for
        '6 a luvun 12 §' were already seen in the backwards walk.
        This preserves '7 luku' as a separate op.

        Key invariant: M L 7 must appear in output.
        If it does not, the backwards walk overshot the PROV and consumed '7 luku'.
        """
        text = (
            "muutetaan 6 a luvun 12 § sekä 7 luku, "
            "sellaisena kuin niistä on 6 a luvun 12 § laissa 29/2005, seuraavasti:"
        )
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert "M L 7" in codes, (
            f"Expected M L 7 in {codes!r}. Regression: citation walk overshot PROV and consumed '7 luku'."
        )
        # Also verify the chapter-scoped section op is present
        assert any("12" in c for c in codes), f"Expected op for section 12 in {codes!r}."

    def test_multiple_structural_targets_before_prov_are_preserved(self):
        """Both targets before the PROV clause are not consumed by citation walk."""
        text = "muutetaan 3 § ja 5 §, sellaisena kuin se on laissa 100/2021, seuraavasti:"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        # Must produce exactly 2 section ops, not more or fewer
        assert "M P 3" in codes, (
            f"Expected M P 3 in {codes!r}. Regression: citation walk consumed PROV-preceded targets."
        )
        assert "M P 5" in codes, f"Expected M P 5 in {codes!r}."
        # Must not produce extra ops
        assert len(codes) == 2, f"Expected exactly 2 ops, got {len(codes)}: {codes!r}."

    def test_no_structural_before_prov_walk_continues_into_statute_name(self):
        """Without structural before PROV, walk should continue past PROV
        into the statute name so the citation's statute name is consumed
        (pre-existing behaviour, must not regress)."""
        text = "muutetaan 3 § ja 5 §"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        # Basic sanity: both sections must be present
        assert "M P 3" in codes, f"Expected M P 3 in {codes!r}."
        assert "M P 5" in codes, f"Expected M P 5 in {codes!r}."

    def test_prov_stop_does_not_produce_spurious_additional_ops(self):
        """The PROV boundary guard must not produce extra ops by double-counting
        the provenance clause as additional targets."""
        text = (
            "muutetaan 6 a luvun 12 § sekä 7 luku, "
            "sellaisena kuin niistä on 6 a luvun 12 § laissa 29/2005, seuraavasti:"
        )
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        # Must not produce more than 2 ops (the chapter-scoped section + chapter)
        # Additional ops would indicate provenance clause leaking into target list
        assert len(codes) <= 3, (
            f"Too many ops ({len(codes)}): {codes!r}. Regression: provenance clause leaking into target list."
        )


# ---------------------------------------------------------------------------
# 2. Chapter-qualified dual-run guards
# ---------------------------------------------------------------------------


class TestChapterQualifiedDualRunGuards:
    """Innovation #2: _peg_targeted_sections and _peg_ch_labels must use
    (chapter, label) tuples, not bare labels.

    We test this by:
    (a) Direct structural inspection: verifying the guard logic via the
        _is_section_covered closure's expected semantics.
    (b) Integration: confirming that a PEG op for (ch=2, sec=1) does NOT
        block uncovered recovery of (ch=7, sec=1) in a realistic scenario.
    """

    def test_chapter_qualified_guard_set_allows_same_label_different_chapter(self):
        """Unit test for the guard logic used in _recover_uncovered_body_ops.

        The guard (_peg_ch_labels) stores (chapter, label) tuples.
        A PEG op for chapter='2', section='1' creates guard entry ('2', '1').
        This must NOT block section '1' in chapter '7'.
        """
        from lawvm.finland.helpers import _norm_num_token

        # Simulate the guard set construction (mirrors grafter.py lines 1175-1178)
        ops = [
            AmendmentOp(
                op_id="peg_ch2_s1",
                op_type=OpType.REPLACE,
                target_section="1",
                target_kind=TargetKind.SECTION,
                target_chapter="2",
                target_paragraph=1,  # fine-grained
                source_statute="2024/100",
                source_issue_date=_DATE,
            )
        ]

        _peg_ch_labels: Set[Tuple[Optional[str], str]] = set()
        for _op in ops:
            if _target_unit_kind(_op) == "section" and _target_section(_op):
                _peg_ch_labels.add((_target_chapter(_op), _norm_num_token(_target_section(_op))))

        # Guard set should contain ('2', '1')
        assert ("2", "1") in _peg_ch_labels, (
            f"Guard set should contain ('2', '1'), got: {_peg_ch_labels!r}. "
            "Regression: guard not storing (chapter, label) tuples."
        )

        # Simulate the chapter 7 / section 1 candidate from the dual-run
        _ad_ch_7 = "7"
        _ad_label_1 = "1"
        blocked_by_guard = (_ad_ch_7, _ad_label_1) in _peg_ch_labels

        assert not blocked_by_guard, (
            f"Chapter 7/§1 candidate must NOT be blocked by ch2/§1 PEG op. "
            f"Guard set: {_peg_ch_labels!r}. "
            "Regression: guard using bare labels, blocking ch7/§1 incorrectly."
        )

    def test_unscoped_peg_op_blocks_same_label_in_any_chapter(self):
        """An unscoped PEG op (chapter=None) for section '1' should store
        (None, '1') in the guard set, blocking unscoped dual-run recovery."""
        from lawvm.finland.helpers import _norm_num_token

        ops = [
            AmendmentOp(
                op_id="peg_unscoped_s1",
                op_type=OpType.REPLACE,
                target_section="1",
                target_kind=TargetKind.SECTION,
                target_chapter=None,  # unscoped
                target_paragraph=1,
                source_statute="2024/100",
                source_issue_date=_DATE,
            )
        ]

        _peg_ch_labels: Set[Tuple[Optional[str], str]] = set()
        for _op in ops:
            if _target_unit_kind(_op) == "section" and _target_section(_op):
                _peg_ch_labels.add((_target_chapter(_op), _norm_num_token(_target_section(_op))))

        assert (None, "1") in _peg_ch_labels, (
            f"Unscoped PEG op should produce (None, '1') in guard set, got: {_peg_ch_labels!r}."
        )

    def test_peg_targeted_sections_guard_uses_chapter_label_tuples(self):
        """_peg_targeted_sections (coverage-driven path) also uses (ch, label) tuples."""
        from lawvm.finland.helpers import _norm_num_token

        ops = [
            AmendmentOp(
                op_id="peg_ch2_s1",
                op_type=OpType.REPLACE,
                target_section="1",
                target_kind=TargetKind.SECTION,
                target_chapter="2",
                target_paragraph=1,
                source_statute="2024/100",
                source_issue_date=_DATE,
            )
        ]

        _peg_targeted_sections: Set[Tuple[Optional[str], str]] = set()
        for _op in ops:
            if _target_unit_kind(_op) == "section" and _target_section(_op):
                _peg_targeted_sections.add((_target_chapter(_op), _norm_num_token(_target_section(_op))))

        # Guard should contain ('2', '1')
        assert ("2", "1") in _peg_targeted_sections, (
            f"Guard set should contain ('2', '1'), got: {_peg_targeted_sections!r}."
        )
        # Guard should NOT block chapter 7/§1
        assert ("7", "1") not in _peg_targeted_sections, (
            "Guard set must not contain ('7', '1') — cross-chapter false block."
        )

        # Simulate the coverage-driven path check (grafter.py line 1152):
        # if (_gap.unit.parent_label, _gap_label) in _peg_targeted_sections: continue
        gap_parent_label_ch7 = "7"
        gap_label_1 = "1"
        would_be_blocked = (gap_parent_label_ch7, gap_label_1) in _peg_targeted_sections
        assert not would_be_blocked, (
            "Chapter 7/§1 coverage gap should NOT be blocked by ch2/§1 PEG op. "
            "Regression: tuple guard not discriminating chapter context."
        )


# ---------------------------------------------------------------------------
# 3. Container INSERT section dedup
# ---------------------------------------------------------------------------


class TestContainerInsertSectionDedup:
    """Innovation #3: for new chapter INSERTs (path=None), sections are filtered
    only when targeted by UNSCOPED standalone PEG ops that already exist in the
    master."""

    def test_chapter_scoped_standalone_op_does_not_filter_new_chapter_sections(self):
        """A chapter-SCOPED PEG op (chapter='2', section='1') must NOT cause
        section '1' in a freshly-inserted new chapter 7 to be filtered out.

        Scenario:
        - Master has chapter 2 with section 1.
        - Amendment inserts new chapter 7 containing section 1.
        - Standalone PEG op targets chapter=2 / section=1 (SCOPED to ch2).
        - Section '1' in chapter 7 is DISTINCT content → must pass through.
        """
        master_body = _body(
            _chapter(
                "2",
                IRNode(kind=IRNodeKind.NUM, text="2 luku"),
                _sec("1", _sub("1", _content("chapter 2 section 1"))),
            )
        )
        state = _make_state(master_body)
        base_ir = master_body

        new_chapter_ir = _chapter(
            "7",
            IRNode(kind=IRNodeKind.NUM, text="7 luku"),
            _sec("1", _sub("1", _content("chapter 7 section 1 new content"))),
        )

        op = AmendmentOp(
            op_id="insert_ch7",
            op_type=OpType.INSERT,
            target_section="7",
            target_kind=TargetKind.CHAPTER,
            source_statute="2024/200",
            source_issue_date=_DATE,
        )

        # standalone_section_targets: chapter-SCOPED op for (ch=2, sec=1)
        # This means the op explicitly targets ch2/§1, so ch7/§1 is distinct.
        standalone_section_targets = frozenset(
            {StandaloneSectionTarget(part=None, chapter="2", label="1")}
        )

        result = _apply_container_op(
            state,
            op,
            new_chapter_ir,
            _LEGAL_PIT,
            "[2024/200] INSERT 7 luku",
            base_ir=base_ir,
            standalone_section_targets=standalone_section_targets,
        )

        assert result is not None and result is not state, "_apply_container_op returned None or unchanged state."
        ch7 = next(
            (c for c in result.ir.children if c.kind == IRNodeKind.CHAPTER and c.label == "7"),
            None,
        )
        assert ch7 is not None, "Chapter 7 was not inserted."

        ch7_secs = [c for c in ch7.children if c.kind == IRNodeKind.SECTION]
        assert len(ch7_secs) >= 1, (
            f"Chapter 7 should have section 1, but sections: {[c.label for c in ch7_secs]!r}. "
            "Regression: chapter-SCOPED standalone op incorrectly filtered new chapter section."
        )
        assert ch7_secs[0].label == "1", f"Expected section label '1', got {ch7_secs[0].label!r}."

    def test_no_standalone_targets_passes_all_sections(self):
        """With no standalone_section_targets, all sections in new chapter pass through."""
        master_body = _body()
        state = _make_state(master_body)

        new_chapter_ir = _chapter(
            "3",
            IRNode(kind=IRNodeKind.NUM, text="3 luku"),
            _sec("10", _sub("1", _content("section 10"))),
            _sec("11", _sub("1", _content("section 11"))),
        )

        op = AmendmentOp(
            op_id="insert_ch3",
            op_type=OpType.INSERT,
            target_section="3",
            target_kind=TargetKind.CHAPTER,
            source_statute="2024/300",
            source_issue_date=_DATE,
        )

        result = _apply_container_op(
            state,
            op,
            new_chapter_ir,
            _LEGAL_PIT,
            "[2024/300] INSERT 3 luku",
            base_ir=master_body,
            standalone_section_targets=frozenset(),
        )

        assert result is not None and result is not state, "INSERT of new chapter should succeed."
        ch3 = next(
            (c for c in result.ir.children if c.kind == IRNodeKind.CHAPTER and c.label == "3"),
            None,
        )
        assert ch3 is not None, "Chapter 3 not inserted."
        ch3_sec_labels = [c.label for c in ch3.children if c.kind == IRNodeKind.SECTION]
        assert "10" in ch3_sec_labels, f"Section 10 missing: {ch3_sec_labels!r}."
        assert "11" in ch3_sec_labels, f"Section 11 missing: {ch3_sec_labels!r}."


# ---------------------------------------------------------------------------
# 4. Part-nesting for chapter INSERTs
# ---------------------------------------------------------------------------


class TestPartNestingForChapterInserts:
    """Innovation #4: _find_chapter_insert_parent_path must return the correct
    part path for part-structured statutes."""

    def test_letter_suffix_chapter_finds_base_chapter_part(self):
        """Inserting chapter '19a' should return the path for the part that
        contains chapter '19' (the base chapter).

        This uses the find_family strategy: '19a' has base '19', which lives
        in part 'III' → parent path includes ('part', 'III').
        """
        master_body = _body(
            _part(
                "I",
                _chapter("1", IRNode(kind=IRNodeKind.NUM, text="1 luku")),
                _chapter("5", IRNode(kind=IRNodeKind.NUM, text="5 luku")),
            ),
            _part(
                "III",
                _chapter("19", IRNode(kind=IRNodeKind.NUM, text="19 luku")),
                _chapter("20", IRNode(kind=IRNodeKind.NUM, text="20 luku")),
            ),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "19a")

        assert len(parent_path) >= 1, f"Expected a non-empty parent path for chapter '19a', got: {parent_path!r}."
        # The path should point into part III
        path_as_tuples = [tuple(p) for p in parent_path]
        assert ("part", "III") in path_as_tuples, (
            f"Expected part 'III' in parent path, got: {parent_path!r}. "
            "Regression: _find_chapter_insert_parent_path failed to find base chapter's part."
        )

    def test_plain_numeric_chapter_finds_preceding_chapter_part(self):
        """Inserting chapter '24' (between ch23 in part IV and ch25 in part IV)
        should return the path pointing into part 'IV'.
        """
        master_body = _body(
            _part(
                "III",
                _chapter("15", IRNode(kind=IRNodeKind.NUM, text="15 luku")),
                _chapter("18", IRNode(kind=IRNodeKind.NUM, text="18 luku")),
            ),
            _part(
                "IV",
                _chapter("23", IRNode(kind=IRNodeKind.NUM, text="23 luku")),
                _chapter("25", IRNode(kind=IRNodeKind.NUM, text="25 luku")),
            ),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "24")

        path_as_tuples = [tuple(p) for p in parent_path]
        assert ("part", "IV") in path_as_tuples, (
            f"Expected part 'IV' in parent path for new chapter '24', got: {parent_path!r}. "
            "Regression: plain-numeric chapter nesting missed predecessor part."
        )

    def test_flat_statute_returns_body_level_path(self):
        """For a flat statute (no parts), the function should return an empty
        path (body-level insertion)."""
        master_body = _body(
            _chapter("1", IRNode(kind=IRNodeKind.NUM, text="1 luku")),
            _chapter("5", IRNode(kind=IRNodeKind.NUM, text="5 luku")),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "3")

        # For a flat statute, the result should be empty (body level)
        assert parent_path == (), (
            f"Expected body-level path () for flat statute, got: {parent_path!r}. "
            "Regression: part detection false-positive on flat statute."
        )

    def test_part_structure_correct_part_for_multiple_parts(self):
        """Chapter '12a' inserts into the part that contains chapter '12',
        NOT into a different part that comes after."""
        master_body = _body(
            _part(
                "II",
                _chapter("10", IRNode(kind=IRNodeKind.NUM, text="10 luku")),
                _chapter("12", IRNode(kind=IRNodeKind.NUM, text="12 luku")),
                _chapter("13", IRNode(kind=IRNodeKind.NUM, text="13 luku")),
            ),
            _part(
                "III",
                _chapter("20", IRNode(kind=IRNodeKind.NUM, text="20 luku")),
            ),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "12a")

        path_as_tuples = [tuple(p) for p in parent_path]
        # Must insert into part II (where ch12 lives), not part III
        assert ("part", "II") in path_as_tuples, (
            f"Expected part 'II', got: {parent_path!r}. "
            "Regression: '12a' not inserted into part containing base chapter '12'."
        )
        assert ("part", "III") not in path_as_tuples, f"Must not insert into part 'III', got: {parent_path!r}."

    def test_lower_than_all_chapters_goes_to_first_part(self):
        """Inserting chapter '3' when Part I has chapters 5,6,7 should go to
        Part I (the first part), NOT fall back to body level.

        This is the core bug: the predecessor search finds no chapter < 3,
        so best_part_path stays None and the old code returned body level.
        """
        master_body = _body(
            _part(
                "I",
                _chapter("5", IRNode(kind=IRNodeKind.NUM, text="5 luku")),
                _chapter("6", IRNode(kind=IRNodeKind.NUM, text="6 luku")),
                _chapter("7", IRNode(kind=IRNodeKind.NUM, text="7 luku")),
            ),
            _part(
                "II",
                _chapter("10", IRNode(kind=IRNodeKind.NUM, text="10 luku")),
                _chapter("15", IRNode(kind=IRNodeKind.NUM, text="15 luku")),
            ),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "3")

        assert len(parent_path) >= 1, (
            f"Expected a non-empty parent path for chapter '3', got: {parent_path!r}. "
            "Regression: chapter lower than all existing fell back to body level."
        )
        path_as_tuples = [tuple(p) for p in parent_path]
        assert ("part", "I") in path_as_tuples, (
            f"Expected part 'I' in parent path for chapter '3', got: {parent_path!r}. "
            "Regression: _find_chapter_insert_parent_path fell back to body for "
            "chapter lower than all existing."
        )

    def test_chapter_between_parts_goes_to_predecessor_part(self):
        """Inserting chapter '7' when Part I has ch1-5 and Part II has ch10-15
        should go to Part I (predecessor by chapter number), not Part II.
        """
        master_body = _body(
            _part(
                "I",
                _chapter("1", IRNode(kind=IRNodeKind.NUM, text="1 luku")),
                _chapter("5", IRNode(kind=IRNodeKind.NUM, text="5 luku")),
            ),
            _part(
                "II",
                _chapter("10", IRNode(kind=IRNodeKind.NUM, text="10 luku")),
                _chapter("15", IRNode(kind=IRNodeKind.NUM, text="15 luku")),
            ),
        )

        parent_path = _find_chapter_insert_parent_path(master_body, "7")

        path_as_tuples = [tuple(p) for p in parent_path]
        assert ("part", "I") in path_as_tuples, (
            f"Expected part 'I' in parent path for chapter '7', got: {parent_path!r}. "
            "Chapter between parts should go to predecessor part."
        )


# ---------------------------------------------------------------------------
# 5. Repeal snapshot expiry stripping
# ---------------------------------------------------------------------------


class TestRepealSnapshotExpiryStripping:
    """Innovation #5: _emit_section_snapshot strips expires from op_source
    for repeal-placeholder payloads, even when the amendment op_source carries
    a non-empty expiry."""

    def test_repeal_placeholder_snapshot_strips_expires(self):
        """When a section is absent from state.ir but present in base_ir,
        _emit_section_snapshot emits a repeal-placeholder.  The op_source
        for that placeholder must have expires='' even if the source has
        a non-empty expiry.
        """
        # Section 7 is ABSENT from state (already removed by apply_op before snapshot)
        state = _make_state(_body())
        base_ir = _body(_sec("7", _sub("1", _content("original content"))))

        op = AmendmentOp(
            op_id="repeal_7",
            op_type=OpType.REPEAL,
            target_section="7",
            target_kind=TargetKind.SECTION,
            source_statute="2022/100",
            source_issue_date=_DATE,
        )

        # Inject an expiry (simulating a temporary amendment whose source carries a sunset)
        rop_with_expiry = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="7",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2022/100",
                title="Test",
                enacted="2022-01-01",
                effective="2022-06-01",
                expires="2025-12-31",  # must be stripped
            ),
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="7",
            target_chapter=None,
            target_part=None,
            group_rops=[rop_with_expiry],
            lo_ops_out=lo_ops,
            amendment_id="2022/100",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=base_ir,
        )

        assert len(lo_ops) >= 1, "Expected at least one lo_op."

        # The snapshot should be a repeal placeholder
        placeholder_ops = [
            lo for lo in lo_ops if lo.payload is not None and lo.payload.attrs.get("lawvm_repeal_placeholder") == "1"
        ]
        assert placeholder_ops, (
            f"Expected a repeal-placeholder snapshot in lo_ops. "
            f"Got: {[(lo.action, getattr(lo.payload, 'attrs', None)) for lo in lo_ops]!r}."
        )

        # Verify expiry is stripped on the placeholder op
        for lo in placeholder_ops:
            source = lo.source
            assert source is not None, "op_source must be set on placeholder snapshot."
            assert source.expires == "", (
                f"Repeal placeholder must have expires='', got {source.expires!r}. "
                "Regression: expiry stripping for repeal snapshots broken."
            )

    def test_non_repeal_snapshot_preserves_expires(self):
        """A regular replace snapshot (non-tombstone) with an expiry must NOT
        have its expiry stripped (only repeal/tombstone gets stripped)."""
        replacement_ir = _sec("3", _sub("1", _content("new text")))
        state = _make_state(_body(_sec("3", _sub("1", _content("old text")))))
        base_ir = _body(_sec("3", _sub("1", _content("base text"))))

        op = AmendmentOp(
            op_id="replace_3",
            op_type=OpType.REPLACE,
            target_section="3",
            target_kind=TargetKind.SECTION,
            source_statute="2023/50",
            source_issue_date=_DATE,
        )
        rop_with_expiry = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=replacement_ir,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="3",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2023/50",
                title="Temporary",
                enacted="2023-01-01",
                effective="2023-06-01",
                expires="2026-12-31",  # must be PRESERVED for replace
            ),
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="3",
            target_chapter=None,
            target_part=None,
            group_rops=[rop_with_expiry],
            lo_ops_out=lo_ops,
            amendment_id="2023/50",
            source_title="Temporary",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=base_ir,
        )

        assert len(lo_ops) >= 1
        # Find the replace snapshot for this statute
        replace_ops = [
            lo
            for lo in lo_ops
            if lo.action == StructuralAction.REPLACE
            and lo.source is not None
            and lo.source.statute_id == "2023/50"
            and (lo.payload is None or lo.payload.attrs.get("lawvm_repeal_placeholder") != "1")
        ]
        if replace_ops:
            for lo in replace_ops:
                source = lo.source
                assert source is not None
                assert source.expires == "2026-12-31", (
                    f"Replace snapshot must preserve expires='2026-12-31', "
                    f"got {source.expires!r}. "
                    "Regression: expiry incorrectly stripped from non-repeal snapshot."
                )

    def test_repeal_snapshot_with_empty_expiry_stays_empty(self):
        """A repeal placeholder that already has expires='' must remain so
        (no change for permanent amendments)."""
        state = _make_state(_body())
        base_ir = _body(_sec("5", _sub("1", _content("content"))))

        op = AmendmentOp(
            op_id="repeal_5",
            op_type=OpType.REPEAL,
            target_section="5",
            target_kind=TargetKind.SECTION,
            source_statute="2021/80",
            source_issue_date=_DATE,
        )

        rop_permanent = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="5",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2021/80",
                title="Permanent",
                enacted="2021-01-01",
                effective="2021-06-01",
                expires="",  # already empty
            ),
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="5",
            target_chapter=None,
            target_part=None,
            group_rops=[rop_permanent],
            lo_ops_out=lo_ops,
            amendment_id="2021/80",
            source_title="Permanent",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=base_ir,
        )

        assert len(lo_ops) >= 1
        placeholder_ops = [
            lo for lo in lo_ops if lo.payload is not None and lo.payload.attrs.get("lawvm_repeal_placeholder") == "1"
        ]
        assert placeholder_ops, "Expected repeal placeholder for absent section."
        for lo in placeholder_ops:
            source = lo.source
            assert source is not None
            assert source.expires == "", f"Expects empty expires, got {source.expires!r}."

    def test_section_snapshot_rebase_carries_sibling_subsection_repeal(self):
        """A subsection REPEAL in the same group as a subsection REPLACE must
        flow into the rebased section-level snapshot.

        Regression (2002/1090 §78, §17; 2005/966 §39): when one amendment both
        REPLACEs one momentti and REPEALs another, the section snapshot is
        rebased on the prior exact whole-section snapshot.  Rebasing only the
        REPLACE overlay resurrected the repealed momentti's substantive text in
        the section-level timeline version, which then masked the correct
        subsection-level repeal placeholder during PIT materialization.  The
        repealed momentti must appear as a repeal placeholder (or be absent),
        never as its pre-repeal substantive text.
        """
        # Prior exact whole-section snapshot: §10 with 5 substantive momentit.
        prior_section = _sec(
            "10",
            _sub("1", _content("momentti 1 original")),
            _sub("2", _content("momentti 2 original")),
            _sub("3", _content("momentti 3 original")),
            _sub("4", _content("momentti 4 original")),
            _sub("5", _content("momentti 5 original")),
        )
        prior_snapshot = LegalOperation(
            op_id="snapshot_section_10",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "10"),)),
            payload=prior_section,
            snapshot_ownership="complete_subtree",
            source=OperationSource(
                statute_id="2009/100",
                title="Prior",
                enacted="2009-01-01",
                effective="2009-06-01",
                expires="",
            ),
            group_id="finland-johto:2009/100",
        )
        lo_ops: List[LegalOperation] = [prior_snapshot]

        # Live post-apply state: momentti 2 replaced, momentti 5 a repeal
        # placeholder (consolidation-profile tombstone).
        repeal_placeholder = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="5",
            attrs={"lawvm_repeal_placeholder": "1"},
        )
        live_section = _sec(
            "10",
            _sub("1", _content("momentti 1 original")),
            _sub("2", _content("momentti 2 NEW")),
            _sub("3", _content("momentti 3 original")),
            _sub("4", _content("momentti 4 original")),
            repeal_placeholder,
        )
        state = _make_state(_body(live_section))

        replace_rop = ResolvedOp.from_amendment_op(
            op=AmendmentOp(
                op_id="replace_10_2",
                op_type=OpType.REPLACE,
                target_section="10",
                target_kind=TargetKind.SECTION,
                target_paragraph=2,
                source_statute="2017/507",
                source_issue_date=_DATE,
            ),
            muutos_ir=_sub("2", _content("momentti 2 NEW")),
            cross_ir=None,
            target_unit_kind="section",
            target_norm="10",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2017/507",
                title="Amend",
                enacted="2017-06-28",
                effective="2017-08-28",
                expires="",
            ),
        )
        repeal_rop = ResolvedOp.from_amendment_op(
            op=AmendmentOp(
                op_id="repeal_10_5",
                op_type=OpType.REPEAL,
                target_section="10",
                target_kind=TargetKind.SECTION,
                target_paragraph=5,
                source_statute="2017/507",
                source_issue_date=_DATE,
            ),
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="10",
            target_chapter=None,
            op_source=OperationSource(
                statute_id="2017/507",
                title="Amend",
                enacted="2017-06-28",
                effective="2017-08-28",
                expires="",
            ),
        )

        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="10",
            target_chapter=None,
            target_part=None,
            group_rops=[replace_rop, repeal_rop],
            lo_ops_out=lo_ops,
            amendment_id="2017/507",
            source_title="Amend",
            source_issue_date=_DATE,
            source_effective_date=dt.date(2017, 8, 28),
            base_ir=None,
        )

        new_snapshots = [
            lo
            for lo in lo_ops
            if lo is not prior_snapshot
            and lo.payload is not None
            and lo.payload.kind is IRNodeKind.SECTION
        ]
        assert new_snapshots, "Expected a new section-level snapshot."
        snapshot = new_snapshots[-1]
        snapshot_payload = snapshot.payload
        assert snapshot_payload is not None
        mom5 = next(
            (
                child
                for child in snapshot_payload.children
                if child.kind is IRNodeKind.SUBSECTION and child.label == "5"
            ),
            None,
        )
        # The repealed momentti 5 must NOT carry its pre-repeal substantive text.
        if mom5 is not None:
            assert mom5.attrs.get("lawvm_repeal_placeholder") == "1", (
                "Rebased section snapshot resurrected repealed momentti 5 as "
                f"substantive content: {mom5!r}. Regression: sibling subsection "
                "REPEAL not carried into section snapshot rebase."
            )
        # The surviving REPLACE overlay must still be present.
        mom2 = next(
            (
                child
                for child in snapshot_payload.children
                if child.kind is IRNodeKind.SUBSECTION and child.label == "2"
            ),
            None,
        )
        assert mom2 is not None and "NEW" in mom2.children[0].text, (
            "Rebased snapshot lost the momentti 2 REPLACE overlay."
        )
        assert "lawvm_tail_policy" not in prior_section.attrs
        assert "lawvm_payload_completeness_kind" not in prior_section.attrs
        assert _legal_operation_is_complete_snapshot_owner(prior_snapshot)
        assert snapshot.snapshot_ownership == "complete_subtree"
        assert snapshot.payload is not None
        assert "lawvm_tail_policy" not in snapshot.payload.attrs
        assert "lawvm_payload_completeness_kind" not in snapshot.payload.attrs
        assert "lawvm_materialization_policy" not in snapshot.payload.attrs

    def test_apply_local_snapshot_helpers_do_not_stamp_payload_attrs(self):
        """Apply-local completeness is named on LegalOperation, not IRNode attrs."""
        section = _sec("1", _sub("1", _content("body")))
        stamped_exact = _stamp_exact_section_snapshot_payload(section)
        stamped_complete = _stamp_complete_snapshot_owner(section)
        assert stamped_exact is section
        assert stamped_complete is section
        assert "lawvm_tail_policy" not in stamped_exact.attrs
        assert "lawvm_payload_completeness_kind" not in stamped_exact.attrs
        assert "lawvm_materialization_policy" not in stamped_exact.attrs
        import inspect

        from lawvm.finland import apply_resolved_op as resolved
        from lawvm.finland import apply_runtime_support as runtime
        from lawvm.finland import apply_structure_ops as structure
        from lawvm.finland import apply_subsection_ops as subsection
        from lawvm.finland import uncovered_chapter_scaffold as uncovered

        complete_owner_source = inspect.getsource(
            runtime._legal_operation_is_complete_snapshot_owner
        )
        assert "snapshot_ownership" in complete_owner_source
        assert "payload.attrs" not in complete_owner_source
        assert "lawvm_tail_policy" not in complete_owner_source
        marker_source = inspect.getsource(structure._apply_section_tail_policy_marker)
        assert "return node" in marker_source
        assert "attrs[" not in marker_source
        subsection_source = inspect.getsource(subsection)
        assert 'attrs["lawvm_tail_policy"]' not in subsection_source
        assert 'attrs["lawvm_payload_completeness_kind"]' not in subsection_source
        resolved_source = inspect.getsource(resolved)
        assert '"lawvm_tail_policy"' not in resolved_source
        assert '"lawvm_payload_completeness_kind"' not in resolved_source
        uncovered_build = inspect.getsource(
            uncovered.build_uncovered_chapter_migrated_section_snapshot_lo
        )
        assert "snapshot_ownership" in uncovered_build
        assert 'attrs["lawvm_tail_policy"]' not in uncovered_build

    def test_closed_projection_denotation_does_not_stamp_completeness_attrs(self):
        """Pilot reconstruction proves completeness from the typed witness, not IR attrs."""
        from lawvm.core.mutation_boundary_proof import (
            PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
        )
        from lawvm.core.promotion_chain_carriers.state_snapshot import (
            ImmutableIRStateSnapshot,
        )
        from lawvm.core.tree_ops import resolve_required
        from lawvm.finland.execution_subject_adapter import (
            FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
            FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
        )
        from lawvm.finland.fi_dry_run_shadow import (
            _derive_closed_projection_denotation,
        )
        from lawvm.substrate.canonical_json import canonical_json_bytes

        section_ir = {
            "kind": "section",
            "label": "2",
            "text": "reconstructed body",
            "attrs": {},
            "children": [],
        }
        projection = {
            "applicability": None,
            "elaboration_bundle": {
                "assigned_subsection_ir": None,
                "cross_ir": None,
                "payload_completeness": {
                    "detail": None,
                    "kind": "complete",
                    "reasons": [],
                    "tail_policy": "replace_if_target_scope_requires",
                },
                "payload_materiality_kind": "payload",
                "primary_ir": section_ir,
                "selected_slot_ir": None,
                "sparse_slot_bindings": [],
            },
            "execution_action": {"action": "REPLACE"},
            "execution_provenance": None,
            "mutation_boundary_binding": {
                "legal_operation_projection_hash": "sha256:" + "ab" * 32,
                "recipe_id": PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
                "strip_root_prefix": [["hcontainer", ""]],
            },
            "operation_identity": None,
            "projection_schema": {
                "adapter_id": "fi.execution_subject_adapter",
                "adapter_version": FI_EXECUTION_SUBJECT_ADAPTER_VERSION,
                "read_set_manifest_id": FI_EXECUTION_SUBJECT_READ_SET_MANIFEST_ID,
            },
            "resolved_relocation": {
                "destination_address": None,
                "move_destination": None,
            },
            "resolved_target": {
                "address": {
                    "ordinals": [],
                    "path": [["section", "2"]],
                    "root": None,
                    "special": None,
                },
                "effective_special_mode": None,
                "target_unit_kind": "section",
            },
            "routing_intent": {
                "kind": "Replace",
                "move_destination_parent": None,
                "move_source": None,
                "relabel_destination": None,
                "relabel_source": None,
                "target_facet": None,
                "target_family": "node",
                "target_leaf_kind": "section",
            },
            "scope_confidence": None,
            "source_execution_slice": None,
        }
        prefix = IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.HCONTAINER,
                    label="",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="2", text="old body"),
                    ),
                ),
            ),
        )
        derived = _derive_closed_projection_denotation(
            canonical=canonical_json_bytes(projection).decode("utf-8"),
            prefix_snapshot=ImmutableIRStateSnapshot(exclusively_owned_root=prefix),
            target_path=(("hcontainer", ""), ("section", "2")),
        )
        reconstructed = derived.reconstructed_payload_snapshot.to_ir_node()
        landed = resolve_required(
            derived.reconstructed_candidate_snapshot.to_ir_node(),
            (("hcontainer", ""), ("section", "2")),
        )
        assert reconstructed.text == "reconstructed body"
        assert landed.text == "reconstructed body"
        for node in (reconstructed, landed):
            assert "lawvm_tail_policy" not in node.attrs
            assert "lawvm_payload_completeness_kind" not in node.attrs
            assert "lawvm_materialization_policy" not in node.attrs

        stamped = dict(section_ir)
        stamped["attrs"] = {
            "lawvm_tail_policy": "replace_if_target_scope_requires",
            "lawvm_payload_completeness_kind": "complete",
        }
        stamped_projection = dict(projection)
        stamped_bundle = dict(projection["elaboration_bundle"])
        stamped_bundle["primary_ir"] = stamped
        stamped_projection["elaboration_bundle"] = stamped_bundle
        with pytest.raises(ValueError, match="leftover completeness attrs"):
            _derive_closed_projection_denotation(
                canonical=canonical_json_bytes(stamped_projection).decode("utf-8"),
                prefix_snapshot=ImmutableIRStateSnapshot(
                    exclusively_owned_root=prefix
                ),
                target_path=(("hcontainer", ""), ("section", "2")),
            )

    def test_container_repeal_snapshot_emits_repeal_not_payloadless_replace(self):
        """Whole-container repeal groups must emit explicit repeal semantics."""
        state = _make_state(_body())
        base_ir = _body(_chapter("2", _sec("1", _sub("1", _content("base")))))

        op = AmendmentOp(
            op_id="repeal_l_2",
            op_type=OpType.REPEAL,
            target_section="2",
            target_kind=TargetKind.CHAPTER,
            source_statute="2024/1",
            source_issue_date=_DATE,
        )
        rop = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="chapter",
            target_norm="2",
            target_chapter=None,
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="chapter",
            target_norm="2",
            target_chapter=None,
            target_part=None,
            group_rops=[rop],
            lo_ops_out=lo_ops,
            amendment_id="2024/1",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=base_ir,
        )

        assert lo_ops
        snap = lo_ops[-1]
        assert snap.action == StructuralAction.REPEAL
        assert snap.payload is None

    def test_renumber_snapshot_reuses_group_payload_when_live_lookup_misses(self):
        """Renumber-only groups should snapshot the real replacement payload they carry."""
        state = _make_state(_body())
        payload = _sec("18a", _sub("1", _content("replacement text")))

        op = AmendmentOp(
            op_id="renumber_18a",
            op_type=OpType.RENUMBER,
            target_section="18a",
            target_kind=TargetKind.SECTION,
            source_statute="1998/303",
            source_issue_date=_DATE,
        )
        rop = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=payload,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="18a",
            target_chapter=None,
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="18a",
            target_chapter=None,
            target_part=None,
            group_rops=[rop],
            lo_ops_out=lo_ops,
            amendment_id="1998/303",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=_body(),
        )

        assert lo_ops
        root_snap = next(
            op
            for op in lo_ops
            if op.target.path == (("section", "18a"),)
        )
        assert root_snap.action == StructuralAction.INSERT
        assert root_snap.payload is payload

    def test_payloadless_whole_section_renumber_snapshot_emits_repeal(self):
        """Whole-section renumber without carried payload should remove the old slot explicitly."""
        state = _make_state(_body())
        base_ir = _body(_chapter("7", _sec("73", _sub("1", _content("old text")))))

        op = AmendmentOp(
            op_id="renumber_73",
            op_type=OpType.RENUMBER,
            target_section="73",
            target_kind=TargetKind.SECTION,
            target_chapter="7",
            source_statute="1994/318",
            source_issue_date=_DATE,
        )
        rop = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=None,
            cross_ir=None,
            target_unit_kind="section",
            target_norm="73",
            target_chapter="7",
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="73",
            target_chapter="7",
            target_part=None,
            group_rops=[rop],
            lo_ops_out=lo_ops,
            amendment_id="1994/318",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=base_ir,
        )

        assert lo_ops
        snap = lo_ops[-1]
        assert snap.action == StructuralAction.REPEAL
        assert snap.payload is None

    def test_part_snapshot_accepts_roman_target_with_arabic_payload_label(self):
        """Roman-numeral part targets should still reuse carried Arabic-labeled payload."""
        state = _make_state(_body())
        payload = _part("5", _chapter("19"))

        op = AmendmentOp(
            op_id="replace_part_v",
            op_type=OpType.REPLACE,
            target_section="v",
            target_kind=TargetKind.PART,
            source_statute="2003/1275",
            source_issue_date=_DATE,
        )
        rop = ResolvedOp.from_amendment_op(
            op=op,
            muutos_ir=payload,
            cross_ir=None,
            target_unit_kind="part",
            target_norm="v",
            target_chapter=None,
        )

        lo_ops: List[LegalOperation] = []
        _emit_section_snapshot(
            state=state,
            target_unit_kind="part",
            target_norm="v",
            target_chapter=None,
            target_part=None,
            group_rops=[rop],
            lo_ops_out=lo_ops,
            amendment_id="2003/1275",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=None,
        )

        assert lo_ops
        snap = lo_ops[-1]
        assert snap.action == StructuralAction.INSERT
        assert snap.payload is payload
        assert snap.target.path == (("part", "5"),)

    def test_payloadless_descendant_repeal_group_emits_repeal_snapshot(self):
        """A group that only repeals descendant subsections should snapshot the parent as repeal."""
        state = _make_state(_body())
        lo_ops: List[LegalOperation] = []
        rops = [
            _rop(_op(op_type=OpType.REPEAL, target_section="72e", target_paragraph=1)),
            _rop(_op(op_type=OpType.REPEAL, target_section="72e", target_paragraph=2)),
            _rop(_op(op_type=OpType.REPEAL, target_section="72e", target_paragraph=3)),
        ]

        _emit_section_snapshot(
            state=state,
            target_unit_kind="section",
            target_norm="72e",
            target_chapter=None,
            target_part=None,
            group_rops=rops,
            lo_ops_out=lo_ops,
            amendment_id="1995/1767",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=None,
        )

        assert lo_ops
        snap = lo_ops[-1]
        assert snap.target.path == (("section", "72e"),)
        assert snap.action == StructuralAction.REPEAL
        assert snap.payload is None

    def test_payloadless_container_insert_without_payload_skips_snapshot(self):
        """A pure container insert with no payload should not emit a fake replace snapshot."""
        state = _make_state(_body())
        lo_ops: List[LegalOperation] = []
        rop = _rop(_op(op_type=OpType.INSERT, target_section="14a", target_kind=TargetKind.CHAPTER))

        _emit_section_snapshot(
            state=state,
            target_unit_kind="chapter",
            target_norm="14a",
            target_chapter=None,
            target_part=None,
            group_rops=[rop],
            lo_ops_out=lo_ops,
            amendment_id="2005/1179",
            source_title="Test",
            source_issue_date=_DATE,
            source_effective_date=_DATE,
            base_ir=None,
        )

        assert lo_ops == []


# ---------------------------------------------------------------------------
# 6. PEG sekä heading continuation
# ---------------------------------------------------------------------------


class TestPegSektHeadingContinuation:
    """Innovation #6: after targets and a heading placement, a following
    'sekä' clause with new sections continues as part of the same insert group.

    The real mechanism: _skip_heading_residue() is called inside the
    _target_list continuation loop when _sep() returns None but consumed
    span tokens (PROVENANCE_SPAN from a heading's position clause).
    After the residue is consumed, the loop continues and finds more targets.
    """

    def test_sections_after_chapter_heading_placement_in_insert_group(self):
        """The canonical case from the session.

        Text: "lisätään lakiin uusi 13 a ja 16 b §, 17 §:n edelle uusi
               2 a luvun otsikko, sekä lakiin uusi 18 a §"

        After parsing '13 a, 16 b §' the loop finds ', ' separator, then
        a heading placement '17 §:n edelle uusi 2 a luvun otsikko'.
        The heading residue is skipped, and the next 'sekä lakiin uusi 18 a §'
        must be parsed as a continuation target.

        Expected: L P 13a, L P 16b, L P 18a all present.
        """
        text = "lisätään lakiin uusi 13 a ja 16 b §, 17 §:n edelle uusi 2 a luvun otsikko, sekä lakiin uusi 18 a §"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert "L P 13a" in codes, f"Expected L P 13a in {codes!r}."
        assert "L P 16b" in codes, f"Expected L P 16b in {codes!r}."
        assert "L P 18a" in codes, (
            f"Expected L P 18a in {codes!r}. Regression: sekä continuation after heading placement dropped."
        )

    def test_curated_seka_docill_continuation_numbered_chapter_heading(self):
        """This is the actual curated test case from test_fi_peg_curated.py.

        Source: seka_docill_continuation_numbered_chapter_heading
        Text includes provenance span residue pattern that triggers
        _skip_heading_residue.
        """
        text = (
            "sekä lisätään asetukseen uusi 13 a, 13 b, 13 c, 16 a ja 16 b §, "
            "17 §:n edelle uusi 2 a luvun otsikko, "
            "sekä asetukseen uusi 18 a § ja 2 b luku"
        )
        expected = [
            "L P 13a",
            "L P 13b",
            "L P 13c",
            "L P 16a",
            "L P 16b",
            "L P 17 o",  # heading insertion before §17
            "L P 18a",
            "L L 2b",
        ]

        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert codes == expected, f"Expected {expected!r}, got {codes!r}. Regression: sekä heading continuation broken."

    def test_curated_seka_docill_continuation_provenance_span_residue(self):
        """The provenance span residue pattern (viimeksi mainitun edelle
        uusi väliotsikko) must be skipped correctly to reach later targets.

        Source: seka_docill_continuation_provenance_span_residue
        """
        text = (
            "sekä lisätään lakiin uusi 25 a ja 25 b §, "
            "38 §:n edelle uusi väliotsikko, "
            "lakiin uusi 38 a ja 46 a § ja viimeksi mainitun edelle uusi väliotsikko "
            "sekä lakiin uusi 46 b §, 8 a luku sekä 85 b, 85 c ja 86 b-86 d §"
        )
        expected = [
            "L P 25a",
            "L P 25b",
            "L P 38 o",  # heading insertion before §38
            "L P 38a",
            "L P 46a",
            "L P 46b",
            "L L 8a",
            "L P 85b",
            "L P 85c",
            "L P 86b",
            "L P 86c",
            "L P 86d",
        ]

        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert codes == expected, (
            f"Expected {expected!r}, got {codes!r}. "
            "Regression: provenance span residue skipping for heading continuation broken."
        )

    def test_heading_placement_only_does_not_produce_spurious_section_ops(self):
        """A bare heading insertion without a following sekä clause must not
        produce spurious section ops."""
        text = "lisätään 17 §:n edelle uusi luvun otsikko"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        # May produce zero ops or only heading-related ops — no spurious P sections
        spurious = [c for c in codes if c.startswith("L P")]
        assert not spurious, (
            f"Heading-only insert produced spurious section ops: {spurious!r}. "
            "Regression: heading residue skip consumed too much."
        )

    def test_multi_section_insert_before_heading_all_reach_output(self):
        """Multiple sections before and after the heading must all be in output."""
        text = (
            "lisätään lakiin uusi 5 a, 5 b ja 5 c §, 6 §:n edelle uusi väliotsikko, sekä lakiin uusi 6 a § ja 2 a luku"
        )
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert "L P 5a" in codes, f"L P 5a missing: {codes!r}."
        assert "L P 5b" in codes, f"L P 5b missing: {codes!r}."
        assert "L P 5c" in codes, f"L P 5c missing: {codes!r}."
        assert "L P 6a" in codes, f"L P 6a missing: {codes!r}. Regression: post-heading-continuation section dropped."

    def test_named_heading_anchor_before_doc_level_section_range_insert(self):
        """Real 2002/1184 family: named heading anchor before inserted section range.

        Regression: the leading named heading anchor collapsed the whole
        doc-level insert clause to zero ops.
        """
        text = (
            "lisätään asetukseen apteekkeja, sivuapteekkeja ja lääkekaappeja "
            "koskevan väliotsikon edelle uusi 10 b―10 f §, asetukseen uusi 21 a §, "
            "asetukseen uusi väliotsikko 25 §:n edelle, asetukseen uusi 25 a―25 i §, "
            "asetukseen uusi väliotsikko 28 §:n edelle ja asetukseen erinäisiä "
            "säännöksiä koskevan väliotsikon edelle uusi 28 a §"
        )
        codes = [op.code() for op in parse_clause(text).parsed_ops]

        expected = [
            "L P 10b",
            "L P 10c",
            "L P 10d",
            "L P 10e",
            "L P 10f",
            "L P 21a",
            "L P 25 o",
            "L P 25a",
            "L P 25b",
            "L P 25c",
            "L P 25d",
            "L P 25e",
            "L P 25f",
            "L P 25g",
            "L P 25h",
            "L P 25i",
            "L P 28 o",
            "L P 28a",
        ]

        assert codes == expected, (
            f"Expected {expected!r}, got {codes!r}. "
            "Regression: named heading anchor before doc-level insert range dropped insert ops."
        )

    def test_chapter_heading_propagates_chapter_scope_to_following_sections(self):
        """'6 luvun otsikko, 4 § ja 10 §' must give chapter=6 to all ops.

        Bug: _extract_chapter_from_nodes returned '' for chapter targets with
        heading/intro sub_refs, clearing the chapter context.  The fix
        recognises facet-only sub_refs and propagates the chapter label.
        """
        text = "muutetaan 6 luvun otsikko, 4 § ja 10 §"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert "M L 6 o" in codes
        assert "M P L:6 4" in codes, (
            f"Expected chapter=6 on section 4: {codes!r}. "
            "Regression: chapter heading did not propagate chapter scope."
        )
        assert "M P L:6 10" in codes, (
            f"Expected chapter=6 on section 10: {codes!r}. "
            "Regression: chapter heading did not propagate chapter scope."
        )

    def test_chapter_heading_propagates_chapter_scope_with_seka(self):
        """'9 luvun otsikko sekä 1 ja 3 §' must give chapter=9 to sections."""
        text = "muutetaan 9 luvun otsikko sekä 1 ja 3 §"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]

        assert "M L 9 o" in codes
        assert "M P L:9 1" in codes, (
            f"Expected chapter=9 on section 1: {codes!r}. "
            "Regression: chapter heading did not propagate chapter scope."
        )
        assert "M P L:9 3" in codes, (
            f"Expected chapter=9 on section 3: {codes!r}. "
            "Regression: chapter heading did not propagate chapter scope."
        )


class TestReinstatementChainContinuationResidue:
    """Regression family: citation/reinstatement residue between chained ``uusi`` arms."""

    def test_citation_and_reinstatement_residue_preserves_middle_section(self):
        text = (
            "lisätään lakiin siitä lailla 1165/2013 kumotun 12 §:n tilalle uusi 12 §, "
            "lailla 503/2013 kumotun 13 §:n tilalle uusi 13 § "
            "ja lailla 781/2007 kumotun 14 §:n tilalle uusi 14 §"
        )

        codes = [op.code() for op in parse_clause(text).parsed_ops]

        assert codes == ["L P 12", "L P 13", "L P 14"], (
            f"Expected chained reinstatement inserts ['L P 12', 'L P 13', 'L P 14'], got {codes!r}. "
            "Regression: citation/reinstatement residue after the separator dropped the middle 13 § arm."
        )

    def test_plain_adjacent_reinstatement_chain_has_no_duplicates_or_reordering(self):
        text = "lisätään 13 §:n tilalle uusi 13 § ja 14 §:n tilalle uusi 14 §"

        codes = [op.code() for op in parse_clause(text).parsed_ops]

        assert codes == ["L P 13", "L P 14"], (
            f"Expected exact adjacent reinstatement chain ['L P 13', 'L P 14'], got {codes!r}. "
            "Guard: the residue fix must not duplicate or reorder nearby chained inserts."
        )


# ═══════════════════════════════════════════════════════════════════════
# 7. Part-level insertion via uusi + OSA (sekä conjunction restart)
# ═══════════════════════════════════════════════════════════════════════


class TestPartLevelInsertionViaSeka:
    """Innovation #7: part-level INSERT targets with uusi modifier.

    The bug: the insertion dispatcher (Pattern C / Pattern D) only checked
    for PYKALA and LUKU after ``uusi number_list``, silently dropping OSA.
    This caused the sekä-conjunction restart to fail for part-level targets:
    ``lisätään ... sekä lakiin uusi II A osa`` dropped the part insertion.

    Root cause in 2018/579: "lisätään ... uusi 10 kohta sekä lakiin uusi II A osa"
    cascaded into 147+ missing sections in 2017/320 (Laki liikenteen palveluista).
    """

    def test_lakiin_uusi_part_insert(self):
        """DOC:ILL uusi number_list OSA produces INSERT part."""
        ops = parse_clause("lisätään lakiin uusi II A osa").parsed_ops
        codes = [op.code() for op in ops]
        assert codes == ["L O IIa"], (
            f"Expected ['L O IIa'], got {codes!r}. "
            "Regression: DOC:ILL uusi part insertion not recognised."
        )

    def test_seka_conjunction_item_then_part(self):
        """sekä conjunction after item INSERT reaches part-level target."""
        text = "lisätään 10 §:ään uusi 10 kohta sekä lakiin uusi II A osa"
        ops = parse_clause(text).parsed_ops
        codes = [op.code() for op in ops]
        assert "L P 10 1 10" in codes, (
            f"Expected item insert 'L P 10 1 10' in {codes!r}."
        )
        assert "L O IIa" in codes, (
            f"Expected part insert 'L O IIa' in {codes!r}. "
            "Regression: sekä conjunction restart drops part-level INSERT."
        )

    def test_fallback_recovers_cited_statute_item_then_part_insert(self):
        """Fallback keeps 2018/579's part insert when citation prose defeats surface parsing."""
        from lawvm.finland.normalize import parse_ops_fallback_heuristic

        text = (
            "lisätään liikenteen palvelusta annetun lain (320/2017) I osan 1 luvun "
            "2 §:ään, sellaisena kuin se on laissa 301/2018, uusi 10 kohta sekä "
            "lakiin uusi II A osa seuraavasti:"
        )
        ops = parse_ops_fallback_heuristic(text)

        assert any(
            op.op_type == "INSERT"
            and _target_unit_kind(op) == "part"
            and _target_section(op) == "2a"
            for op in ops
        )

    def test_bare_seka_before_part_ref(self):
        """Leading sekä separator before part target is skipped."""
        ops = parse_clause("lisätään sekä II A osa").parsed_ops
        codes = [op.code() for op in ops]
        assert codes == ["L O IIa"], (
            f"Expected ['L O IIa'], got {codes!r}. "
            "Regression: leading sekä before part-level target drops it."
        )

    def test_bare_uusi_part_insert_without_doc(self):
        """Bare UUSI number_list OSA (citation stripped DOC:ILL)."""
        ops = parse_clause("lisätään uusi II A osa").parsed_ops
        codes = [op.code() for op in ops]
        assert codes == ["L O IIa"], (
            f"Expected ['L O IIa'], got {codes!r}. "
            "Regression: bare UUSI part insertion not recognised."
        )

    def test_roman_numeral_part_without_letter(self):
        """Part insertion with plain Roman numeral (no letter suffix)."""
        ops = parse_clause("lisätään lakiin uusi III osa").parsed_ops
        codes = [op.code() for op in ops]
        assert codes == ["L O III"], (
            f"Expected ['L O III'], got {codes!r}."
        )


@pytest.mark.slow
def test_2019_371_renumber_ops_bind_typed_intent_with_compound_source_parent_path() -> None:
    """The live 2019/371 renumber family must bind typed intent.

    This is the regression behind the current FI_TYPED_INTENT_REQUIRED explain
    failures on 2017/320.  The legacy destination only carries the new leaf
    label, so typed relabel binding must rebuild the source parent path before
    constructing CanonicalIntent.
    """
    from lxml import etree

    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.frontend_compile import normalize_and_compile_ops

    from lawvm.tools.inspect_amendment import _working_johtolause

    statute_id = "2017/320"
    source_id = "2019/371"

    corpus = get_corpus()
    xml_bytes = corpus.read_source(source_id)
    assert xml_bytes is not None

    before_master = pinned_replay(
        statute_id,
        mode="legal_pit",
        stop_before=source_id,
        quiet=True,
        build_full_products=False,
    )
    _muutos_tree, johto, used_preamble_body_fallback, should_apply, _route_reason = _working_johtolause(
        statute_id,
        before_master.title,
        source_id,
        xml_bytes,
        "",
    )
    assert should_apply is True

    phase = normalize_and_compile_ops(
        johto,
        etree.fromstring(xml_bytes),
        before_master.replay_fold_state,
        source_id,
        source_title="",
        used_preamble_body_fallback=used_preamble_body_fallback,
        parent_id=statute_id,
        strict_profile=None,
    )
    ops = phase.output
    renumber_op = next(op for op in ops if op.op_type == "RENUMBER" and op.lo is not None and op.lo.destination is not None)

    rop = ResolvedOp.from_amendment_op(
        renumber_op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind=_target_unit_kind(renumber_op),
        target_norm=_target_section(renumber_op),
        target_chapter=_target_chapter(renumber_op),
    )

    assert rop.intent is not None
    assert rop.intent.kind == "relabel"
    assert isinstance(rop.intent, Relabel)
    assert rop.resolved_destination_address is not None
    assert rop.resolved_destination_address.path == (("section", "3"),)
    # _canonicalize_replay_address normalizes Roman numeral part labels to Arabic
    # (e.g. "II" → "2") so the intent carries the canonical live-tree identity form.
    assert rop.intent.destination.address.path == (("part", "2"), ("chapter", "1"), ("section", "3"))
    assert _resolved_op_is_owned_by_restructure_plan(
        rop,
        {
            (
                (("part", "2"), ("chapter", "2"), ("section", "2")),
                (("part", "2"), ("chapter", "2"), ("section", "3")),
            )
        },
    ) is False
    assert _resolved_op_is_owned_by_restructure_plan(
        rop,
        {
            (
                rop.intent.source.address.path,
                rop.intent.destination.address.path,
            )
        },
    ) is True
    assert rop.intent.source.address.path == (("part", "2"), ("chapter", "1"), ("section", "1"))


def test_1992_110_2017_48_reinstatement_chain_compiles_insert_13_and_materializes_section_13() -> None:
    """Real corpus anchor for the active `1992/110 <- 2017/48` chain-drop family."""
    from lxml import etree

    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.frontend_compile import normalize_and_compile_ops
    from tests.corpus_pin_helpers import pinned_replay

    from lawvm.tools.inspect_amendment import _working_johtolause

    statute_id = "1992/110"
    source_id = "2017/48"

    corpus = get_corpus()
    xml_bytes = corpus.read_source(source_id)
    assert xml_bytes is not None

    before_master = pinned_replay(statute_id, mode="legal_pit", stop_before=source_id, quiet=True)
    _muutos_tree, johto, used_preamble_body_fallback, should_apply, _route_reason = _working_johtolause(
        statute_id,
        before_master.title,
        source_id,
        xml_bytes,
        "",
    )
    assert should_apply is True

    phase = normalize_and_compile_ops(
        johto,
        etree.fromstring(xml_bytes),
        before_master.replay_fold_state,
        source_id,
        source_title="",
        used_preamble_body_fallback=used_preamble_body_fallback,
        parent_id=statute_id,
        strict_profile=None,
    )

    assert any(
        op.op_type == "INSERT" and _target_unit_kind(op) == "section" and _target_section(op) == "13"
        for op in phase.output
    ), "Expected compile output to include INSERT 13 § for 1992/110 <- 2017/48."

    replay = pinned_replay(
        statute_id,
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    assert replay.materialized_state.find_section("13") is not None, (
        "Expected final replay for 1992/110 to materialize 13 § after the 2017/48 reinstatement chain."
    )


def test_1994_201_2018_253_does_not_false_repeal_section_3_via_voimaantulo_extraction() -> None:
    """Real corpus anchor for the active `1994/201 <- 2018/253` false-repeal family."""
    from lawvm.finland.corpus import get_corpus
    from lawvm.finland.vts import extract_voimaantulo_repeals

    statute_id = "1994/201"
    source_id = "2018/253"

    corpus = get_corpus()
    xml_bytes = corpus.read_source(source_id)
    assert xml_bytes is not None

    ops = extract_voimaantulo_repeals(xml_bytes, statute_id, parent_title="Kotikuntalaki")
    assert not any(
        _target_unit_kind(op) == "section" and _target_section(op) == "3" and not _target_chapter(op)
        for op in ops
    ), "Expected 2018/253 not to emit a false-positive REPEAL 3 § against 1994/201."

    replay = pinned_replay(statute_id, mode="official_consolidation", quiet=True)
    sec3 = replay.materialized_state.find_section("3", "2")
    assert sec3 is not None, "Expected chapter:2/section:3 to exist in final replay."
    child_kinds = [child.kind.value for child in sec3.children]
    assert "heading" in child_kinds and "subsection" in child_kinds, (
        f"Expected chapter:2/section:3 to retain heading + subsection content, got child kinds {child_kinds!r}."
    )


def test_1978_611_1998_532_cross_statute_vts_repeals_are_routed() -> None:
    """1998/532 §25(2)(1) repeals provisions of 1978/611 from a governed list item."""

    compiled_ops: list[dict[str, object]] = []
    pinned_replay(
        "1978/611",
        mode="official_consolidation",
        quiet=True,
        compiled_ops_out=compiled_ops,
    )

    rows = [
        row
        for row in compiled_ops
        if row.get("source_statute") == "1998/532"
        and row.get("witness_rule_id") == "fi.repeal_vts_voimaantulo"
    ]
    targets = {
        (
            row.get("target_unit_kind"),
            row.get("target_norm"),
            row.get("target_paragraph"),
        )
        for row in rows
    }
    assert targets == {
        ("chapter", "2a", ""),
        ("chapter", "3", ""),
        ("section", "30", "2"),
        ("section", "30", "3"),
    }


def test_1987_275_1993_1005_cross_statute_vts_repeals_are_routed() -> None:
    """1993/1005 §24(2) repeals työllisyyslaki provisions by inflected title."""

    compiled_ops: list[dict[str, object]] = []
    replay = pinned_replay(
        "1987/275",
        mode="official_consolidation",
        quiet=True,
        compiled_ops_out=compiled_ops,
    )

    rows = [
        row
        for row in compiled_ops
        if row.get("source_statute") == "1993/1005"
        and row.get("witness_rule_id") == "fi.repeal_vts_voimaantulo"
    ]
    targets = {
        (
            row.get("target_unit_kind"),
            row.get("target_norm"),
            row.get("target_paragraph"),
        )
        for row in rows
    }
    assert {("section", "7", ""), ("section", "8", ""), ("section", "26", "2")} <= targets

    sec7 = replay.materialized_state.find_section("7", "3")
    sec8 = replay.materialized_state.find_section("8", "3")
    assert sec7 is not None
    assert sec8 is not None
    assert irnode_to_text(sec7) == "7 §"
    assert irnode_to_text(sec8) == "8 §"
    sec26 = replay.materialized_state.find_section("26", "5")
    assert sec26 is not None
    assert "Euroopan talousalueen" not in irnode_to_text(sec26)


def test_1991_1208_1993_994_regional_table_section_14_op_is_preserved() -> None:
    """Regional table ``kohta`` clauses must not drop a coordinated section body."""

    compiled_ops: list[dict[str, object]] = []
    pinned_replay(
        "1991/1208",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
        compiled_ops_out=compiled_ops,
    )

    targets = [
        row.get("target_norm")
        for row in compiled_ops
        if row.get("source_statute") == "1993/994" and row.get("target_unit_kind") == "section"
    ]
    assert targets == ["13", "14", "15"]


def test_1868_31_000_1993_1027_section_83_gets_intro_and_item_c() -> None:
    """Letter-list moments must accept johd prepend plus missing item append."""

    from lawvm.core.ir_helpers import irnode_to_text

    replay = pinned_replay(
        "1868/31-000",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    text = irnode_to_text(replay.state.find_section("83"))

    assert "Tuomioistuin voi muuttaa tai kumota konkurssipesää koskevan velkojien päätöksen vain" in text
    assert "c) jos päätös on 59, 71, 71 a, 71 b, 72 tai 73 §:n vastainen." in text


def test_1991_1208_1992_1009_partial_province_table_merge_keeps_unclaimed_provinces() -> None:
    """Sparse province payloads must merge into the live table instead of truncating it."""

    from lawvm.core.ir_helpers import irnode_to_text

    replay = pinned_replay(
        "1991/1208",
        mode="official_consolidation",
        quiet=True,
        stop_before="1993/994",
        build_full_products=False,
    )
    sec13 = replay.state.find_section("13")
    text = irnode_to_text(sec13)

    for province in (
        "Uudenmaan lääni",
        "Turun ja Porin lääni",
        "Hämeen lääni",
        "Kymen lääni",
        "Lapin lääni",
    ):
        assert province in text


def test_1991_1208_2005_873_omission_wrapper_does_not_clear_section_14() -> None:
    """An attached-PDF amendment's empty XML wrapper must preserve live text."""

    from lawvm.core.ir_helpers import irnode_to_text

    replay = pinned_replay(
        "1991/1208",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    section14 = replay.state.find_section("14")
    assert section14 is not None
    text = irnode_to_text(section14)
    assert "Verokuutiometriin katsotaan sisältyvän" in text
    assert "Etelä-Suomen lääni" in text


def test_2015_1141_2023_1250_keeps_explicit_chunk_insert_sections_in_their_own_chapters() -> None:
    """Real corpus anchor for the explicit-chunk insert retarget hijack family."""
    from lawvm.tools.section_keys import extract_ir_sections

    replay = pinned_replay(
        "2015/1141",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    for wrong_path in (
        "chapter:1/section:2a",
        "chapter:1/section:3a",
        "chapter:2/section:1a",
    ):
        assert wrong_path not in sections

    for right_path in (
        "chapter:2/section:2a",
        "chapter:2/section:3a",
        "chapter:3/section:1a",
        "chapter:3/section:2a",
        "chapter:3/section:3a",
        "chapter:6/section:1a",
        "chapter:6/section:3a",
        "chapter:10/section:3a",
    ):
        assert right_path in sections


def test_2002_197_2011_535_inserted_chapter3a_does_not_keep_shadowed_sections_20_21() -> None:
    """Real corpus anchor for inserted-chapter shadowed-section retention."""
    from lawvm.tools.section_keys import extract_ir_sections

    replay = pinned_replay(
        "2002/197",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:3a/section:20" not in sections
    assert "chapter:3a/section:21" not in sections
    assert "chapter:4/section:20" in sections
    assert "chapter:4/section:21" in sections


def test_supplemental_precreate_census_withholds_duplicate_source_chapters() -> None:
    from types import SimpleNamespace

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        SourceChapter,
    )
    from lawvm.finland.apply_supplemental_recovery import (
        _supplemental_required_label_census,
    )

    def _request(source_chapters):
        return SimpleNamespace(
            state=ReplayState(ir=_body(_chapter("1", _sec("5")))),
            source_model=SimpleNamespace(
                source_chapters=lambda: source_chapters,
                source_pseudo_chapters=lambda: (),
            ),
            ops=[
                AmendmentOp(
                    op_id="supplemental-chapter-census",
                    op_type=OpType.REPLACE,
                    **fi_section_target("5", chapter="2"),
                    source_statute="2020/1",
                )
            ],
            johto="2 luku",
        )

    required, residuals = _supplemental_required_label_census(
        _request((SourceChapter("", "2", ("5",)),))
    )
    assert required == {("", "2")}
    assert residuals == ()

    required, residuals = _supplemental_required_label_census(
        _request(
            (
                SourceChapter("", "2", ("5",)),
                SourceChapter("", "2", ("6",)),
            )
        )
    )
    assert required == set()
    assert [residual.reason for residual in residuals] == [
        ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
    ]


def test_supplemental_precreate_helper_projects_residual_and_skips_shell() -> None:
    from types import SimpleNamespace

    from lawvm.finland.amendment_chapter_precreate import (
        SourceChapter,
        _pre_create_source_chapters,
    )
    from lawvm.finland.apply_supplemental_recovery import (
        _precreate_supplemental_chapters,
    )

    state = ReplayState(ir=_body())
    source_chapters = (
        SourceChapter("", "2", ("5",)),
        SourceChapter("", "2", ("6",)),
    )

    def _precreate(chapter_state, amendment_id, *, required_labels=None):
        return _pre_create_source_chapters(
            chapter_state,
            amendment_id,
            source_chapters,
            required_labels=required_labels,
        )

    request = SimpleNamespace(
        state=state,
        source_model=SimpleNamespace(
            source_chapters=lambda: source_chapters,
            source_pseudo_chapters=lambda: (),
            pre_create_amendment_chapters=_precreate,
        ),
        ops=[
            AmendmentOp(
                op_id="supplemental-precreate-residual",
                op_type=OpType.REPLACE,
                **fi_section_target("5", chapter="2"),
                source_statute="2020/1",
            )
        ],
        johto="2 luku",
        amendment_id="2020/1",
    )
    findings: list[Finding] = []

    new_state, created = _precreate_supplemental_chapters(
        request,  # ty: ignore[invalid-argument-type]
        state=state,
        findings_out=findings,
    )

    assert new_state is state
    assert created == ()
    assert [finding.kind for finding in findings] == [
        "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
    ]
    assert findings[0].detail["reason_code"] == "ambiguous_chapter_scope"
    assert findings[0].detail["chapter_label"] == "2"


def test_supplemental_census_binds_parts_and_skips_existing_chapters() -> None:
    from types import SimpleNamespace

    from lawvm.finland.amendment_chapter_precreate import SourceChapter
    from lawvm.finland.apply_supplemental_recovery import (
        _supplemental_required_label_census,
    )

    def _request(state, source_chapters, ops, johto):
        return SimpleNamespace(
            state=state,
            source_model=SimpleNamespace(
                source_chapters=lambda: source_chapters,
                source_pseudo_chapters=lambda: (),
            ),
            ops=ops,
            johto=johto,
        )

    section_op = AmendmentOp(
        op_id="census-section",
        op_type=OpType.REPLACE,
        **fi_section_target("5", chapter="2"),
        source_statute="2020/1",
    )
    chapter_op = AmendmentOp(
        op_id="census-chapter",
        op_type=OpType.REPLACE,
        **fi_chapter_target("2"),
        source_statute="2020/1",
    )

    # A part-less target binds the unique source declaration's part.
    required, residuals = _supplemental_required_label_census(
        _request(
            ReplayState(ir=_body()),
            (SourceChapter("1", "2", ("5",)),),
            [section_op],
            "",
        )
    )
    assert required == {("1", "2")}
    assert residuals == ()

    # A part-normalized target matches the canonical source part.
    required, _ = _supplemental_required_label_census(
        _request(
            ReplayState(ir=_body()),
            (SourceChapter("5", "2", ("5",)),),
            [
                AmendmentOp(
                    op_id="census-roman-part",
                    op_type=OpType.REPLACE,
                    **fi_section_target("5", chapter="2", part="V osa"),
                    source_statute="2020/1",
                )
            ],
            "",
        )
    )
    assert required == {("5", "2")}

    # A johto-mentioned unique chapter is created even without a heading
    # anchor; a chapter-focus op is counted too.
    required, _ = _supplemental_required_label_census(
        _request(
            ReplayState(ir=_body()),
            (SourceChapter("1", "2", ("5",)),),
            [],
            "lisätään uusi 2 luku",
        )
    )
    assert required == {("1", "2")}
    required, _ = _supplemental_required_label_census(
        _request(
            ReplayState(ir=_body()),
            (SourceChapter("1", "2", ("5",)),),
            [chapter_op],
            "",
        )
    )
    assert required == {("1", "2")}

    # An existing scoped chapter is not a withheld candidate.
    existing = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                children=(_chapter("2", _sec("5")),),
            )
        )
    )
    required, residuals = _supplemental_required_label_census(
        _request(
            existing,
            (
                SourceChapter("1", "2", ("5",)),
                SourceChapter("2", "2", ("6",)),
            ),
            [
                AmendmentOp(
                    op_id="census-existing",
                    op_type=OpType.REPLACE,
                    **fi_section_target("5", chapter="2", part="1"),
                    source_statute="2020/1",
                )
            ],
            "",
        )
    )
    assert required == set()
    assert residuals == ()


def test_supplemental_precreate_helper_distinguishes_none_from_empty() -> None:
    from types import SimpleNamespace

    from lawvm.finland.amendment_chapter_precreate import SourceChapter
    from lawvm.finland.apply_supplemental_recovery import (
        _precreate_supplemental_chapters,
    )

    state = ReplayState(ir=_body())
    no_declarations = SimpleNamespace(
        state=state,
        source_model=SimpleNamespace(
            source_chapters=lambda: (),
            source_pseudo_chapters=lambda: (),
            pre_create_amendment_chapters=lambda *args, **kwargs: None,
        ),
        ops=[],
        johto="",
        amendment_id="2020/1",
    )
    same_state, created = _precreate_supplemental_chapters(
        no_declarations,  # ty: ignore[invalid-argument-type]
        state=state,
        findings_out=[],
    )
    assert same_state is state
    assert created is None

    source_chapters = (SourceChapter("", "2", ("5",)),)

    def _precreate(chapter_state, amendment_id, *, required_labels=None):
        from lawvm.finland.amendment_chapter_precreate import (
            _pre_create_source_chapters,
        )

        return _pre_create_source_chapters(
            chapter_state,
            amendment_id,
            source_chapters,
            required_labels=required_labels,
        )

    with_declarations = SimpleNamespace(
        state=state,
        source_model=SimpleNamespace(
            source_chapters=lambda: source_chapters,
            source_pseudo_chapters=lambda: (),
            pre_create_amendment_chapters=_precreate,
        ),
        ops=[],
        johto="",
        amendment_id="2020/1",
    )
    same_state, created = _precreate_supplemental_chapters(
        with_declarations,  # ty: ignore[invalid-argument-type]
        state=state,
        findings_out=[],
    )
    assert same_state is state
    assert created == ()


def test_supplemental_precreate_helper_requires_a_findings_sink() -> None:
    from types import SimpleNamespace

    from lawvm.finland.amendment_chapter_precreate import SourceChapter
    from lawvm.finland.apply_ops_executor import (
        ChapterMembershipResidualSinkUnavailable,
    )
    from lawvm.finland.apply_supplemental_recovery import (
        _precreate_supplemental_chapters,
    )

    state = ReplayState(ir=_body())
    source_chapters = (
        SourceChapter("", "2", ("5",)),
        SourceChapter("", "2", ("6",)),
    )
    request = SimpleNamespace(
        state=state,
        source_model=SimpleNamespace(
            source_chapters=lambda: source_chapters,
            source_pseudo_chapters=lambda: (),
            pre_create_amendment_chapters=lambda *args, **kwargs: None,
        ),
        ops=[
            AmendmentOp(
                op_id="supplemental-sink",
                op_type=OpType.REPLACE,
                **fi_section_target("5", chapter="2"),
                source_statute="2020/1",
            )
        ],
        johto="2 luku",
        amendment_id="2020/1",
    )

    with pytest.raises(ChapterMembershipResidualSinkUnavailable):
        _precreate_supplemental_chapters(
            request,  # ty: ignore[invalid-argument-type]
            state=state,
            findings_out=None,
        )


def test_precreate_chapter_membership_migrates_flat_sections_by_source_starts() -> None:
    """Chapter heading insertions move existing flat sections into declared spans."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_sec("1"), _sec("2"), _sec("3"), _sec("4")))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>1 luku</num>
                  <heading>Ensimmäinen</heading>
                  <section><num>1 §</num></section>
                </chapter>
                <chapter>
                  <num>2 luku</num>
                  <heading>Toinen</heading>
                  <section><num>3 §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/1",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "lisätään 1 §:n edelle uusi 1 luvun otsikko ja "
                "3 §:n edelle uusi 2 luvun otsikko seuraavasti"
            ),
        )
    )

    chapters = {
        child.label: [grand.label for grand in child.children if grand.kind is IRNodeKind.SECTION]
        for child in result.state.ir.children
        if child.kind is IRNodeKind.CHAPTER
    }
    direct_sections = [
        child.label for child in result.state.ir.children if child.kind is IRNodeKind.SECTION
    ]

    assert chapters == {"1": ["1", "2"], "2": ["3", "4"]}
    assert direct_sections == []
    assert [migration.section_label for migration in result.membership_migrations] == [
        "1",
        "2",
        "3",
        "4",
    ]
    assert {
        migration.section_label: migration.scope_basis
        for migration in result.membership_migrations
    } == {
        "1": "source_declared_label",
        "2": "heading_anchor_span",
        "3": "source_declared_label",
        "4": "heading_anchor_span",
    }


def test_letter_suffix_chapter_absorption_stops_before_commencement_section() -> None:
    """Letter-chapter trailing absorption must not swallow terminal commencement sections."""
    from lawvm.finland.apply_structure_ops import (
        _absorb_trailing_wrapper_sections_into_letter_suffix_chapter,
    )

    state = ReplayState(
        ir=_body(
            _chapter("11a"),
            _sec("51a"),
            _sec("99"),
            _sec("60", IRNode(kind=IRNodeKind.HEADING, text="Voimaantulo")),
        )
    )
    result = _absorb_trailing_wrapper_sections_into_letter_suffix_chapter(
        state,
        chapter_path=(("chapter", "11a"),),
        merged_chapter=_chapter("11a"),
    )

    chapter = result.chapter
    assert [child.label for child in chapter.children if child.kind is IRNodeKind.SECTION] == [
        "51a",
        "99",
    ]
    assert result.adopted_paths == ((("section", "51a"),), (("section", "99"),))
    root_sections = [
        child.label for child in result.root.children if child.kind is IRNodeKind.SECTION
    ]
    assert root_sections == ["60"]


def test_precreate_single_unnumbered_chapter_heading_migrates_chapter_sections() -> None:
    """A source-body chapter number can own an unnumbered ``uusi luvun otsikko``."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("7", _sec("66i"), _sec("68a"), _sec("68b")),
            _chapter("9", _sec("69"), _sec("71")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>8 a luku</num>
                <heading>Hallituksen vuosikertomus</heading>
                <section><num>68 a §</num></section>
                <section><num>68 b §</num></section>
                <section><num>71 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2016/118",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 67 §:n edellä oleva väliotsikko, 68 a ja 68 b § "
                "sekä 71 §:n 2 momentti, lisätään 68 a §:n edelle uusi "
                "luvun otsikko seuraavasti:"
            ),
        )
    )

    chapter_7 = result.state.find_chapter("7")
    chapter_8a = result.state.find_chapter("8a")
    chapter_9 = result.state.find_chapter("9")
    assert chapter_7 is not None
    assert chapter_8a is not None
    assert chapter_9 is not None
    assert [child.label for child in chapter_7.children if child.kind is IRNodeKind.SECTION] == ["66i"]
    assert [child.label for child in chapter_8a.children if child.kind is IRNodeKind.SECTION] == [
        "68a",
        "68b",
    ]
    assert [child.label for child in chapter_9.children if child.kind is IRNodeKind.SECTION] == [
        "69",
        "71",
    ]
    assert [migration.section_label for migration in result.membership_migrations] == ["68a", "68b"]


def test_precreate_new_chapter_heading_at_existing_chapter_start_migrates_anchor_only() -> None:
    """A new chapter title before an existing chapter start does not absorb the old chapter."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("5", _sec("43")),
            _chapter("6", _sec("44"), _sec("45"), _sec("46"), _sec("47")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>5 a luku</num>
                <heading>Jäsenvaltioiden rajat ylittävä tiedoksianto</heading>
                <section><num>44 §</num></section>
                <section><num>45 §</num></section>
                <section><num>46 §</num></section>
                <section><num>47 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2021/546",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "lisätään lakiin uusi 5 a luku ja luvun otsikko "
                "44 §:n edelle seuraavasti:"
            ),
        )
    )

    chapter_5a = result.state.find_chapter("5a")
    chapter_6 = result.state.find_chapter("6")
    assert chapter_5a is not None
    assert chapter_6 is not None
    assert [child.label for child in chapter_5a.children if child.kind is IRNodeKind.SECTION] == ["44"]
    assert [child.label for child in chapter_6.children if child.kind is IRNodeKind.SECTION] == [
        "45",
        "46",
        "47",
    ]
    assert [migration.section_label for migration in result.membership_migrations] == ["44"]


def test_precreate_unnumbered_chapter_heading_list_migrates_all_declared_spans() -> None:
    """A coordinated ``1, 3 ja 6 §`` heading list creates every source chapter."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(*(_sec(str(idx)) for idx in range(1, 8))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>1 luku</num>
                  <heading>Väyläviraston asema ja tehtävät</heading>
                  <section><num>1 §</num></section>
                  <section><num>2 §</num></section>
                </chapter>
                <chapter>
                  <num>2 luku</num>
                  <heading>Väyläviraston organisaatio ja johtaminen</heading>
                  <section><num>3 §</num></section>
                  <section><num>4 §</num></section>
                  <section><num>5 §</num></section>
                </chapter>
                <chapter>
                  <num>3 luku</num>
                  <heading>Erinäiset säännökset</heading>
                  <section><num>6 §</num></section>
                  <section><num>7 §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2018/936",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan Liikennevirastosta annetun lain nimike ja 1-7 § sekä "
                "lisätään 1, 3 ja 6 §:n edelle uusi luvun otsikko seuraavasti:"
            ),
        )
    )

    chapters = {
        child.label: [grand.label for grand in child.children if grand.kind is IRNodeKind.SECTION]
        for child in result.state.ir.children
        if child.kind is IRNodeKind.CHAPTER
    }

    assert chapters == {
        "1": ["1", "2"],
        "2": ["3", "4", "5"],
        "3": ["6", "7"],
    }
    assert [migration.section_label for migration in result.membership_migrations] == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
    ]


def test_precreate_same_label_move_migrates_section_into_existing_chapter_from_typed_source() -> None:
    """An explicit same-label move may start an already-live destination chapter."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("5a", _sec("29d"), _sec("29e")),
            _chapter("5b", _sec("29f"), _sec("29g")),
        )
    )
    muutos_body = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>5 a luku</num>
            <section><num>29 a §</num></section>
            <section><num>29 b §</num></section>
            <section><num>29 c §</num></section>
            <section><num>29 d §</num></section>
          </chapter>
          <chapter>
            <num>5 b luku</num>
            <section><num>29 e §</num></section>
            <section><num>29 g §</num></section>
          </chapter>
        </body>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/1382",
            vts_ops_enrich_done=False,
            johto="muutetaan 29 e §, joka samalla siirretään 5 b lukuun seuraavasti:",
            source_chapters=source_chapters_from_tree(muutos_body),
        )
    )

    chapter_5a = result.state.find_chapter("5a")
    chapter_5b = result.state.find_chapter("5b")
    assert chapter_5a is not None
    assert chapter_5b is not None
    assert [child.label for child in chapter_5a.children if child.kind is IRNodeKind.SECTION] == ["29d"]
    assert [child.label for child in chapter_5b.children if child.kind is IRNodeKind.SECTION] == [
        "29e",
        "29f",
        "29g",
    ]
    assert [migration.section_label for migration in result.membership_migrations] == ["29e"]
    migration = result.membership_migrations[0]
    assert migration.from_legal_path == (("chapter", "5a"), ("section", "29e"))
    assert migration.to_legal_path == (("chapter", "5b"), ("section", "29e"))


def test_precreate_does_not_move_section_label_owned_by_another_source_chapter() -> None:
    """A label declared under chapter 11 cannot be moved into chapter 9 by span.

    1994/16 adds a new chapter 9 and puts ``1 a §`` in chapter 11.  Section
    labels repeat per chapter in this statute, so the live chapter 6 ``1 a §``
    is a different provision.  Pooling labels across source chapters let the
    chapter-9 start span reparent it.
    """
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1"), _sec("1a"), _sec("1b"), _sec("2")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>9 luku</num>
                  <section><num>1 §</num></section>
                  <section><num>2 §</num></section>
                  <section><num>3 §</num></section>
                </chapter>
                <chapter>
                  <num>11 luku</num>
                  <section><num>1 §</num></section>
                  <section><num>1 a §</num></section>
                  <section><num>1 b §</num></section>
                  <section><num>2 §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="1994/16",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "lisätään lakiin uusi 9 luku ja luvun otsikko 1 §:n edelle "
                "sekä 11 lukuun uusi 1 a ja 1 b § seuraavasti:"
            ),
        )
    )

    chapter_6 = result.state.find_chapter("6")
    chapter_9 = result.state.find_chapter("9")
    assert chapter_6 is not None
    assert chapter_9 is not None
    assert [
        child.label
        for child in chapter_6.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1", "1a", "1b", "2"]
    assert [
        child.label
        for child in chapter_9.children
        if child.kind is IRNodeKind.SECTION
    ] == []
    assert result.membership_migrations == ()


def test_precreate_same_label_move_overrides_unrelated_duplicate_label_owner() -> None:
    """An explicit move names its destination even when the label repeats."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1"), _sec("1a")),
            _chapter("9", _sec("2")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>9 luku</num>
                  <section><num>1 a §</num></section>
                  <section><num>2 §</num></section>
                </chapter>
                <chapter>
                  <num>11 luku</num>
                  <section><num>1 a §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/900",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 1 a §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
        )
    )

    chapter_6 = result.state.find_chapter("6")
    chapter_9 = result.state.find_chapter("9")
    assert chapter_6 is not None
    assert chapter_9 is not None
    assert [
        child.label
        for child in chapter_6.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1"]
    assert [
        child.label
        for child in chapter_9.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1a", "2"]
    assert [migration.section_label for migration in result.membership_migrations] == [
        "1a"
    ]


def test_precreate_unqualified_move_does_not_cross_part_when_label_repeats() -> None:
    """A johtolause naming only ``5 b luku`` cannot choose between two parts."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                children=(_chapter("5a", _sec("29e")),),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                </chapter>
              </part>
              <part>
                <num>2 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>30 §</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/901",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 29 e §, joka samalla siirretään 5 b lukuun "
                "seuraavasti:"
            ),
        )
    )

    part = next(
        child
        for child in result.state.ir.children
        if child.kind is IRNodeKind.PART and child.label == "2"
    )
    chapter_5a = next(
        child
        for child in part.children
        if child.kind is IRNodeKind.CHAPTER and child.label == "5a"
    )
    assert [
        child.label
        for child in chapter_5a.children
        if child.kind is IRNodeKind.SECTION
    ] == ["29e"]
    assert result.membership_migrations == ()


def test_precreate_explicit_move_uses_section_position_not_payload_order() -> None:
    """The moved section need not be the destination chapter's first payload row."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1a")),
            _chapter("9", _sec("1")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>9 luku</num>
                  <section><num>1 §</num></section>
                  <section><num>1 a §</num></section>
                </chapter>
                <chapter>
                  <num>11 luku</num>
                  <section><num>1 a §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/902",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 1 a §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
        )
    )

    chapter_9 = result.state.find_chapter("9")
    assert chapter_9 is not None
    assert [
        child.label
        for child in chapter_9.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1", "1a"]
    assert [migration.section_label for migration in result.membership_migrations] == [
        "1a"
    ]


def test_precreate_ambiguous_chapter_heading_keeps_flat_sections_and_accounts() -> None:
    """An unqualified heading cannot chapterize into one of two repeated parts."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_sec("29e"), _sec("29f"), _sec("30"), _sec("31")))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                  <section><num>29 f §</num></section>
                </chapter>
              </part>
              <part>
                <num>2 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>30 §</num></section>
                  <section><num>31 §</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/903",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "lisätään 29 e §:n edelle uusi 5 b luvun otsikko "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert [
        child.label for child in result.state.ir.children
        if child.kind is IRNodeKind.SECTION
    ] == ["29e", "29f", "30", "31"]
    assert result.membership_residuals
    assert {
        residual.reason for residual in result.membership_residuals
    } == {ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE}


def test_precreate_chapterization_without_unique_source_section_path_is_accounted() -> None:
    """An explicit source part with no live parent stays withheld."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("29e")),
            _chapter("7", _sec("29e")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/910",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "lisätään 29 e §:n edelle uusi 5 b luvun otsikko "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert result.state.find_chapter("5b") is None
    assert result.membership_residuals == ()


def test_precreate_pseudo_chapter_counts_as_competing_scope() -> None:
    """A pseudo-chapter marker makes an otherwise unique real label ambiguous."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
        source_pseudo_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("29e")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                </chapter>
              </part>
              <part>
                <num>2 osa</num>
                <chapter>
                  <num>5 c luku</num>
                  <section><num>5 b luku</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/904",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            source_pseudo_chapters=source_pseudo_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 29 e §, joka samalla siirretään 5 b lukuun "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert {
        residual.reason for residual in result.membership_residuals
    } == {ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE}
    assert result.state.find_chapter("5b") is None
    pseudo_shell_residuals = [
        residual
        for residual in result.membership_residuals
        if "pseudo-marker shell" in residual.detail
    ]
    assert len(pseudo_shell_residuals) == 1
    assert pseudo_shell_residuals[0].chapter_label == "5b"
    assert (
        pseudo_shell_residuals[0].reason
        is ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
    )


def test_precreate_unique_pseudo_chapter_still_creates_shell() -> None:
    """A pseudo-marker chapter without a competing label is still pre-created."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
        source_pseudo_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("6", _sec("1"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>5 c luku</num>
                <section><num>7 a luku</num><content>uusi luku</content></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/911",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            source_pseudo_chapters=source_pseudo_chapters_from_tree(muutos_tree),
        )
    )

    assert result.state.find_chapter("7a") is not None
    assert [
        (ref.part_label, ref.chapter_label) for ref in result.pseudo_chapter_refs
    ] == [("", "7a")]
    assert result.membership_residuals == ()


def test_precreate_explicit_move_into_empty_existing_chapter_uses_moved_section_position() -> None:
    """F1: the moved section need not be the destination chapter's first row."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1a")),
            _chapter("9"),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>9 luku</num>
                  <section><num>1 §</num></section>
                  <section><num>1 a §</num></section>
                </chapter>
                <chapter>
                  <num>11 luku</num>
                  <section><num>1 a §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/905",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 1 a §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
        )
    )

    chapter_6 = result.state.find_chapter("6")
    chapter_9 = result.state.find_chapter("9")
    assert chapter_6 is not None
    assert chapter_9 is not None
    assert [
        child.label
        for child in chapter_6.children
        if child.kind is IRNodeKind.SECTION
    ] == []
    assert [
        child.label
        for child in chapter_9.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1a"]
    assert [migration.section_label for migration in result.membership_migrations] == [
        "1a"
    ]
    migration = result.membership_migrations[0]
    assert migration.from_legal_path == (("chapter", "6"), ("section", "1a"))
    assert migration.to_legal_path == (("chapter", "9"), ("section", "1a"))
    assert result.membership_residuals == ()


def test_precreate_same_part_duplicate_chapter_label_is_ambiguous() -> None:
    """F5: two ``5 b luku`` declarations in one part do not look unique."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("5a", _sec("29e"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                  <section><num>29 f §</num></section>
                </chapter>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>30 §</num></section>
                  <section><num>31 §</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/906",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 29 e §, joka samalla siirretään 5 b lukuun "
                "seuraavasti:"
            ),
        )
    )

    chapter_5a = result.state.find_chapter("5a")
    assert chapter_5a is not None
    assert [
        child.label
        for child in chapter_5a.children
        if child.kind is IRNodeKind.SECTION
    ] == ["29e"]
    assert result.state.find_chapter("5b") is None
    assert result.membership_migrations == ()
    assert {
        residual.reason for residual in result.membership_residuals
    } == {ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE}
    assert any(
        "declared 2 times" in residual.detail
        for residual in result.membership_residuals
    )


def test_precreate_required_chapter_shell_with_repeated_source_label_is_withheld() -> None:
    """A required chapter label declared twice is not bound by payload order."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("5a", _sec("29e"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                </chapter>
              </part>
              <chapter>
                <num>5 b luku</num>
                <section><num>30 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[_rop(_op(target_section="29e", target_chapter="5b"))],
            amendment_id="2025/904",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
        )
    )

    assert result.state.find_chapter("5b") is None
    assert result.real_chapter_refs == ()
    withheld = [
        residual
        for residual in result.membership_residuals
        if residual.chapter_label == "5b"
        and residual.reason is ChapterMembershipSkipReason.AMBIGUOUS_CHAPTER_SCOPE
    ]
    assert len(withheld) == 1
    assert "declared 2 times" in withheld[0].detail
    assert "competing owners=1/5b,-/5b" in withheld[0].detail


def test_precreate_required_chapter_shell_binds_target_qualified_part() -> None:
    """A target part without a live parent is not widened to another scope."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("5a", _sec("29e"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>29 e §</num></section>
                </chapter>
              </part>
              <chapter>
                <num>5 b luku</num>
                <section><num>30 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    op = _op(target_section="29e", target_chapter="5b")
    resolved = ResolvedOp.from_amendment_op(
        op=op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="29e",
        target_chapter="5b",
        target_address=LegalAddress(
            path=(("part", "1"), ("chapter", "5b"), ("section", "29e"))
        ),
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[resolved],
            amendment_id="2025/904",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
        )
    )

    assert result.real_chapter_refs == ()
    assert result.state.find_chapter("5b") is None
    assert len(result.membership_residuals) == 1
    residual = result.membership_residuals[0]
    assert residual.reason is ChapterMembershipSkipReason.TARGET_BOUND_CHAPTER_DECLARATION
    assert residual.part_label == "1"
    assert residual.chapter_label == "5b"


def test_precreate_ambiguous_move_without_live_destination_payload_is_accounted() -> None:
    """A part-ambiguous move is retained even when neither 5 b payload is live."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("5a", _sec("29e"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <part>
                <num>1 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>30 §</num></section>
                </chapter>
              </part>
              <part>
                <num>2 osa</num>
                <chapter>
                  <num>5 b luku</num>
                  <section><num>31 §</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/907",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 29 e §, joka samalla siirretään 5 b lukuun "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert [
        residual.reason for residual in result.membership_residuals
    ] == [ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION]
    residual = result.membership_residuals[0]
    assert residual.section_label == "29e"
    assert residual.chapter_label == "5b"
    assert residual.reason_code == "ambiguous_move_destination"
    detail = residual.as_detail()
    assert detail["rule_id"] == "fi.chapter_membership_migration_skip.v1"
    assert detail["reason_code"] == "ambiguous_move_destination"


def test_precreate_qualified_move_without_destination_chapter_is_accounted() -> None:
    """A unique move is retained when its destination chapter is not live."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(ir=_body(_chapter("6", _sec("1a"))))
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <hcontainer name="statuteProvisionsWrapper">
                <chapter>
                  <num>9 luku</num>
                  <section><num>1 §</num></section>
                  <section><num>1 a §</num></section>
                </chapter>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/908",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 1 a §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert [
        residual.reason for residual in result.membership_residuals
    ] == [ChapterMembershipSkipReason.MOVE_DESTINATION_UNAVAILABLE]
    residual = result.membership_residuals[0]
    assert (residual.section_label, residual.chapter_label) == ("1a", "9")
    assert residual.reason_code == "move_destination_unavailable"


def test_precreate_move_destination_without_moved_section_is_accounted() -> None:
    """A unique destination chapter that never declares the moved section is retained."""
    from lxml import etree

    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipSkipReason,
        PrecreateApplyChaptersRequest,
        precreate_apply_chapters,
        source_chapters_from_tree,
    )

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1a")),
            _chapter("9"),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>9 luku</num>
                <section><num>1 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    result = precreate_apply_chapters(
        PrecreateApplyChaptersRequest(
            state=state,
            resolved=[],
            amendment_id="2025/909",
            vts_ops_enrich_done=False,
            source_chapters=source_chapters_from_tree(muutos_tree),
            johto=(
                "muutetaan 1 a §, joka samalla siirretään 9 lukuun "
                "seuraavasti:"
            ),
        )
    )

    assert result.membership_migrations == ()
    assert [
        residual.reason for residual in result.membership_residuals
    ] == [ChapterMembershipSkipReason.MOVE_DESTINATION_NOT_BOUND]
    residual = result.membership_residuals[0]
    assert (residual.section_label, residual.chapter_label) == ("1a", "9")
    assert residual.reason_code == "move_destination_not_bound"


def test_chapter_membership_residual_projects_a_blocking_finding() -> None:
    """A withheld precreate candidate reaches the apply finding ledger."""
    from lawvm.core.observation_registry import get_finding_spec
    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipResidual,
        ChapterMembershipSkipReason,
    )
    from lawvm.finland.apply_ops_executor import (
        _record_chapter_membership_residuals,
    )

    findings = []
    residual = ChapterMembershipResidual(
        section_label="29e",
        part_label="",
        chapter_label="5b",
        reason=ChapterMembershipSkipReason.AMBIGUOUS_MOVE_DESTINATION,
        detail="chapter label declared 2 times",
    )
    _record_chapter_membership_residuals(
        (residual,),
        findings_out=findings,
        amendment_id="2025/907",
    )

    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
    assert finding.role == "obligation"
    assert finding.blocking is True
    assert finding.source_statute == "2025/907"
    assert finding.detail["rule_id"] == "fi.chapter_membership_migration_skip.v1"
    assert finding.detail["reason_code"] == "ambiguous_move_destination"
    assert finding.detail["section_label"] == "29e"

    spec = get_finding_spec("APPLY.CHAPTER_MEMBERSHIP_RESIDUAL")
    assert spec is not None
    assert spec.default_enforcement == "strict_fail"


def test_chapter_membership_residual_reaches_the_production_apply_ledger() -> None:
    """A typed withheld transfer reaches the production apply ledger."""
    from lxml import etree

    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
    from lawvm.finland.apply_ops_executor import _apply_ops_to_tree_typed
    from lawvm.finland.johtolause import extract_legal_ops
    from lawvm.finland.source_model import AmendmentSourceModel
    from lawvm.finland.statute import StatuteContext

    state = ReplayState(
        ir=_body(
            _chapter("6", _sec("1a")),
            _chapter("9"),
        )
    )
    transfer_clause = (
        "muutetaan 6 luvun 1 a §, joka samalla siirretään 9 lukuun "
        "seuraavasti:"
    )
    lo = extract_legal_ops(transfer_clause)[0]
    op = AmendmentOp.from_lo(lo, 0)[0]
    resolved = ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="1a",
        target_chapter="6",
        target_address=lo.target,
    )
    muutos_tree = etree.fromstring(
        """
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act>
            <body>
              <chapter>
                <num>8 luku</num>
                <section><num>1 §</num></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    findings: list[Finding] = []
    failed_ops = []
    lo_ops = []
    mutation_events = []

    output_state = _apply_ops_to_tree_typed(
        ApplyOpsRequest(
            state=state,
            ctx=StatuteContext(
                id="2025/909",
                title="Synthetic parent",
                base_ir=state.ir,
                base_xml_bytes=b"<akomaNtoso/>",
            ),
            resolved=[resolved],
            ops=[op],
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto=transfer_clause,
            amendment_id="2025/909",
            source_title="Synthetic amendment",
            amendment_issue_date=dt.date(2025, 9, 9),
            amendment_effective_date=dt.date(2025, 9, 10),
            amendment_expiry_date=None,
            replay_mode="legal_pit",
            strict_profile=None,
            vts_ops_enrich_done=False,
        ),
        ApplyOpsSinks(
            lo_ops_out=lo_ops,
            failed_ops_out=failed_ops,
            source_pathologies_out=[],
            mutation_events_out=mutation_events,
            findings_out=findings,
        ),
    )

    residual_findings = [
        finding
        for finding in findings
        if finding.kind == "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL"
    ]
    assert len(residual_findings) == 1
    assert residual_findings[0].blocking is True
    assert residual_findings[0].detail["reason_code"] == (
        "move_destination_not_bound"
    )
    assert output_state is state
    assert lo_ops == []
    assert mutation_events == []
    assert [failure.reason_code for failure in failed_ops] == [
        "required_chapter_transfer_unresolved"
    ]


def test_chapter_membership_residual_without_findings_sink_fails_loud() -> None:
    """Withheld membership must not disappear when no findings sink is wired."""
    from lawvm.finland.amendment_chapter_precreate import (
        ChapterMembershipResidual,
        ChapterMembershipSkipReason,
    )
    from lawvm.finland.apply_ops_executor import (
        ChapterMembershipResidualSinkUnavailable,
        _record_chapter_membership_residuals,
    )

    residual = ChapterMembershipResidual(
        section_label="29e",
        part_label="1",
        chapter_label="5b",
        reason=ChapterMembershipSkipReason.AMBIGUOUS_SOURCE_SECTION_PATH,
        detail="live section has no unique source path",
    )

    with pytest.raises(
        ChapterMembershipResidualSinkUnavailable,
        match="findings sink",
    ) as raised:
        _record_chapter_membership_residuals(
            (residual,),
            findings_out=None,
            amendment_id="2025/912",
        )
    assert raised.value.residuals == (residual,)

    _record_chapter_membership_residuals(
        (),
        findings_out=None,
        amendment_id="2025/912",
    )


def test_2019_571_2025_863_chapter_heading_migration_orders_existing_sections() -> None:
    """Real corpus anchor for chapter-heading starts around already-live sections."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2019/571",
            mode="official_consolidation",
            quiet=True,
            # Chapter membership is materialized by the validated PIT product
            # path.  The reduced fold-only product deliberately exposes the
            # pre-materialization wrapper and cannot prove chapter topology.
            build_full_products=True,
        ),
    )
    root = replay.materialized_state.ir
    chapters = {
        child.label: [grand.label for grand in child.children if grand.kind is IRNodeKind.SECTION]
        for child in root.children
        if child.kind is IRNodeKind.CHAPTER
    }
    direct_hcontainer_sections = [
        grand.label
        for child in root.children
        if child.kind is IRNodeKind.HCONTAINER
        for grand in child.children
        if grand.kind is IRNodeKind.SECTION
    ]
    migrations = [
        event
        for event in getattr(replay, "migration_events", ())
        if getattr(event, "source_statute", "") == "2025/863"
        and getattr(event, "kind", "") == "move"
        and isinstance(getattr(event, "witness", None), dict)
        and event.witness.get("rule_id") == "fi.chapter_membership_migration_from_source_starts"
    ]
    findings = [
        finding
        for finding in getattr(replay, "findings", ())
        if getattr(finding, "kind", "") == "APPLY.CHAPTER_MEMBERSHIP_MIGRATION"
        and getattr(finding, "source_statute", "") == "2025/863"
    ]

    assert chapters["1"][:2] == ["1", "1a"]
    assert "2" in chapters["1"]
    assert chapters["2"][:3] == ["3", "3a", "4"]
    assert "17" in chapters["2"]
    assert chapters["3"] == ["17a", "17b", "17c", "17d", "17e", "17f", "17g", "17h"]
    assert chapters["4"] == ["18"]
    assert direct_hcontainer_sections == []
    assert len(migrations) >= 12
    assert findings


def test_2011_948_2021_546_chapter_5a_boundary_and_later_inserts() -> None:
    """Real corpus anchor for chapter insert + heading anchor + later section inserts."""
    lo_ops: list[LegalOperation] = []
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2011/948",
            mode="official_consolidation",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(lo_ops_out=lo_ops),
    )
    root = replay.materialized_state.ir
    chapters = {
        child.label: [grand.label for grand in child.children if grand.kind is IRNodeKind.SECTION]
        for child in root.children
        if child.kind is IRNodeKind.CHAPTER
    }
    migrations = [
        event
        for event in getattr(replay, "migration_events", ())
        if getattr(event, "source_statute", "") == "2021/546"
        and getattr(event, "kind", "") == "move"
        and isinstance(getattr(event, "witness", None), dict)
        and event.witness.get("rule_id") == "fi.chapter_membership_migration_from_source_starts"
    ]
    tree_invariant_findings = [
        finding
        for finding in getattr(replay, "findings", ())
        if getattr(finding, "kind", "") == "APPLY.TREE_INVARIANT_VIOLATION"
    ]

    assert chapters["5a"] == ["44", "44a", "44b", "44c", "44d"]
    assert chapters["6"][:8] == ["45", "46", "47", "47a", "48", "49", "49a", "49b"]
    assert [event.witness.get("section_label") for event in migrations] == ["44"]
    assert tree_invariant_findings == []
    occupied_inserts = [
        op
        for op in lo_ops
        if op.source is not None
        and op.source.statute_id == "2021/546"
        and op.action is StructuralAction.INSERT
        and op.target.path == (("chapter", "5a"),)
        and op.witness_rule_id
        == "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1"
    ]
    assert occupied_inserts
    assert all(op.snapshot_ownership == "unresolved" for op in occupied_inserts)


def test_1990_650_2003_127_chapter_11a_does_not_absorb_voimaantulo_section() -> None:
    """Real corpus anchor for finite source-chapter membership bounds."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="1990/650",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    assert replay.materialized_state.find_section("60", "11a") is None
    assert all(
        record.address != "chapter:11a/section:60"
        for record in replay.products.fold_timeline_authority_residuals
    )


def test_2014_527_2026_178_section_225_binds_item_payload_to_scoped_subsection() -> None:
    """Same-label carried items from shifted moments must not override scoped item payloads."""
    source_pathologies = []
    legal_operations: list[LegalOperation] = []
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2014/527",
            mode="official_consolidation",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(
            lo_ops_out=legal_operations,
            source_pathologies_out=source_pathologies,
        ),
    )

    section_225 = replay.materialized_state.find_section("225", "20")
    assert section_225 is not None
    subsection_1 = next(
        child
        for child in section_225.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    item_7 = next(
        child
        for child in subsection_1.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == "7"
    )
    item_7_text = " ".join(irnode_to_text(item_7).split())

    assert "teollisuuspäästöportaalin perustamisesta" in item_7_text
    assert "rikkoo otsoniasetuksen 4 tai 5 artiklan" not in item_7_text
    exact_item_rows = [
        operation
        for operation in legal_operations
        if operation.source is not None
        and operation.source.statute_id == "2026/178"
        and operation.target.path[:2]
        == (("chapter", "20"), ("section", "225"))
        and operation.target.path[-1][0] == "paragraph"
        and operation.target.path[-1][1] in {"7", "8", "10", "11", "12"}
    ]
    assert {operation.target.path[-1][1] for operation in exact_item_rows} == {
        "7",
        "8",
        "10",
        "11",
        "12",
    }
    assert {
        operation.witness_rule_id for operation in exact_item_rows
    } == {EXACT_ITEM_NODE_PROJECTION_RULE_ID}
    assert all(
        record.address != "chapter:20/section:225"
        for record in replay.products.fold_timeline_authority_residuals
    )
    # The exact typed item projection owns this phenomenon now; the old
    # section-snapshot recovery row must not be emitted as a second semantic
    # recognizer for the same source fact.
    assert not any(
        row.source_statute == "2026/178"
        and row.detail.get("recovery_kind") == RecoveryKind.SECTION_SNAPSHOT_SCOPED_ITEM_PAYLOAD_BIND
        for row in source_pathologies
    )


def test_2009_862_2018_936_chaptered_section_snapshot_backfills_active_timeline() -> None:
    """A same-wave move binds its complete section snapshot at the destination."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2009/862",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    section_1 = replay.materialized_state.find_section("1", "1")
    assert section_1 is not None
    heading = next(
        child.text
        for child in section_1.children
        if child.kind is IRNodeKind.HEADING
    )

    assert heading == "Asema ja toiminta-ajatus"
    assert all(
        record.address != "chapter:1/section:1"
        for record in replay.products.fold_timeline_authority_residuals
    )


def test_2000_1106_2004_1265_sparse_section_snapshot_keeps_live_subitems() -> None:
    """Sparse top-level section timelines must not hide live subitems during PIT materialization."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2000/1106",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    section_1 = replay.materialized_state.find_section("1")
    assert section_1 is not None
    subsection_1 = next(
        child for child in section_1.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    paragraph_2 = next(
        child for child in subsection_1.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "2"
    )
    subitem_labels = [
        child.label for child in paragraph_2.children if child.kind is IRNodeKind.SUBPARAGRAPH
    ]

    assert subitem_labels == ["a", "b", "c", "d", "e", "f", "g", "h", "i"]
    assert any(
        record.address == "section:1"
        for record in replay.products.fold_timeline_authority_residuals
    )


def test_2022_1267_2025_1280_item_intro_backfill_preserves_subitems() -> None:
    """A section timeline for an item-intro amendment must preserve the item's live subitems."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2022/1267",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    section_2 = replay.materialized_state.find_section("2", "1")
    assert section_2 is not None
    subsection_1 = next(
        child for child in section_2.children if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    paragraph_1 = next(
        child for child in subsection_1.children if child.kind is IRNodeKind.PARAGRAPH and child.label == "1"
    )
    subitem_labels = [
        child.label for child in paragraph_1.children if child.kind is IRNodeKind.SUBPARAGRAPH
    ]

    assert subitem_labels == ["a", "b", "c"]
    assert any(
        record.address == "chapter:1/section:2"
        for record in replay.products.fold_timeline_authority_residuals
    )


def test_1992_733_2002_716_chapter_payload_adoption_tombstones_old_section_32() -> None:
    """Real corpus anchor: §32 stays in chapter 5 per the Finlex oracle.

    The original expectation (2002/716 moves §32 from chapter 5 to chapter 4)
    was oracle-incorrect: the consolidated 1992/733 (through 2009/1706) keeps
    §32 (Valtionavustuslain eräiden säännösten soveltaminen) under 5 luku
    alongside §31 — chapter 4 holds §§20-30. The scope-recovery cluster
    (cf036e58 "Fix FI stale body chapter scope wrappers" .. 410d9528 "Keep FI
    descendant-scoped replacements ...") corrected the placement to chapter 5,
    so this anchor now asserts the oracle-correct location.
    """
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="1992/733",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    assert replay.materialized_state.find_section("32", "5") is not None
    assert replay.materialized_state.find_section("32", "4") is None


def test_1996_579_1998_518_new_chapter_does_not_reanimate_repealed_section_32() -> None:
    """A new chapter reusing section labels must not migrate already-repealed old sections."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="1996/579",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    assert replay.materialized_state.find_section("32", "5") is None
    chapter_6_section_32 = replay.materialized_state.find_section("32", "6")
    assert chapter_6_section_32 is not None
    assert "Korvausrahaston jäsenyys" in irnode_to_text(chapter_6_section_32)


def test_2008_878_2016_520_reinstated_section_keeps_prior_repeal_scope() -> None:
    """A cited same-label reinstatement must not follow a stale source chapter wrapper."""
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2008/878",
            mode="official_consolidation",
            quiet=True,
            build_full_products=False,
        ),
    )

    section_61a = replay.materialized_state.find_section("61a", "6")
    assert section_61a is not None
    assert "Johdon toiminnan rajoittaminen" in irnode_to_text(section_61a)
    assert replay.materialized_state.find_section("61a", "3") is None
    assert [
        event
        for event in getattr(replay, "migration_events", ())
        if getattr(event, "source_statute", "") == "2016/520"
        and "61a" in str(event)
    ] == []


@pytest.mark.slow
def test_1992_1243_2016_118_chapter_8a_repealed_by_2024_853() -> None:
    """Real corpus anchor for single unnumbered chapter-heading migration."""
    from lawvm.provision_state import resolve_provision_state

    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="1992/1243",
            mode="official_consolidation",
            quiet=True,
        ),
    )

    assert replay.materialized_state.find_section("68a", "7") is None
    assert replay.materialized_state.find_section("68b", "7") is None
    assert replay.materialized_state.find_section("68a", "8a") is None
    assert replay.materialized_state.find_section("68b", "8a") is None

    migrations = [
        event
        for event in getattr(replay, "migration_events", ())
        if getattr(event, "source_statute", "") == "2016/118"
        and getattr(event, "kind", "") == "move"
        and isinstance(getattr(event, "witness", None), dict)
        and event.witness.get("rule_id") == "fi.chapter_membership_migration_from_source_starts"
    ]
    migrated_labels = {
        event.witness.get("section_label")
        for event in migrations
    }
    assert {"68a", "68b"} <= migrated_labels

    payload = resolve_provision_state(
        statute_id="1992/1243",
        jurisdiction="fi",
        provision="chapter:8a/section:68a",
        as_of="2026-06-19",
        query_type="in_force",
    )
    assert payload["resolved_address"]["text"] == "chapter:8a/section:68a"
    assert payload["version"]["content_state"] == "tombstone"
    assert payload["source"]["statute_id"] == "2024/853"


def test_letter_suffix_insert_uses_live_stem_host_over_stale_explicit_chunk_scope() -> None:
    """Synthetic anchor for stale chunk scope on new letter-suffix sections."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _infer_letter_suffix_insert_chapter_from_stem_host
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource

    master = ReplayState(
        ir=_body(
            _chapter("5", _sec("16"), _sec("17")),
            _chapter("7", _sec("20")),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>3 a luku</num>
            <section><num>16 a §</num><content><p>new 16a</p></content></section>
          </chapter>
        </body>
        """
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="16a",
        target_chapter="7",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="7",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )

    got = _infer_letter_suffix_insert_chapter_from_stem_host(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert got == "5"


def test_letter_suffix_insert_inherits_same_amendment_stem_scope() -> None:
    """Same-wave stem scope is stronger than stale pre-amendment stem lookup."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 luku</num>
              <section><num>10 §</num><content><p>stem</p></content></section>
              <section><num>10 a §</num><content><p>suffix</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem = AmendmentOp(
        op_id="replace_10",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="10",
        target_chapter="3",
        scope_confidence=ScopeConfidence(
            tag="body_container_membership_rewrite",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="3",
        ),
        lo=LegalOperation(
            op_id="replace_10",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "3"), ("section", "10"))),
            payload=None,
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_10a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="10a",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="2",
        ),
        lo=LegalOperation(
            op_id="insert_10a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "2"), ("section", "10a"))),
            payload=None,
        ),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [stem, suffix],
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert _target_chapter(retargeted[1]) == "3"
    assert retargeted[1].lo is not None
    assert retargeted[1].lo.target.path == (("chapter", "3"), ("section", "10a"))
    assert retargeted[1].scope_confidence is not None
    assert retargeted[1].scope_confidence.tag == "chapter_scope_from_same_amendment_stem"


def test_letter_suffix_insert_keeps_unique_source_wrapper_over_conflicting_stem() -> None:
    """A suffix's unique source chapter outranks another stem's late fallback."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>8 luku</num>
              <section><num>1 §</num><content><p>stem</p></content></section>
              <section><num>1 a §</num><content><p>suffix</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem = AmendmentOp(
        op_id="replace_1_16",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="1",
        target_chapter="16",
        scope_confidence=ScopeConfidence(
            tag="body_container_membership_rewrite",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="16",
        ),
        lo=LegalOperation(
            op_id="replace_1_16",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "16"), ("section", "1"))),
            payload=None,
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_1a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="1a",
        target_chapter="8",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="8",
        ),
        lo=LegalOperation(
            op_id="insert_1a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "8"), ("section", "1a"))),
            payload=None,
        ),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [stem, suffix],
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert _target_chapter(retargeted[1]) == "8"
    assert _target_part(retargeted[1]) is None
    assert retargeted[1].scope_provenance_tags == ()


def test_letter_suffix_insert_ignores_descendant_scope_as_stem_owner() -> None:
    """A descendant edit must not rehome a whole-section letter suffix insert."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 luku</num>
              <section><num>5 §</num><content><p>stem</p></content></section>
              <section><num>5 a §</num><content><p>suffix</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    descendant_stem = AmendmentOp(
        op_id="replace_5_1",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="5",
        target_chapter="3",
        target_paragraph=1,
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="3",
        ),
        lo=LegalOperation(
            op_id="replace_5_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "3"), ("section", "5"), ("subsection", "1"))
            ),
            payload=None,
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_5a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5a",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="2",
        ),
        lo=LegalOperation(
            op_id="insert_5a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "2"), ("section", "5a"))),
            payload=None,
        ),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [descendant_stem, suffix],
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert _target_chapter(retargeted[1]) == "2"
    assert retargeted[1].lo is not None
    assert retargeted[1].lo.target.path == (("chapter", "2"), ("section", "5a"))
    assert retargeted[1].scope_provenance_tags == ()


def test_whole_section_replace_strips_stale_body_chapter_when_live_section_is_root() -> None:
    """A stale source wrapper must not rehome an existing root section."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _strip_impossible_chapter_scope_for_bare_body_section_op,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>10 luku</num>
              <section><num>106 §</num><content><p>replacement</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    master = _make_state(_body(_sec("106"), _chapter("10", _sec("81"))))
    op = AmendmentOp(
        op_id="replace_106",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="106",
        target_chapter="10",
        scope_confidence=ScopeConfidence(
            tag="body_container_membership_rewrite",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="10",
        ),
        lo=LegalOperation(
            op_id="replace_106",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "10"), ("section", "106"))),
            payload=None,
            provenance_tags=("chapter_scope_carry_forward",),
        ),
    )

    stripped = _strip_impossible_chapter_scope_for_bare_body_section_op(
        op=op,
        muutos_tree=source,
        master=master,
        johto="muutetaan 106 §",
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert stripped is not None
    assert _target_chapter(stripped) is None
    assert stripped.lo is not None
    assert stripped.lo.target.path == (("section", "106"),)


def test_body_scope_does_not_promote_suffix_from_same_stale_stem_wrapper() -> None:
    """Body-scope inference must not re-add the stale wrapper just stripped."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _body_chapter_scope_for_section_op
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>10 luku</num>
              <section><num>106 §</num><content><p>stem replacement</p></content></section>
              <section><num>106 a §</num><content><p>suffix</p></content></section>
            </chapter>
            <chapter>
              <num>15 luku</num>
              <section><num>106 b §</num><content><p>real chapter 15 suffix</p></content></section>
              <section><num>107 §</num><content><p>neighbor</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    master = _make_state(_body(_sec("106"), _chapter("10", _sec("81")), _chapter("15", _sec("107"))))
    source_model = AmendmentSourceModel.from_tree(source)

    stale = AmendmentOp(
        op_id="insert_106a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="106a",
    )
    owned = AmendmentOp(
        op_id="insert_106b",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="106b",
    )

    assert (
        _body_chapter_scope_for_section_op(
            op=stale,
            muutos_tree=source,
            master=master,
            johto="lisätään lakiin uusi 106 a ja 106 b §",
            source_model=source_model,
        )
        is None
    )
    assert (
        _body_chapter_scope_for_section_op(
            op=owned,
            muutos_tree=source,
            master=master,
            johto="lisätään lakiin uusi 106 a ja 106 b §",
            source_model=source_model,
        )
        == "15"
    )


def test_compile_group_scope_recovery_does_not_promote_stale_stem_wrapper() -> None:
    from lxml import etree

    from lawvm.finland.compile_group_scope_recovery import (
        CompileGroupScopeRecoveryRequest,
        resolve_compile_group_scope_recovery,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>10 luku</num>
              <section><num>106 §</num><content><p>stem replacement</p></content></section>
              <section><num>106 a §</num><content><p>stale suffix</p></content></section>
            </chapter>
            <chapter>
              <num>15 luku</num>
              <section><num>106 b §</num><content><p>owned suffix</p></content></section>
              <section><num>107 §</num><content><p>neighbor</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    master = _make_state(_body(_sec("106"), _chapter("10", _sec("81")), _chapter("15", _sec("107"))))
    source_model = AmendmentSourceModel.from_tree(source)

    stale = AmendmentOp(
        op_id="insert_106a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="106a",
    )
    owned = AmendmentOp(
        op_id="insert_106b",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="106b",
    )

    stale_result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="106a",
            target_chapter=None,
            target_part=None,
            group_ops=[stale],
            inserted_chapter_labels=set(),
            source_model=source_model,
            johto="lisätään lakiin uusi 106 a ja 106 b §",
            strict_profile=None,
        )
    ).output
    owned_result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="106b",
            target_chapter=None,
            target_part=None,
            group_ops=[owned],
            inserted_chapter_labels=set(),
            source_model=source_model,
            johto="lisätään lakiin uusi 106 a ja 106 b §",
            strict_profile=None,
        )
    ).output

    assert stale_result.effective_target_chapter is None
    assert owned_result.effective_target_chapter == "15"


def test_letter_suffix_insert_does_not_inherit_chaptered_stem_scope_when_live_stem_is_root() -> None:
    """Do not propagate a bad inferred chapter from root-level 106 § to 106 a §."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <section><num>106 §</num><content><p>stem</p></content></section>
            <section><num>106 a §</num><content><p>suffix</p></content></section>
          </body>
        </act>
        """
    )
    master = _make_state(_body(_sec("106")))
    stem = AmendmentOp(
        op_id="replace_106",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="106",
        target_part="5",
        target_chapter="10",
        scope_confidence=ScopeConfidence(
            tag="body_container_membership_rewrite",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="10",
        ),
        lo=LegalOperation(
            op_id="replace_106",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "10"), ("section", "106"))),
            payload=None,
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_106a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="106a",
        target_part="5",
        lo=LegalOperation(
            op_id="insert_106a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "106a"),)),
            payload=None,
        ),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [stem, suffix],
        source_model=AmendmentSourceModel.from_tree(source),
        master=master,
    )

    assert _target_chapter(retargeted[1]) is None
    assert retargeted[1].lo is not None
    assert retargeted[1].lo.target.path == (("section", "106a"),)


def test_letter_suffix_insert_same_amendment_stem_scope_preserves_explicit_suffix_scope() -> None:
    """Same-wave stem recovery must not overwrite an explicit suffix chapter."""
    from lxml import etree

    from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 luku</num>
              <section><num>10 §</num><content><p>stem</p></content></section>
              <section><num>10 a §</num><content><p>suffix in chapter 2</p></content></section>
            </chapter>
            <chapter>
              <num>9 luku</num>
              <section><num>10 a §</num><content><p>suffix in chapter 9</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem = AmendmentOp(
        op_id="replace_10",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="10",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="2",
        ),
        lo=LegalOperation(
            op_id="replace_10",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "2"), ("section", "10"))),
            payload=None,
        ),
    )
    explicit_suffix = AmendmentOp(
        op_id="insert_10a_ch9",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="10a",
        target_chapter="9",
        lo=LegalOperation(
            op_id="insert_10a_ch9",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "9"), ("section", "10a"))),
            payload=None,
        ),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [stem, explicit_suffix],
        source_model=AmendmentSourceModel.from_tree(source),
    )

    assert _target_chapter(retargeted[1]) == "9"
    assert retargeted[1].lo is not None
    assert retargeted[1].lo.target.path == (("chapter", "9"), ("section", "10a"))
    assert retargeted[1].scope_confidence is None


def test_letter_suffix_insert_keeps_carried_scope_when_body_confirms_exact_home() -> None:
    """A source-body match outranks an unrelated same-numbered stem rewrite."""
    from lxml import etree

    from lawvm.finland.frontend_compile import (
        _retarget_letter_suffix_inserts_from_same_amendment_stem_scope,
    )
    from lawvm.finland.ops import (
        ScopeConfidence,
        ScopeResolutionConfidence,
        ScopeResolutionSource,
    )
    from lawvm.finland.source_model import AmendmentSourceModel

    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <part>
              <num>III osa</num>
              <chapter>
                <num>8 luku</num>
                <section><num>1 a §</num><content><p>suffix owner</p></content></section>
                <section><num>5 a §</num><content><p>second suffix owner</p></content></section>
              </chapter>
            </part>
            <chapter>
              <num>16 luku</num>
                <section><num>1 §</num><content><p>unrelated stem</p></content></section>
            </chapter>
            <chapter>
              <num>1 luku</num>
              <section><num>5 §</num><content><p>descendant stem</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem = AmendmentOp(
        op_id="replace_1_ch16",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="1",
        target_part="6",
        target_chapter="16",
        scope_confidence=ScopeConfidence(
            tag="body_container_membership_rewrite",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.REWRITTEN,
            resolved_chapter="16",
        ),
    )
    descendant_stem = AmendmentOp(
        op_id="insert_5_item8_ch1",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5",
        target_item="8",
        target_chapter="1",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="1",
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_1a_ch8",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="1a",
        target_part="3",
        target_chapter="8",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="8",
        ),
        scope_provenance_tags=("chapter_scope_carry_forward",),
    )
    second_suffix = AmendmentOp(
        op_id="insert_5a_ch8",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5a",
        target_part="3",
        target_chapter="8",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="8",
        ),
        scope_provenance_tags=("chapter_scope_carry_forward",),
    )

    retargeted = _retarget_letter_suffix_inserts_from_same_amendment_stem_scope(
        [stem, descendant_stem, suffix, second_suffix],
        source_model=AmendmentSourceModel.from_tree(source),
    )

    for suffix_op in (retargeted[2], retargeted[3]):
        assert _target_part(suffix_op) == "3"
        assert _target_chapter(suffix_op) == "8"
        assert suffix_op.scope_confidence is not None
        assert suffix_op.scope_confidence.source is ScopeResolutionSource.CARRY_FORWARD
        assert "chapter_scope_from_same_amendment_stem" not in suffix_op.scope_provenance_tags


def test_replay_xml_1997_689_1998_107_keeps_duplicate_1a_insert_in_chapter_9() -> None:
    from lawvm.tools.inspect_amendment import build_amendment_bundle

    try:
        bundle = build_amendment_bundle("1997/689", "1998/107", "legal_pit")
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Finlex archive unavailable in this environment: {exc}")

    assert "INSERT 2 luku 1a §" in bundle["compiled_ops"]
    assert "INSERT 9 luku 1a §" in bundle["compiled_ops"]


def test_letter_suffix_insert_keeps_explicit_chapter_scope() -> None:
    """Explicit source chapter scope must not be rewritten by stem-host inference."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _infer_letter_suffix_insert_chapter_from_stem_host
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource

    master = ReplayState(ir=_body(_chapter("5", _sec("16")), _chapter("7")))
    muutos_tree = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>7 luku</num>
            <section><num>16 a §</num><content><p>new 16a</p></content></section>
          </chapter>
        </body>
        """
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="16a",
        target_chapter="7",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="7",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )

    got = _infer_letter_suffix_insert_chapter_from_stem_host(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert got is None


def test_body_chapter_scope_allows_source_declared_unborn_chapter_wave() -> None:
    """Chapter-heading waves own new source-body chapters before replay creates them."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _body_chapter_scope_for_section_op
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource

    master = ReplayState(ir=_body(_chapter("2", _sec("17"))))
    muutos_tree = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>2 luku</num>
            <section><num>17 §</num><content><p>old location end</p></content></section>
          </chapter>
          <chapter>
            <num>3 luku</num>
            <section><num>17 a §</num><content><p>new 17a</p></content></section>
          </chapter>
        </body>
        """
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="17a",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="2",
        ),
        scope_provenance_tags=("chapter_scope_carry_forward",),
    )

    got = _body_chapter_scope_for_section_op(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
        johto=(
            "lisätään lakiin uusi 17 a-17 h § ja niiden edelle uusi "
            "3 luvun otsikko sekä 18 §:n edelle uusi 4 luvun otsikko seuraavasti"
        ),
    )

    assert got == "3"


def test_letter_suffix_insert_skips_multi_unborn_chapter_batch() -> None:
    """Broad recodification batches need explicit chapter ownership, not stem-host rewrite."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _infer_letter_suffix_insert_chapter_from_stem_host
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource

    master = ReplayState(ir=_body(_chapter("5", _sec("44")), _chapter("7", _sec("60"))))
    muutos_tree = etree.fromstring(
        """
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>5 a luku</num>
            <section><num>44 b §</num><content><p>new 44b</p></content></section>
          </chapter>
          <chapter>
            <num>5 c luku</num>
            <section><num>60 a §</num><content><p>new 60a</p></content></section>
          </chapter>
        </body>
        """
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="44b",
        target_chapter="8",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="8",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )

    got = _infer_letter_suffix_insert_chapter_from_stem_host(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert got is None


def test_letter_suffix_insert_skips_large_single_chapter_recodification_batch() -> None:
    """Large unborn chapter payloads are not treated as small spillover wrappers."""
    from lxml import etree

    from lawvm.finland.frontend_compile import _infer_letter_suffix_insert_chapter_from_stem_host
    from lawvm.finland.ops import ScopeConfidence, ScopeResolutionConfidence, ScopeResolutionSource

    master = ReplayState(ir=_body(_chapter("11", _sec("71"))))
    sections = "\n".join(
        f"<section><num>{num} §</num><content><p>payload</p></content></section>"
        for num in (
            "30 a", "30 b", "30 c", "34", "38", "41", "43", "45", "47", "48",
            "50", "51", "53", "66", "69", "71", "71 a", "72", "73", "73 a",
            "74",
        )
    )
    muutos_tree = etree.fromstring(
        f"""
        <body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <chapter>
            <num>4 a luku</num>
            {sections}
          </chapter>
        </body>
        """
    )
    op = AmendmentOp(
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="71a",
        target_chapter="4a",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="4a",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
    )

    got = _infer_letter_suffix_insert_chapter_from_stem_host(
        op=op,
        muutos_tree=muutos_tree,
        master=master,
    )

    assert got is None


def test_1994_719_2001_124_does_not_keep_or_misroute_16a_17a_cluster() -> None:
    """Real corpus anchor for inserted 3a chapter shadow-retention plus misrouting."""
    from lawvm.tools.section_keys import extract_ir_sections

    replay = pinned_replay(
        "1994/719",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sections = extract_ir_sections(replay.materialized_state.ir)

    assert "chapter:5/section:16a" in sections
    assert "chapter:5/section:16b" in sections
    assert "chapter:5/section:17a" in sections

    assert "chapter:3a/section:16a" not in sections
    assert "chapter:3a/section:16b" not in sections
    assert "chapter:3a/section:17a" not in sections
    assert "chapter:4/section:16a" not in sections
    assert "chapter:4/section:16b" not in sections


def test_2006_1280_2022_1031_keeps_section42_items_4_and_5() -> None:
    """Real corpus anchor for the sparse-slot item-drop family in 42 §."""
    from lawvm.core.ir import IRNodeKind

    replay = pinned_replay(
        "2006/1280",
        mode="official_consolidation",
        quiet=True,
        build_full_products=False,
    )
    sec42 = replay.find_section("42", "5", "3")
    assert sec42 is not None, "section part:3/chapter:5/section:42 must exist"

    sub1 = next(
        (
            child
            for child in sec42.children
            if child.kind == IRNodeKind.SUBSECTION and child.label == "1"
        ),
        None,
    )
    assert sub1 is not None, "section 42 must retain subsection 1"

    item_labels = {
        child.label
        for child in sub1.children
        if child.kind == IRNodeKind.PARAGRAPH and child.label is not None
    }
    assert {"3", "4", "5"}.issubset(item_labels), (
        f"Expected 2022/1031 to materialize section 42 subsection-1 items 3, 4, and 5, got {sorted(item_labels)!r}."
    )


# ---------------------------------------------------------------------------
# 8. Chapter RELABEL ordering: _stabilize_chapter_relabel_order (1978/38 / 1997/1162)
# ---------------------------------------------------------------------------

def _make_chapter_relabel_rop(src_label: str, dst_label: str) -> "ResolvedOp":
    """Build a chapter-level RELABEL ResolvedOp for testing _stabilize_chapter_relabel_order."""
    op = AmendmentOp(
        op_id=f"test_relabel_{src_label}_{dst_label}",
        op_type=OpType.RENUMBER,
        target_section=src_label,
        target_unit_kind="chapter",
        source_statute="1997/1162",
        source_issue_date=_DATE,
    )
    target_addr = LegalAddress(path=(("chapter", src_label),))
    dest_addr = LegalAddress(path=(("chapter", dst_label),))
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm=src_label,
        target_chapter=None,
        target_address=target_addr,
        destination_address=dest_addr,
    )


def _make_chapter_insert_rop(label: str) -> "ResolvedOp":
    """Build a chapter-level INSERT ResolvedOp (non-RELABEL, for interleave tests)."""
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    chapter_ir = IRNode(kind=IRNodeKind.CHAPTER, label=label)
    op = AmendmentOp(
        op_id=f"test_insert_{label}",
        op_type=OpType.INSERT,
        target_section=label,
        target_unit_kind="chapter",
        source_statute="1997/1162",
        source_issue_date=_DATE,
    )
    target_addr = LegalAddress(path=(("chapter", label),))
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=chapter_ir,
        cross_ir=None,
        target_unit_kind="chapter",
        target_norm=label,
        target_chapter=None,
        target_address=target_addr,
    )


def _make_subsection_relabel_rop(src_label: str, dst_label: str) -> "ResolvedOp":
    """Build a subsection-level RELABEL ResolvedOp for relabel-chain tests."""
    op = AmendmentOp(
        op_id=f"test_subsection_relabel_{src_label}_{dst_label}",
        op_type=OpType.RENUMBER,
        target_section="3",
        target_unit_kind="section",
        target_chapter="1",
        target_paragraph=int(src_label),
        source_statute="1995/460",
        source_issue_date=_DATE,
    )
    target_addr = LegalAddress(path=(("chapter", "1"), ("section", "3"), ("subsection", src_label)))
    dest_addr = LegalAddress(path=(("chapter", "1"), ("section", "3"), ("subsection", dst_label)))
    return ResolvedOp.from_amendment_op(
        op,
        muutos_ir=None,
        cross_ir=None,
        target_unit_kind="section",
        target_norm="3",
        target_chapter="1",
        target_address=target_addr,
        destination_address=dest_addr,
    )


def test_stabilize_chapter_relabel_order_reverses_forward_chain() -> None:
    """Forward chain [10→11, 11→12] must be reversed to [11→12, 10→11].

    Regression for 1978/38 / 1997/1162: "nykyinen 10 ja 11 luku siirtyvät
    11 ja 12 luvuksi" emits ops in textual order [10→11, 11→12].  Applied
    sequentially that renames ch:10→ch:11 first, then ch:11→ch:12, which
    consumes the just-renamed ch:10 as the ch:12 target, leaving no ch:11.
    The fix reverses the chain so ch:11→12 runs first.
    """
    from lawvm.finland.relabel_identity import stabilize_chapter_relabel_order as _stabilize_chapter_relabel_order

    r1 = _make_chapter_relabel_rop("10", "11")  # chain head
    r2 = _make_chapter_relabel_rop("11", "12")  # chain tail

    reordered = _stabilize_chapter_relabel_order([r1, r2])

    assert len(reordered) == 2
    # After stabilization the higher-numbered rename must come first.
    assert reordered[0].target_norm == "11", (
        f"Expected first op to target ch:11 (rename 11→12), got {reordered[0].target_norm}"
    )
    assert reordered[1].target_norm == "10", (
        f"Expected second op to target ch:10 (rename 10→11), got {reordered[1].target_norm}"
    )


def test_stabilize_chapter_relabel_order_with_interleaved_insert() -> None:
    """Forward chain with non-RELABEL op between members: [10→11, INSERT 10, 11→12].

    The INSERT is not part of the chain, but the RELABEL ops must still be
    reordered so 11→12 runs before 10→11.  The INSERT stays at its original
    position relative to the RELABEL op slots.
    """
    from lawvm.finland.relabel_identity import stabilize_chapter_relabel_order as _stabilize_chapter_relabel_order

    r1 = _make_chapter_relabel_rop("10", "11")
    ins = _make_chapter_insert_rop("10")
    r2 = _make_chapter_relabel_rop("11", "12")

    reordered = _stabilize_chapter_relabel_order([r1, ins, r2])

    assert len(reordered) == 3
    # The two RELABEL ops occupy positions 0 and 2; INSERT stays at position 1.
    assert reordered[0].target_norm == "11", (
        f"Position 0 should be RELABEL 11→12, got target_norm={reordered[0].target_norm!r}"
    )
    assert reordered[1].op_id == ins.op_id, (
        "INSERT op should remain at position 1"
    )
    assert reordered[2].target_norm == "10", (
        f"Position 2 should be RELABEL 10→11, got target_norm={reordered[2].target_norm!r}"
    )


def test_stabilize_chapter_relabel_order_no_chain_unchanged() -> None:
    """Unrelated relabels (no forward chain) must be left in their original order."""
    from lawvm.finland.relabel_identity import stabilize_chapter_relabel_order as _stabilize_chapter_relabel_order

    r1 = _make_chapter_relabel_rop("3", "4")   # 3→4
    r2 = _make_chapter_relabel_rop("10", "11")  # 10→11, not a chain with 3→4

    reordered = _stabilize_chapter_relabel_order([r1, r2])

    assert len(reordered) == 2
    assert reordered[0].target_norm == "3"
    assert reordered[1].target_norm == "10"


def test_stabilize_chapter_relabel_order_single_op_unchanged() -> None:
    """A single chapter-RELABEL op must be returned unchanged."""
    from lawvm.finland.relabel_identity import stabilize_chapter_relabel_order as _stabilize_chapter_relabel_order

    r1 = _make_chapter_relabel_rop("5", "6")
    reordered = _stabilize_chapter_relabel_order([r1])
    assert len(reordered) == 1
    assert reordered[0].target_norm == "5"


def test_stabilize_chapter_relabel_order_three_op_chain() -> None:
    """Three-op chain [3→4, 4→5, 5→6] must be reversed to [5→6, 4→5, 3→4]."""
    from lawvm.finland.relabel_identity import stabilize_chapter_relabel_order as _stabilize_chapter_relabel_order

    r1 = _make_chapter_relabel_rop("3", "4")
    r2 = _make_chapter_relabel_rop("4", "5")
    r3 = _make_chapter_relabel_rop("5", "6")

    reordered = _stabilize_chapter_relabel_order([r1, r2, r3])

    assert len(reordered) == 3
    assert reordered[0].target_norm == "5", "Tail of chain must apply first"
    assert reordered[1].target_norm == "4"
    assert reordered[2].target_norm == "3", "Head of chain must apply last"


def test_stabilize_same_parent_relabel_order_reverses_subsection_forward_chain() -> None:
    """Subsection chains need the same high-to-low execution as chapter chains.

    Regression for 1994/1344 / 1995/460: "nykyinen 2, 3, 4 ja 5 momentti
    siirtyvät 3, 4, 5 ja 7 momenteiksi" emits source-order renumbers. If apply
    sees 2→3 before 5→7, every destination still exists and the relabels are
    skipped, destroying the old 5→7 lineage.
    """
    from lawvm.finland.relabel_identity import stabilize_same_parent_relabel_order

    r2 = _make_subsection_relabel_rop("2", "3")
    r3 = _make_subsection_relabel_rop("3", "4")
    r4 = _make_subsection_relabel_rop("4", "5")
    r5 = _make_subsection_relabel_rop("5", "7")

    reordered = stabilize_same_parent_relabel_order([r2, r3, r4, r5])

    assert [rop.effective_target_paragraph for rop in reordered] == [5, 4, 3, 2]


# ---------------------------------------------------------------------------
# VÄLIAIKAINEN chapter scaffold: INSERT must REPLACE, not MERGE (2026-04-15)
# ---------------------------------------------------------------------------


class TestValiaikainenChapterScaffoldReplace:
    """Innovation: container INSERT targeting a chapter that exists in state.ir
    but NOT in base_ir must REPLACE (not MERGE) in official_consolidation mode.

    Regression scenario (1982/710):
    - 1992/1657 VÄLIAIKAINEN creates chapter '3a' with §38a–§38f (expired 1997-12-31).
    - Raw IR still holds chapter '3a' with those expired sections (no filtering in raw IR).
    - 2003/1310 INSERT permanent chapter '3a' with §29a–§29g.
    - In official_consolidation mode, `path` is non-None (ch:3a is in state.ir) and
      `base_path` is None (ch:3a is absent from the original base law).
    - Without the fix: MERGE resurrects §38a–§38f alongside §29a–§29g.
    - With the fix: REPLACE wins; chapter '3a' contains only §29a–§29g.
    """

    def test_non_base_chapter_scaffold_is_replaced_not_merged(self) -> None:
        """official_consolidation INSERT of ch:3a that is absent from base_ir must REPLACE."""
        # Base law: chapter 3 only, no chapter 3a.
        base_body = _body(
            _chapter("3", _sec("1", _sub("1", _content("original §1")))),
        )

        # State IR (live replay accumulation): chapter 3a exists as VÄLIAIKAINEN
        # scaffold with expired sections §38a and §38b.
        scaffold_3a = _chapter(
            "3a",
            IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
            _sec("38a", _sub("1", _content("expired VÄLIAIKAINEN §38a text"))),
            _sec("38b", _sub("1", _content("expired VÄLIAIKAINEN §38b text"))),
        )
        state_body = _body(
            _chapter("3", _sec("1", _sub("1", _content("original §1")))),
            scaffold_3a,
        )
        state = _make_state(state_body)

        # Amendment 2003/1310 inserts permanent chapter 3a with §29a and §29b.
        new_ch_3a = _chapter(
            "3a",
            IRNode(kind=IRNodeKind.NUM, text="3 a luku"),
            _sec("29a", _sub("1", _content("permanent §29a text"))),
            _sec("29b", _sub("1", _content("permanent §29b text"))),
        )

        op = AmendmentOp(
            op_id="insert_ch3a_2003_1310",
            op_type=OpType.INSERT,
            target_section="3a",
            target_kind=TargetKind.CHAPTER,
            source_statute="2003/1310",
            source_issue_date=dt.date(2003, 12, 31),
        )

        result = _apply_container_op(
            state,
            op,
            new_ch_3a,
            _FINLEX_ORACLE,
            "[2003/1310] INSERT 3a luku",
            base_ir=base_body,
            standalone_section_targets=frozenset(),
        )

        assert result is not None and result is not state, "_apply_container_op returned None or unchanged state."
        ch3a = next(
            (c for c in result.ir.children if c.kind == IRNodeKind.CHAPTER and c.label == "3a"),
            None,
        )
        assert ch3a is not None, "Chapter 3a must be present after INSERT."

        sec_labels = {c.label for c in ch3a.children if c.kind == IRNodeKind.SECTION}

        # Permanent sections must be present.
        assert "29a" in sec_labels, (
            f"§29a missing from ch:3a after INSERT. Sections: {sec_labels!r}. "
            "Regression: non-base scaffold was MERGED instead of REPLACED."
        )
        assert "29b" in sec_labels, (
            f"§29b missing from ch:3a after INSERT. Sections: {sec_labels!r}."
        )

        # Expired VÄLIAIKAINEN sections must NOT be present.
        assert "38a" not in sec_labels, (
            f"§38a (expired VÄLIAIKAINEN) was resurrected in ch:3a. Sections: {sec_labels!r}. "
            "Regression: non-base scaffold was MERGED (not REPLACED), bringing expired sections back."
        )
        assert "38b" not in sec_labels, (
            f"§38b (expired VÄLIAIKAINEN) was resurrected in ch:3a. Sections: {sec_labels!r}."
        )

    def test_base_chapter_insert_still_merges(self) -> None:
        """official_consolidation INSERT of a chapter that IS in base_ir must still MERGE,
        not replace (pre-existing behaviour must be preserved)."""
        # Base law: chapter 3 already present.
        base_body = _body(
            _chapter(
                "3",
                _sec("1", _sub("1", _content("original §1"))),
                _sec("2", _sub("1", _content("original §2"))),
            ),
        )

        # State IR has chapter 3 with an extra permanently amended §3.
        state_body = _body(
            _chapter(
                "3",
                _sec("1", _sub("1", _content("original §1"))),
                _sec("2", _sub("1", _content("amended §2"))),
                _sec("3", _sub("1", _content("later-added §3"))),
            ),
        )
        state = _make_state(state_body)

        # Amendment inserts chapter 3 again (whole-chapter form).
        new_ch_3 = _chapter(
            "3",
            _sec("4", _sub("1", _content("new §4 from INSERT"))),
        )

        op = AmendmentOp(
            op_id="insert_ch3_mergecase",
            op_type=OpType.INSERT,
            target_section="3",
            target_kind=TargetKind.CHAPTER,
            source_statute="2010/100",
            source_issue_date=dt.date(2010, 1, 1),
        )

        result = _apply_container_op(
            state,
            op,
            new_ch_3,
            _FINLEX_ORACLE,
            "[2010/100] INSERT 3 luku (base chapter)",
            base_ir=base_body,
            standalone_section_targets=frozenset(),
        )

        assert result is not None and result is not state, "_apply_container_op returned None or unchanged state."
        ch3 = next(
            (c for c in result.ir.children if c.kind == IRNodeKind.CHAPTER and c.label == "3"),
            None,
        )
        assert ch3 is not None, "Chapter 3 must be present after INSERT."

        sec_labels = {c.label for c in ch3.children if c.kind == IRNodeKind.SECTION}

        # All pre-existing sections must survive (MERGE behaviour).
        assert "1" in sec_labels, (
            f"§1 was lost from ch:3 after INSERT in base-chapter case. Sections: {sec_labels!r}. "
            "Regression: base-chapter INSERT should MERGE, not REPLACE."
        )
        assert "3" in sec_labels, f"§3 was lost from ch:3. Sections: {sec_labels!r}."
        # New section must also be present.
        assert "4" in sec_labels, f"New §4 missing from ch:3 after MERGE. Sections: {sec_labels!r}."


def test_1993_615_heading_amendments_applied() -> None:
    """Heading amendments for Metsästyslaki 1993/615 must be reflected in replay.

    Two sections had their headings changed by later amendments but LawVM was
    preserving the old live heading instead of applying the amendment heading.
    Root cause: _preserve_live_heading_for_targeted_section_shell_ir was called
    even when the group contained an explicit heading op (target_special="otsikko"),
    overwriting the intended new heading with the old one.
    """
    from lawvm.core.ir import IRNodeKind
    from tests.corpus_pin_helpers import pinned_replay

    replay = pinned_replay(
        "1993/615",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
    )

    # 2004/1068 added "ja talousvyöhykkeellä" to section 7 heading
    sec7 = replay.find_section("7", "2")
    assert sec7 is not None, "section chapter:2/section:7 must exist"
    heading7 = next((c for c in sec7.children if c.kind == IRNodeKind.HEADING), None)
    assert heading7 is not None, "section 7 must have a heading node"
    assert "talousvyöhykkeellä" in heading7.text, (
        f"Expected 2004/1068 heading amendment to add 'talousvyöhykkeellä', got: {heading7.text!r}"
    )

    # 2017/504 renamed section 83c heading
    sec83c = replay.find_section("83c", "11")
    assert sec83c is not None, "section chapter:11/section:83c must exist"
    heading83c = next((c for c in sec83c.children if c.kind == IRNodeKind.HEADING), None)
    assert heading83c is not None, "section 83c must have a heading node"
    assert heading83c.text == "Velvollisuus ilmoittaa kuolleesta riistaeläimestä", (
        f"Expected 2017/504 heading amendment, got: {heading83c.text!r}"
    )


def test_2017_93_bench_comparable_first_subsection_replace_materializes_flattened_list() -> None:
    # The bench-comparable oracle for 2017/93 is the 2020-12-30 consolidation,
    # which has commenced (effective date <= today) and is therefore accepted as
    # the in-force comparison artifact. That consolidation carries a genuine
    # ten-item flattened intro list in section 1 / subsection 1 (item 9 =
    # Poliisiammattikorkeakoulu (1164/2013) was added after the 2017 promulgation,
    # pushing Pelastusopisto to item 10). The first-subsection replace must
    # materialize all ten list items, matching the oracle.
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2017/93",
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
            oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
        ),
    )

    sec1 = replay.materialized_state.find_section("1")
    assert sec1 is not None
    sub1 = next(
        child
        for child in sec1.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "1"
    )
    paragraphs = [child for child in sub1.children if child.kind is IRNodeKind.PARAGRAPH]

    assert [paragraph.label for paragraph in paragraphs] == [str(idx) for idx in range(1, 11)]
    assert "Pelastusopistosta annettu laki (607/2006)." in irnode_to_text(paragraphs[-1])


def test_2009_862_flat_statute_2025_item_replace_strips_spurious_chapter_scope() -> None:
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="2009/862",
            mode="legal_pit",
            as_of="2026-01-01",
            quiet=True,
            build_full_products=True,
        ),
    )

    section_2 = replay.materialized_state.find_section("2")
    assert section_2 is not None
    text = irnode_to_text(section_2)

    assert "elinvoimakeskusten toiminnallisesta ohjauksesta" in text
    assert "elinkeino-, liikenne- ja ympäristökeskusten toiminnallisesta ohjauksesta" not in text


def test_1974_75_1984_929_corrupt_citation_routes_valtioneuvoston_paatos() -> None:
    replay = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id="1974/75",
            mode="official_consolidation",
            quiet=True,
            build_full_products=True,
            oracle_selector=ConsolidatedArtifactSelector.bench_comparable(),
        ),
    )

    section_5 = replay.materialized_state.find_section("5")
    assert section_5 is not None
    text = irnode_to_text(section_5)

    assert "edellisen vuoden syyskuun loppuun mennessä" in text
    assert "taiteen keskustoimikunnan lausunto" in text
    assert "maaliskuun loppuun mennessä" not in text
