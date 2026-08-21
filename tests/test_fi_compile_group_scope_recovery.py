from dataclasses import dataclass, fields

import pytest
from typing import Any, cast
from lxml import etree

from lawvm.core.compile_result import StrictProfile
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    StructuralAction,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.phase_result import PhaseResult
from lawvm.core.semantic_types import FacetKind, IRNodeKind, TextPatchKindEnum
from lawvm.core.temporal import ActivationRule, IMMEDIATE_KIND
from lawvm.finland import compile_amendment as compile_amendment_module
from lawvm.finland import compile_group as compile_group_module
from lawvm.finland import frontend_compile as frontend_compile_module
from lawvm.finland.compile_amendment import compile_amendment_ops
from lawvm.finland.compile_group import compile_group_typed
from lawvm.finland.compile_group_boundary import CompileGroupRequest, CompileGroupSinks
from lawvm.finland.compile_group_observation import (
    FinlandCompileGroupObservationProfile,
    FinlandCompileGroupObservationRequest,
    FinlandCompileGroupTerminalCode,
    FinlandCompileGroupTerminalObservation,
    build_group_observation_context,
)
from lawvm.finland.compile_group_scope_recovery import (
    CompileGroupScopeRecoveryRequest,
    CompileGroupScopeRecoveryResult,
    _group_has_explicit_chapter_scope,
    resolve_compile_group_scope_recovery as _resolve_compile_group_scope_recovery,
    resolve_compile_group_scope_recovery,
)
from lawvm.finland.elaborated_group import ElaboratedGroup
from lawvm.finland.ops import (
    OpType,
    AmendmentOp,
    get_replay_profile,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.target_selector_codec import TargetSelectorCodecV1
from lawvm.finland.target_selector_facades import fi_chapter_target, fi_section_target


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


def _target_item(op: AmendmentOp) -> str | None:
    return next(
        (
            segment.label
            for segment in op.target_selector.relative_path
            if segment.kind == "item"
        ),
        None,
    )


def test_scope_recovery_target_projection_uses_typed_selector_without_legacy_codec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    op = AmendmentOp(
        op_id="typed_scope_recovery",
        op_type=OpType.REPLACE,
        **fi_section_target("159", chapter="7"),
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="7",
        ),
        source_statute="2019/371",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("scope recovery must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert _group_has_explicit_chapter_scope([op])
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><chapter><num>7 luku</num><section><num>159 §</num></section></chapter></body>
        </act>
        """
    )
    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=ReplayState(
                ir=IRNode(
                    kind=IRNodeKind.BODY,
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="7",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="159"),),
                        ),
                    ),
                )
            ),
            target_unit_kind="section",
            target_norm="159",
            target_chapter="7",
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=None,
        )
    )
    assert result.output.effective_target_chapter == "7"


def test_compile_amendment_reuses_exact_scope_recovery_for_shadow_pruning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production compiler owns one recovery result per unsplit group."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="53"),),
                ),
            ),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>5 luku</num>
              <section>
                <num>53 §</num>
                <subsection><content><p>Updated.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="replace_53",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="53",
        target_chapter="5",
        source_statute="2010/1357",
        lo=LegalOperation(
            op_id="replace_53",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "5"), ("section", "53"))),
            payload=IRNode(kind=IRNodeKind.SECTION, label="53"),
        ),
    )
    calls = 0

    def wrapped(request):
        nonlocal calls
        calls += 1
        return _resolve_compile_group_scope_recovery(request)

    monkeypatch.setattr(
        compile_amendment_module,
        "resolve_compile_group_scope_recovery",
        wrapped,
    )
    monkeypatch.setattr(
        compile_group_module,
        "resolve_compile_group_scope_recovery",
        wrapped,
    )

    compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(source),
        "muutetaan 5 luvun 53 § seuraavasti:",
        "legal_pit",
    )

    assert calls == 1


def test_normalization_reuses_exact_source_body_part_scope_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production normalizer memoizes repeated typed scope completion."""
    tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <part>
              <num>II OSA</num>
              <chapter>
                <num>5 luku</num>
                <section><num>53 §</num><content><p>Uusi.</p></content></section>
              </chapter>
            </part>
          </body>
        </act>
        """
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="5",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="53"),),
                        ),
                    ),
                ),
            ),
        )
    )
    source_model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")
    original = AmendmentSourceModel.body_section_wrapper_scope
    calls = 0

    def wrapped(
        self: AmendmentSourceModel,
        target_norm: str,
        *,
        target_chapter: str | None = None,
    ) -> tuple[str | None, str | None] | None:
        nonlocal calls
        calls += 1
        return original(self, target_norm, target_chapter=target_chapter)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "body_section_wrapper_scope",
        wrapped,
    )
    phase = frontend_compile_module.normalize_and_compile_ops(
        "muutetaan 5 luvun 53 § seuraavasti: muutetaan 5 luvun 53 § seuraavasti:",
        tree,
        master,
        "2000/1",
        "",
        False,
        source_model=source_model,
    )

    assert calls == 1
    assert len(phase.output) == 1
    assert _target_part(phase.output[0]) == "2"
    assert _target_chapter(phase.output[0]) == "5"


@pytest.mark.parametrize(
    "strict_profile",
    [None, default_finland_strict_profile()],
    ids=("permissive", "strict"),
)
def test_inserted_body_wrapper_does_not_override_typed_same_amendment_stem_owner(
    strict_profile: StrictProfile | None,
) -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="48"),),
                ),
            ),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>3 b luku</num>
              <section><num>29 e §</num><content><p>Owned member.</p></content></section>
              <section><num>48 §</num><content><p>Foreign stem payload.</p></content></section>
              <section><num>48 a §</num><content><p>Foreign suffix payload.</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem_scope = ScopeConfidence(
        tag="chapter_scope_from_unique_live_section",
        source=ScopeResolutionSource.LIVE_UNIQUE_SECTION,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="5",
    )
    suffix_scope = ScopeConfidence(
        tag="chapter_scope_from_same_amendment_stem",
        source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
        confidence=ScopeResolutionConfidence.INFERRED,
        resolved_chapter="5",
    )
    stem = AmendmentOp(
        op_id="replace_48",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="48",
        target_chapter="5",
        scope_confidence=stem_scope,
        source_statute="2010/1357",
        lo=LegalOperation(
            op_id="replace_48",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "5"), ("section", "48"))),
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_48a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="48a",
        target_chapter="5",
        scope_confidence=suffix_scope,
        source_statute="2010/1357",
        lo=LegalOperation(
            op_id="insert_48a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "48a"))),
        ),
    )
    chapter_insert = AmendmentOp(
        op_id="insert_3b",
        op_type=OpType.INSERT,
        **fi_chapter_target("3b"),
        source_statute="2010/1357",
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="48a",
            target_chapter="5",
            target_part=None,
            group_ops=[suffix],
            inserted_chapter_labels={"3b"},
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=strict_profile,
            amendment_group_ops=(stem, suffix, chapter_insert),
        )
    )

    assert result.output.effective_target_chapter == "5"
    assert _target_chapter(result.output.group_ops[0]) == "5"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "5"),
        ("section", "48a"),
    )
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_WITHHELD_STEM_OWNER"
    ]
    assert result.findings()[0].detail["stem_op_id"] == "replace_48"


@pytest.mark.parametrize(
    "strict_profile",
    [None, default_finland_strict_profile()],
    ids=("permissive", "strict"),
)
def test_exact_pseudo_chapter_scope_overrides_inserted_stem_fallback(
    strict_profile: StrictProfile | None,
) -> None:
    """An inserted, explicitly scoped stem owns its pseudo-chapter children."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="7", children=()),),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>7 luku</num>
              <section><num>7 a luku</num><heading>New subchapter</heading></section>
              <section><num>53 §</num><content><p>Stem.</p></content></section>
              <section><num>53 a §</num><content><p>Suffix.</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    stem = AmendmentOp(
        op_id="insert_53",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="53",
        target_chapter="7",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="7",
        ),
        source_statute="1996/473",
        lo=LegalOperation(
            op_id="insert_53",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7"), ("section", "53"))),
        ),
    )
    suffix = AmendmentOp(
        op_id="insert_53a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="53a",
        target_chapter="7",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_same_amendment_stem",
            source=ScopeResolutionSource.EXPLICIT_SCOPE_REWRITE,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="7",
        ),
        source_statute="1996/473",
        lo=LegalOperation(
            op_id="insert_53a",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7"), ("section", "53a"))),
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="53a",
            target_chapter="7",
            target_part=None,
            group_ops=[suffix],
            inserted_chapter_labels={"7a"},
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=strict_profile,
            amendment_group_ops=(stem, suffix),
        )
    )

    assert result.output.effective_target_chapter == "7a"
    assert _target_chapter(result.output.group_ops[0]) == "7a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "7a"),
        ("section", "53a"),
    )
    correction = next(
        finding
        for finding in result.findings()
        if finding.kind == "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    )
    assert correction.detail["stem_scope_overrides"] == (
        "typed_pseudo_chapter_exact_section"
    )
    assert not any(
        finding.kind == "LOWER.BODY_CHAPTER_INSERT_SCOPE_WITHHELD_STEM_OWNER"
        for finding in result.findings()
    )


def test_inserted_body_chapter_scopes_following_child_section_insert() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="25"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 a luku</num>
              <section>
                <num>25 §</num>
                <heading>Tarkemmat säännökset, määräykset ja ohjeet</heading>
                <hcontainer name="omission"/>
                <subsection><content><p>uusi 2 momentti</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    heading_op = AmendmentOp(
        op_id="replace_25_heading",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="25",
        target_chapter="6",
        target_special="otsikko",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_preamble",
            source=ScopeResolutionSource.PREAMBLE,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="6",
        ),
        scope_provenance_tags=("chapter_scope_from_preamble",),
        source_statute="1998/4",
        lo=LegalOperation(
            op_id="replace_25_heading",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "6"), ("section", "25")), special=FacetKind.HEADING),
            payload=None,
        ),
    )
    insert_op = AmendmentOp(
        op_id="insert_25_subsec_2",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="25",
        target_chapter="6",
        target_paragraph=2,
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_preamble",
            source=ScopeResolutionSource.PREAMBLE,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="6",
        ),
        scope_provenance_tags=("chapter_scope_from_preamble",),
        source_statute="1998/4",
        lo=LegalOperation(
            op_id="insert_25_subsec_2",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("chapter", "6"), ("section", "25"), ("subsection", "2"))
            ),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="25",
            target_chapter="6",
            target_part=None,
            group_ops=[heading_op, insert_op],
            inserted_chapter_labels={"6a"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "6a"
    assert [_target_chapter(op) for op in result.output.group_ops] == ["6a", "6a"]
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "6a"), ("section", "25"))
    assert result.output.group_ops[1].lo is not None
    assert result.output.group_ops[1].lo.target.path == (
        ("chapter", "6a"),
        ("section", "25"),
        ("subsection", "2"),
    )
    # The group carries a descendant-scoped REPLACE (the §25 heading replace), so
    # the descendant-scope phase (added by a sibling change "Guard FI sparse slot
    # ownership") is the precise owner of the body-chapter rebind and emits
    # BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION. The insert-scope phase abstains for
    # descendant-replace-bearing groups; the scope correction itself (6 -> 6a, with
    # both ops repathed) is unchanged. Pre-split this case fell to the generic
    # insert-scope finding.
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION"
    ]


def test_source_body_part_scope_is_promoted_when_chapter_already_matches() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="13a",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="147"),),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <part>
              <num>II OSA</num>
              <chapter>
                <num>13 a luku</num>
                <section><num>148 §</num><content><p>uusi 148</p></content></section>
              </chapter>
            </part>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert_148",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="148",
        target_chapter="13a",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="13a",
        ),
        source_statute="2016/773",
        lo=LegalOperation(
            op_id="insert_148",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "13a"), ("section", "148"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="148",
            target_chapter="13a",
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_part == "2"
    assert result.output.effective_target_chapter == "13a"
    assert _target_part(result.output.group_ops[0]) == "2"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("part", "2"),
        ("chapter", "13a"),
        ("section", "148"),
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "DECLARED NON-GUARANTEE (2026-06-23 stale-vs-real triage). This synthetic "
        "case asserts source-body scope (chapter 13a) OVERRIDES the prior-repeal "
        "carry-forward reinstatement address (chapter 14). That hypothesis "
        "(feature `source_owned_body_scope_over_prior_repeal_address`) now has "
        "a real-corpus pull from 1993/1501 via 2016/773 §148, but is still "
        "contradicted by the official Finlex oracle: the real pinned_replay "
        "`test_replay_xml_1973_36_materializes_live_missing_sections` requires "
        "the live/carry-forward chapter to WIN for a reinstated section "
        "(1973/36 §27 stays in chapter 4), which makes the live-target gate "
        "load-bearing. A broad 2026-06-24 source-body override experiment fixed "
        "part of 1993/1501 but caused full-bench Levenshtein regressions. "
        "Re-enable source-body override ONLY with a signal that distinguishes "
        "it from the 1973/36 case and passes full bench. strict=True so this "
        "flips loud the moment such a discriminator lands."
    ),
)
def test_source_body_scope_overrides_prior_repeal_reinstatement_address() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="14",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="148"),),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <part>
              <num>II OSA</num>
              <chapter>
                <num>13 a luku</num>
                <section><num>148 §</num><content><p>uusi 148</p></content></section>
              </chapter>
            </part>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert_148",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="148",
        target_part="2",
        target_chapter="14",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="14",
        ),
        witness_rule_id="fi_reinstated_section_scope_from_prior_repeal_address",
        source_statute="2016/773",
        lo=LegalOperation(
            op_id="insert_148",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("part", "2"), ("chapter", "14"), ("section", "148"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="148",
            target_chapter="14",
            target_part="2",
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_part == "2"
    assert result.output.effective_target_chapter == "13a"
    assert _target_part(result.output.group_ops[0]) == "2"
    assert _target_chapter(result.output.group_ops[0]) == "13a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("part", "2"),
        ("chapter", "13a"),
        ("section", "148"),
    )


def test_source_body_chapter_with_heading_overrides_live_stem_insert_scope() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="6",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="147"),),
                        ),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.PART,
                    label="2",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="13a",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="147"),),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <part>
              <num>II OSA</num>
              <chapter>
                <num>13 a luku</num>
                <section><num>147 §</num><content><p>uusi 147</p></content></section>
                <section><num>147 a §</num><content><p>uusi 147 a</p></content></section>
              </chapter>
            </part>
          </body>
        </act>
        """
    )
    heading_op = AmendmentOp(
        op_id="replace_13a_heading",
        op_type=OpType.REPLACE,
        **fi_chapter_target("13a", special_raw="otsikko"),
        source_statute="2016/773",
    )
    op = AmendmentOp(
        op_id="insert_147a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="147a",
        target_chapter="6",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="6",
        ),
        source_statute="2016/773",
        lo=LegalOperation(
            op_id="insert_147a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "6"), ("section", "147a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="147a",
            target_chapter="6",
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
            amendment_group_ops=(heading_op, op),
        )
    )

    assert result.output.effective_target_part == "2"
    assert result.output.effective_target_chapter == "13a"
    assert _target_part(result.output.group_ops[0]) == "2"
    assert _target_chapter(result.output.group_ops[0]) == "13a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("part", "2"),
        ("chapter", "13a"),
        ("section", "147a"),
    )


def test_heading_insert_prefers_unique_live_section_over_stale_body_wrapper() -> None:
    """A heading facet follows the existing typed section identity."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="11",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="53"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="12",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="55"),),
                ),
            ),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>10 luku</num>
              <section><num>53 §</num><content><p>53</p></content></section>
              <section><num>55 §</num><heading>Voimaantulo</heading></section>
            </chapter>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert_55_heading",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="55",
        target_chapter="12",
        target_special="otsikko",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="12",
        ),
        source_statute="2004/1172",
        lo=LegalOperation(
            op_id="insert_55_heading",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("chapter", "12"), ("section", "55")),
                special=FacetKind.HEADING,
            ),
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="55",
            target_chapter="12",
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=None,
            amendment_group_ops=(op,),
        )
    )

    assert result.output.effective_target_chapter == "12"
    assert _target_chapter(result.output.group_ops[0]) == "12"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "12"),
        ("section", "55"),
    )
    assert result.findings() == ()


def test_heading_insert_does_not_choose_duplicate_live_section_by_sibling_distance() -> None:
    """Duplicate live labels remain unresolved instead of being hijacked."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="11",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="55"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="12",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="55"),),
                ),
            ),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><chapter><num>10 luku</num>
            <section><num>54 §</num><content><p>54</p></content></section>
            <section><num>55 §</num><heading>Voimaantulo</heading></section>
          </chapter></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert_55_heading_ambiguous",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="55",
        target_chapter="12",
        target_special="otsikko",
        source_statute="2004/1172",
        lo=LegalOperation(
            op_id="insert_55_heading_ambiguous",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("chapter", "12"), ("section", "55")),
                special=FacetKind.HEADING,
            ),
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="55",
            target_chapter="12",
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=None,
            amendment_group_ops=(op,),
        )
    )

    assert result.output.effective_target_chapter == "12"
    assert _target_chapter(result.output.group_ops[0]) == "12"
    assert result.findings() == ()


def test_pseudo_marker_body_chapter_scopes_following_child_section_insert() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="53"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>7 luku</num>
              <section>
                <num>7 a luku</num>
                <heading>Tuontiluvat</heading>
              </section>
              <section>
                <num>53 a §</num>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_53a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="53a",
        target_chapter="7",
        source_statute="1996/473",
        lo=LegalOperation(
            op_id="insert_53a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7"), ("section", "53a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="53a",
            target_chapter="7",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels={"7a"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "7a"
    assert _target_chapter(result.output.group_ops[0]) == "7a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "7a"), ("section", "53a"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    ]


def test_compile_amendment_uses_pseudo_marker_chapter_as_inserted_scope() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="53"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>7 luku</num>
              <section>
                <num>7 a luku</num>
                <heading>Tuontiluvat</heading>
              </section>
              <section>
                <num>53 a §</num>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="insert_53a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="53a",
        target_chapter="7",
        source_statute="1996/473",
        lo=LegalOperation(
            op_id="insert_53a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "7"), ("section", "53a"))),
            payload=None,
        ),
    )

    result = compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(muutos_tree),
        "lisätään asetukseen uusi 53 a § seuraavasti:",
        "legal_pit",
    )

    assert len(result.output) == 1
    resolved = result.output[0]
    assert resolved.resolved_target_scope_view.target_chapter == "7a"
    assert resolved.resolved_target_address is not None
    assert resolved.resolved_target_address.path == (("chapter", "7a"), ("section", "53a"))


def test_real_inserted_body_chapter_overrides_nonexplicit_family_target() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="37"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 luku</num>
              <section>
                <num>37 a §</num>
                <heading>Tietojen kirjaaminen tietokantaan</heading>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_37a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="37a",
        target_chapter="5",
        source_statute="2025/500",
        lo=LegalOperation(
            op_id="insert_37a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "37a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="37a",
            target_chapter="5",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels={"6"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "6"
    assert _target_chapter(result.output.group_ops[0]) == "6"
    assert result.output.group_ops[0].body_chapter_move_from == "5"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "6"), ("section", "37a"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    ]


def test_real_inserted_body_chapter_scopes_unscoped_section_insert_before_live_stem() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="15"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 a luku</num>
              <section>
                <num>15 a §</num>
                <heading>Varustautumiskorvaus</heading>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_15a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="15a",
        target_chapter=None,
        source_statute="2014/1020",
        lo=LegalOperation(
            op_id="insert_15a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "15a"),)),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="15a",
            target_chapter=None,
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels={"6a"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "6a"
    assert _target_chapter(result.output.group_ops[0]) == "6a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "6a"), ("section", "15a"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    ]


def test_inserted_subchapter_body_overrides_live_stem_scope_guess() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="15"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="7",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="18"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 a luku</num>
              <section>
                <num>15 a §</num>
                <heading>Varustautumiskorvaus</heading>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
              <section>
                <num>18 a §</num>
                <heading>Explicitly scoped elsewhere</heading>
                <subsection><content><p>Wrapper sibling.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_15a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="15a",
        target_chapter="6",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="6",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="2014/1020",
        lo=LegalOperation(
            op_id="insert_15a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "6"), ("section", "15a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="15a",
            target_chapter="6",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels={"6a"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "6a"
    assert _target_chapter(result.output.group_ops[0]) == "6a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "6a"), ("section", "15a"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    ]


def test_existing_letter_run_body_chapter_overrides_live_stem_scope_guess() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="70"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9b",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="70s"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>9 b luku</num>
              <section>
                <num>70 s §</num>
                <subsection><content><p>Live sibling context.</p></content></subsection>
              </section>
              <section>
                <num>70 t §</num>
                <subsection><content><p>New letter-run section.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_70t",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="70t",
        target_chapter="9",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="9",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="2005/896",
        lo=LegalOperation(
            op_id="insert_70t",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "9"), ("section", "70t"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="70t",
            target_chapter="9",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "9b"
    assert _target_chapter(result.output.group_ops[0]) == "9b"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "9b"), ("section", "70t"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION"
    ]


def test_mixed_body_chapter_wrapper_does_not_override_whole_section_replace_live_scope() -> None:
    """A broad source XML chapter wrapper is not scope authority for REPLACE."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="4",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="23"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="47"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="10",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="67"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="12",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="80"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>4 luku</num>
              <section><num>23 §</num><content><p>Chapter 4 text.</p></content></section>
              <section><num>47 §</num><content><p>Chapter 6 text.</p></content></section>
              <section><num>67 §</num><content><p>Chapter 10 text.</p></content></section>
              <section><num>80 §</num><content><p>Chapter 12 text.</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    replace_op = AmendmentOp(
        op_id="replace_67",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="67",
        target_chapter="4",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_carry_forward",
            source=ScopeResolutionSource.CARRY_FORWARD,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="4",
        ),
        scope_provenance_tags=("chapter_scope_carry_forward",),
        source_statute="2022/616",
        lo=LegalOperation(
            op_id="replace_67",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "4"), ("section", "67"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="67",
            target_chapter="4",
            target_part=None,
            group_ops=[replace_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "10"
    assert _target_chapter(result.output.group_ops[0]) == "10"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "10"), ("section", "67"))
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET"
    ]


@pytest.mark.parametrize(
    "strict_profile",
    [None, default_finland_strict_profile()],
    ids=("permissive", "strict"),
)
def test_typed_move_destination_is_not_rebound_to_native_live_section(
    strict_profile: StrictProfile | None,
) -> None:
    """A same-label move keeps its destination scope before materialization."""
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.PART,
                    label="4",
                    children=(
                        IRNode(
                            kind=IRNodeKind.CHAPTER,
                            label="11",
                            children=(IRNode(kind=IRNodeKind.SECTION, label="76"),),
                        ),
                    ),
                ),
            ),
        )
    )
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>11 a luku</num>
              <section><num>76 §</num><content><p>Moved body.</p></content></section>
            </chapter>
          </body>
        </act>
        """
    )
    destination = LegalAddress(path=(("chapter", "11a"),))
    move = AmendmentOp(
        op_id="move_76_to_11a",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="76",
        target_chapter="11a",
        move_clause_target_unit_kind="chapter",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="11a",
        ),
        source_statute="2019/108",
        lo=LegalOperation(
            op_id="move_76_to_11a",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "11a"), ("section", "76")),
            ),
            move_destination=destination,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="76",
            target_chapter="11a",
            target_part=None,
            group_ops=[move],
            inserted_chapter_labels={"11a"},
            source_model=AmendmentSourceModel.from_tree(source),
            strict_profile=strict_profile,
            johto=(
                "muutetaan sähkömarkkinalain 76 § ja siirretään se "
                "lakiin lisättävään 11 a lukuun"
            ),
        )
    )

    assert result.output.effective_target_chapter == "11a"
    assert _target_chapter(result.output.group_ops[0]) == "11a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "11a"),
        ("section", "76"),
    )
    assert result.output.group_ops[0].lo.move_destination == destination
    assert result.findings() == ()


def test_descendant_replace_retargets_to_body_owned_suffix_chapter() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2a",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="10b",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.SUBSECTION,
                                    label="1",
                                    children=(IRNode(kind=IRNodeKind.INTRO, text="old intro"),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 a luku</num>
              <section>
                <num>10 b §</num>
                <subsection>
                  <content><p>new intro:</p></content>
                  <paragraph><num>1)</num><content><p>carried item</p></content></paragraph>
                </subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    replace_intro_op = AmendmentOp(
        op_id="replace_10b_intro",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="10b",
        target_chapter="2",
        target_paragraph=1,
        target_special="johd",
        source_statute="2008/732",
        lo=LegalOperation(
            op_id="replace_10b_intro",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "2"), ("section", "10b"), ("subsection", "1")),
                special=FacetKind.INTRO,
            ),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="10b",
            target_chapter="2",
            target_part=None,
            group_ops=[replace_intro_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            johto="lisätään asetukseen uusi 9 b § ja sen edelle uusi 2 a luvun otsikko",
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "2a"
    assert result.output.surface_target_chapter == "2a"
    assert _target_chapter(result.output.group_ops[0]) == "2a"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "2a"),
        ("section", "10b"),
        ("subsection", "1"),
    )
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION"
    ]
    assert result.findings()[0].detail["body_chapter"] == "2a"


def test_existing_letter_run_body_chapter_needs_live_same_stem_sibling() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="70"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="9b",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="80s"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>9 b luku</num>
              <section>
                <num>70 t §</num>
                <subsection><content><p>New section without sibling witness.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_70t",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="70t",
        target_chapter="9",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="9",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="2005/896",
        lo=LegalOperation(
            op_id="insert_70t",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "9"), ("section", "70t"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="70t",
            target_chapter="9",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "9"
    assert _target_chapter(result.output.group_ops[0]) == "9"
    assert result.findings() == ()


def test_real_inserted_body_chapter_does_not_override_explicit_source_chapter() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="37"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 luku</num>
              <section>
                <num>37 a §</num>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_37a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="37a",
        target_chapter="5",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="5",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute="test/1",
        lo=LegalOperation(
            op_id="insert_37a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "37a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="37a",
            target_chapter="5",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels={"6"},
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "5"
    assert _target_chapter(result.output.group_ops[0]) == "5"
    assert result.findings() == ()


def test_live_stem_insert_keeps_existing_source_body_chapter_with_sibling_heading() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="37"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="38"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 luku</num>
              <section>
                <num>37 a §</num>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_37a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="37a",
        target_chapter="5",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="5",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="test/1",
        lo=LegalOperation(
            op_id="insert_37a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "37a"))),
            payload=None,
        ),
    )
    heading_op = AmendmentOp(
        op_id="replace_chapter_6_heading",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="6",
        target_special="otsikko",
        source_statute="test/1",
        lo=LegalOperation(
            op_id="replace_chapter_6_heading",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "6"),), special=FacetKind.HEADING),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="37a",
            target_chapter="5",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
            amendment_group_ops=(heading_op, insert_op),
        )
    )

    assert result.output.effective_target_chapter == "6"
    assert _target_chapter(result.output.group_ops[0]) == "6"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "6"), ("section", "37a"))


def test_live_stem_insert_without_sibling_heading_keeps_live_stem_scope() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="37"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="38"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 luku</num>
              <section>
                <num>37 a §</num>
                <subsection><content><p>Carried context.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_37a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="37a",
        target_chapter="5",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="5",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="test/1",
        lo=LegalOperation(
            op_id="insert_37a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "37a"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="37a",
            target_chapter="5",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
            amendment_group_ops=(insert_op,),
        )
    )

    assert result.output.effective_target_chapter == "5"
    assert _target_chapter(result.output.group_ops[0]) == "5"
    assert result.findings() == ()


def test_live_stem_insert_multi_section_body_chapter_keeps_live_stem_scope() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="5",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="37"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="6",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="38"),),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>6 luku</num>
              <section>
                <num>37 a §</num>
                <subsection><content><p>First carried context.</p></content></subsection>
              </section>
              <section>
                <num>38 a §</num>
                <subsection><content><p>Second carried context.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_37a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="37a",
        target_chapter="5",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_letter_suffix_stem_host",
            source=ScopeResolutionSource.LIVE_STEM_HOST,
            confidence=ScopeResolutionConfidence.INFERRED,
            resolved_chapter="5",
        ),
        scope_provenance_tags=("chapter_scope_from_letter_suffix_stem_host",),
        source_statute="test/1",
        lo=LegalOperation(
            op_id="insert_37a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5"), ("section", "37a"))),
            payload=None,
        ),
    )
    heading_op = AmendmentOp(
        op_id="replace_chapter_6_heading",
        op_type=OpType.REPLACE,
        target_unit_kind="chapter",
        target_section="6",
        target_special="otsikko",
        source_statute="test/1",
        lo=LegalOperation(
            op_id="replace_chapter_6_heading",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("chapter", "6"),), special=FacetKind.HEADING),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="37a",
            target_chapter="5",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
            amendment_group_ops=(heading_op, insert_op),
        )
    )

    assert result.output.effective_target_chapter == "5"
    assert _target_chapter(result.output.group_ops[0]) == "5"
    assert result.findings() == ()


def test_source_owned_existing_chapter_insert_is_not_retargeted_to_duplicate_live_section() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="4"),
                        IRNode(kind=IRNodeKind.SECTION, label="5"),
                        IRNode(kind=IRNodeKind.SECTION, label="6"),
                    ),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.SECTION, label="2b"),
                        IRNode(kind=IRNodeKind.SECTION, label="3"),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <chapter>
              <num>2 luku</num>
              <section>
                <num>5 §</num>
                <heading>Tutkinta-arestiin liittyvät ilmoitukset</heading>
                <subsection><content><p>Uusi pykälä.</p></content></subsection>
              </section>
            </chapter>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_2_5",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="5",
        target_chapter="2",
        scope_confidence=ScopeConfidence(
            tag="chapter_scope_from_explicit_chunk",
            source=ScopeResolutionSource.EXPLICIT_CHUNK,
            confidence=ScopeResolutionConfidence.EXPLICIT,
            resolved_chapter="2",
        ),
        scope_provenance_tags=("chapter_scope_from_explicit_chunk",),
        source_statute="2018/1134",
        lo=LegalOperation(
            op_id="insert_2_5",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "2"), ("section", "5"))),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="5",
            target_chapter="2",
            target_part=None,
            group_ops=[insert_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert result.output.effective_target_chapter == "2"
    assert _target_chapter(result.output.group_ops[0]) == "2"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (("chapter", "2"), ("section", "5"))
    assert result.findings() == ()


def test_item_targets_rewrite_to_subsections_for_flat_definition_entries() -> None:
    master = ReplayState(
        ir=IRNode(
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
                                IRNode(kind=IRNodeKind.HEADING, text="Määritelmiä"),
                                IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                                IRNode(kind=IRNodeKind.SUBSECTION, label="12"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <section>
              <num>2 §</num>
              <subsection><content><p>11 a. Uusi määritelmä.</p></content></subsection>
              <subsection><content><p>12. Korvattu määritelmä.</p></content></subsection>
            </section>
          </body>
        </act>
        """
    )
    insert_op = AmendmentOp(
        op_id="insert_11a",
        op_type=OpType.INSERT,
        target_unit_kind="section",
        target_section="2",
        target_chapter="1",
        target_paragraph=1,
        target_item="11a",
        source_statute="2006/168",
        lo=LegalOperation(
            op_id="insert_11a",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(
                    ("chapter", "1"),
                    ("section", "2"),
                    ("subsection", "1"),
                    ("item", "11a"),
                )
            ),
            payload=None,
        ),
    )
    replace_op = AmendmentOp(
        op_id="replace_12",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="2",
        target_chapter="1",
        target_paragraph=1,
        target_item="12",
        source_statute="2006/168",
        lo=LegalOperation(
            op_id="replace_12",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(
                    ("chapter", "1"),
                    ("section", "2"),
                    ("subsection", "1"),
                    ("item", "12"),
                )
            ),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="2",
            target_chapter="1",
            target_part=None,
            group_ops=[insert_op, replace_op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert [_target_item(op) for op in result.output.group_ops] == [None, None]
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("chapter", "1"),
        ("section", "2"),
        ("subsection", "11a"),
    )
    assert result.output.group_ops[1].lo is not None
    assert result.output.group_ops[1].lo.target.path == (
        ("chapter", "1"),
        ("section", "2"),
        ("subsection", "12"),
    )
    assert [finding.kind for finding in result.findings()] == [
        "LOWER.ITEM_AS_SUBSECTION_TARGET_REWRITE"
    ]


def test_item_targets_do_not_rewrite_when_live_host_has_paragraph_items() -> None:
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="2",
                    children=(
                        IRNode(kind=IRNodeKind.HEADING, text="Määritelmiä"),
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="1",
                            children=(
                                IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    muutos_tree = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body>
            <section>
              <num>2 §</num>
              <subsection><content><p>2. Not a subsection rewrite.</p></content></subsection>
            </section>
          </body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="replace_item_2",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="2",
        target_paragraph=1,
        target_item="2",
        source_statute="2020/1",
        lo=LegalOperation(
            op_id="replace_item_2",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("section", "2"), ("subsection", "1"), ("item", "2"))
            ),
            payload=None,
        ),
    )

    result = resolve_compile_group_scope_recovery(
        CompileGroupScopeRecoveryRequest(
            master=master,
            target_unit_kind="section",
            target_norm="2",
            target_chapter=None,
            target_part=None,
            group_ops=[op],
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(muutos_tree),
            strict_profile=None,
        )
    )

    assert _target_item(result.output.group_ops[0]) == "2"
    assert result.output.group_ops[0].lo is not None
    assert result.output.group_ops[0].lo.target.path == (
        ("section", "2"),
        ("subsection", "1"),
        ("item", "2"),
    )
    assert result.findings() == ()


@dataclass
class _GroupTerminalCollector:
    terminals: list[FinlandCompileGroupTerminalObservation]

    def record_terminal(self, terminal: FinlandCompileGroupTerminalObservation) -> None:
        self.terminals.append(terminal)


def _group_observation_request(
    collector: _GroupTerminalCollector,
) -> FinlandCompileGroupObservationRequest:
    return FinlandCompileGroupObservationRequest(
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
        observer=collector,
    )


def _scope_terminal_result(op: AmendmentOp, *, blocked: bool) -> PhaseResult[CompileGroupScopeRecoveryResult]:
    return PhaseResult(
        output=CompileGroupScopeRecoveryResult(
            effective_target_chapter=None,
            effective_target_part=None,
            surface_target_chapter=None,
            surface_target_part=None,
            group_ops=[op],
            blocked=blocked,
        )
    )


def _exact_replace_observation_op(
    *,
    op_id: str,
    selector_chapter: str | None = None,
    selector_part: str | None = None,
    lo_chapter: str | None = None,
    lo_part: str | None = None,
    lo_action: StructuralAction = StructuralAction.REPLACE,
    lo_special: FacetKind | None = None,
    text_patch: TextPatchSpec | None = None,
    **riders: object,
) -> AmendmentOp:
    """Build one typed whole-section replacement candidate for profile tests."""
    selector_kwargs = fi_section_target(
        "53",
        chapter=selector_chapter,
        part=selector_part,
        special_raw="otsikko" if lo_special is FacetKind.HEADING else None,
    )
    lo_path: list[tuple[str, str]] = []
    if lo_part is not None:
        lo_path.append(("part", lo_part))
    if lo_chapter is not None:
        lo_path.append(("chapter", lo_chapter))
    lo_path.append(("section", "53"))
    operation = AmendmentOp(
        op_id=op_id,
        op_type=OpType.REPLACE,
        **cast(Any, selector_kwargs),
        source_statute="2020/1",
        lo=LegalOperation(
            op_id=op_id,
            sequence=1,
            action=lo_action,
            target=LegalAddress(path=tuple(lo_path), special=lo_special),
            text_patch=text_patch,
        ),
        **cast(Any, riders),
    )
    # The production constructor intentionally derives its selector from ``lo``.
    # These tests deliberately create inconsistent typed carriers to prove that
    # the observation does not accept a selector/LegalOperation scope mismatch.
    operation.target_selector = selector_kwargs["target_selector"]
    return operation


def test_group_observation_scope_withheld_is_live_and_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real amendment→group path emits one scope terminal before lowering."""
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><section><num>53 §</num></section></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="scope-observation",
        op_type=OpType.REPLACE,
        **fi_section_target("53"),
        source_statute="2020/1",
        lo=LegalOperation(
            op_id="scope-observation",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "53"),)),
        ),
    )
    blocked = _scope_terminal_result(op, blocked=True)
    monkeypatch.setattr(
        compile_amendment_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    monkeypatch.setattr(
        compile_group_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )

    def fail_lower(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("scope withholding must not reach lowering")

    monkeypatch.setattr(compile_group_module, "lower_group", fail_lower)
    collector = _GroupTerminalCollector([])
    result = compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(source),
        "Muutetaan 53 § seuraavasti:",
        "legal_pit",
        source_ref="2020/1",
        compile_group_observation=_group_observation_request(collector),
    )

    assert result.output == []
    assert [terminal.code for terminal in collector.terminals] == [
        FinlandCompileGroupTerminalCode.SCOPE_RECOVERY_WITHHELD
    ]
    assert collector.terminals[0].context.identity_status.value == "not_computed"
    assert collector.terminals[0].context.source_ref == "2020/1"
    assert collector.terminals[0].finding_refs == ()


def test_group_observation_absent_preserves_scope_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><section><num>53 §</num></section></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="scope-observation-absent",
        op_type=OpType.REPLACE,
        **fi_section_target("53"),
        source_statute="2020/1",
        lo=LegalOperation(
            op_id="scope-observation-absent",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "53"),)),
        ),
    )
    blocked = _scope_terminal_result(op, blocked=True)
    monkeypatch.setattr(
        compile_amendment_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    monkeypatch.setattr(
        compile_group_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    without_observer = compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(source),
        "Muutetaan 53 § seuraavasti:",
        "legal_pit",
        source_ref="2020/1",
    )
    collector = _GroupTerminalCollector([])
    with_observer = compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(source),
        "Muutetaan 53 § seuraavasti:",
        "legal_pit",
        source_ref="2020/1",
        compile_group_observation=_group_observation_request(collector),
    )

    assert with_observer.output == without_observer.output
    assert with_observer.findings() == without_observer.findings()
    assert len(collector.terminals) == 1


@pytest.mark.parametrize(
    ("was_filtered", "expected_code"),
    (
        (True, FinlandCompileGroupTerminalCode.UNACCOUNTED_GROUP_MEMBERS),
        (False, FinlandCompileGroupTerminalCode.UNACCOUNTED_GROUP_MEMBERS),
    ),
)
def test_group_observation_filtered_is_live_without_lowering(
    monkeypatch: pytest.MonkeyPatch,
    was_filtered: bool,
    expected_code: FinlandCompileGroupTerminalCode,
) -> None:
    """An elaboration no-survivor terminal is emitted on the group path."""
    from lawvm.core.payload_surface import GroupSurface

    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><section><num>53 §</num></section></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="filtered-observation",
        op_type=OpType.REPLACE,
        **fi_section_target("53"),
        source_statute="2020/1",
        lo=LegalOperation(
            op_id="filtered-observation",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "53"),)),
        ),
    )
    recovery = _scope_terminal_result(op, blocked=False)
    monkeypatch.setattr(compile_group_module, "snapshot_replay_lookups", lambda _master: object())
    monkeypatch.setattr(
        compile_group_module,
        "snapshot_target_context",
        lambda *_args, **_kwargs: object(),
    )
    monkeypatch.setattr(
        compile_group_module,
        "build_group_surface",
        lambda _request: PhaseResult(
            output=GroupSurface(
                body_ir=None,
                cross_heading_ir=None,
                source_statute="2020/1",
                target_unit_kind="section",
                target_norm="53",
                target_chapter=None,
            )
        ),
    )
    monkeypatch.setattr(
        compile_group_module,
        "elaborate_group",
        lambda _request: PhaseResult(
            output=ElaboratedGroup(
                muutos_ir=None,
                cross_ir=None,
                group_ops=(),
                remapped_target_norm="53",
                slot_assignment=None,
                source_pathologies=(),
                was_filtered=was_filtered,
            )
        ),
    )

    def fail_lower(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("filtered groups must not reach lowering")

    monkeypatch.setattr(compile_group_module, "lower_group", fail_lower)
    collector = _GroupTerminalCollector([])
    context = build_group_observation_context(
        source_ref="2020/1",
        target_unit_kind="section",
        target_norm="53",
        target_chapter=None,
        target_part=None,
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
        group_ops=[op],
    )
    result = compile_group_typed(
        CompileGroupRequest(
            master=master,
            target_unit_kind="section",
            target_norm="53",
            target_chapter=None,
            target_part=None,
            group_ops=[op],
            standalone_section_targets=set(),
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(source),
            johto="",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            scope_recovery=recovery,
            observation_context=context,
        ),
        CompileGroupSinks(terminal_observer=collector),
    )

    assert result.output == []
    assert [terminal.code for terminal in collector.terminals] == [expected_code]


def test_group_observation_unsupported_shape_is_one_group_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><chapter><num>5 luku</num></chapter></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="unsupported-observation",
        op_type=OpType.REPLACE,
        **fi_chapter_target("5"),
        source_statute="2020/1",
    )
    blocked = _scope_terminal_result(op, blocked=True)
    monkeypatch.setattr(
        compile_amendment_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    monkeypatch.setattr(
        compile_group_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    collector = _GroupTerminalCollector([])
    compile_amendment_ops(
        master,
        [op],
        AmendmentSourceModel.from_tree(source),
        "Muutetaan 5 luku seuraavasti:",
        "legal_pit",
        source_ref="2020/1",
        compile_group_observation=_group_observation_request(collector),
    )

    assert [terminal.code for terminal in collector.terminals] == [
        FinlandCompileGroupTerminalCode.PROFILE_NOT_APPLICABLE
    ]


def test_exact_section_profile_excludes_non_replace_and_non_whole_groups() -> None:
    cases = (
        [
            AmendmentOp(
                op_id="insert-section",
                op_type=OpType.INSERT,
                **fi_section_target("53"),
                source_statute="2020/1",
            )
        ],
        [
            AmendmentOp(
                op_id="repeal-section",
                op_type=OpType.REPEAL,
                **fi_section_target("53"),
                source_statute="2020/1",
            )
        ],
        [
            AmendmentOp(
                op_id="replace-descendant",
                op_type=OpType.REPLACE,
                target_unit_kind="section",
                target_section="53",
                target_paragraph=1,
                source_statute="2020/1",
            )
        ],
        [
            AmendmentOp(
                op_id="replace-numbered-table",
                op_type=OpType.REPLACE,
                numbered_table_targets=("1",),
                **fi_section_target("53"),
                source_statute="2020/1",
            )
        ],
        [
            AmendmentOp(
                op_id="replace-whole",
                op_type=OpType.REPLACE,
                **fi_section_target("53"),
                source_statute="2020/1",
            ),
            AmendmentOp(
                op_id="insert-whole",
                op_type=OpType.INSERT,
                **fi_section_target("53"),
                source_statute="2020/1",
            ),
        ],
    )

    for group_ops in cases:
        context = build_group_observation_context(
            source_ref="2020/1",
            target_unit_kind="section",
            target_norm="53",
            target_chapter=None,
            target_part=None,
            profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
            group_ops=group_ops,
        )
        assert context.profile_applicable is False
        assert context.profile_status.value == "not_applicable"


def test_exact_section_profile_requires_typed_replace_and_rejects_riders() -> None:
    def context_for(op: AmendmentOp):
        return build_group_observation_context(
            source_ref="2020/1",
            target_unit_kind="section",
            target_norm="53",
            target_chapter="7",
            target_part="1",
            profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
            group_ops=[op],
        )

    valid = _exact_replace_observation_op(
        op_id="typed-replace",
        selector_chapter="7",
        selector_part="1",
        lo_chapter="7",
        lo_part="1",
    )
    assert context_for(valid).profile_applicable is True

    text_patch = TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text="old"),
        replacement="new",
    )
    cases = (
        _exact_replace_observation_op(
            op_id="heading-replace",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            lo_action=StructuralAction.HEADING_REPLACE,
            lo_special=FacetKind.HEADING,
        ),
        _exact_replace_observation_op(
            op_id="meta-replace",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            lo_action=StructuralAction.META,
        ),
        _exact_replace_observation_op(
            op_id="text-patch-replace",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            lo_action=StructuralAction.TEXT_PATCH,
            text_patch=text_patch,
        ),
        _exact_replace_observation_op(
            op_id="heading-rider",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            preserve_explicit_heading_facet=True,
        ),
        _exact_replace_observation_op(
            op_id="temporary-rider",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            is_temporary=True,
        ),
        _exact_replace_observation_op(
            op_id="activation-rider",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            temporal_activation=ActivationRule(kind=IMMEDIATE_KIND),
        ),
        _exact_replace_observation_op(
            op_id="version-rider",
            selector_chapter="7",
            selector_part="1",
            lo_chapter="7",
            lo_part="1",
            target_version_statute_id="2019/1",
        ),
    )
    assert all(context_for(op).profile_applicable is False for op in cases)


@pytest.mark.parametrize(
    ("op", "target_chapter", "target_part"),
    (
        (
            _exact_replace_observation_op(
                op_id="selector-chapter-mismatch",
                selector_chapter="8",
                selector_part="1",
                lo_chapter="7",
                lo_part="1",
            ),
            "7",
            "1",
        ),
        (
            _exact_replace_observation_op(
                op_id="lo-chapter-mismatch",
                selector_chapter="7",
                selector_part="1",
                lo_chapter="8",
                lo_part="1",
            ),
            "7",
            "1",
        ),
        (
            _exact_replace_observation_op(
                op_id="selector-part-mismatch",
                selector_chapter="7",
                selector_part="2",
                lo_chapter="7",
                lo_part="1",
            ),
            "7",
            "1",
        ),
        (
            _exact_replace_observation_op(
                op_id="lo-part-mismatch",
                selector_chapter="7",
                selector_part="1",
                lo_chapter="7",
                lo_part="2",
            ),
            "7",
            "1",
        ),
        (
            _exact_replace_observation_op(
                op_id="group-chapter-mismatch",
                selector_chapter="7",
                selector_part="1",
                lo_chapter="7",
                lo_part="1",
            ),
            "8",
            "1",
        ),
        (
            _exact_replace_observation_op(
                op_id="group-part-mismatch",
                selector_chapter="7",
                selector_part="1",
                lo_chapter="7",
                lo_part="1",
            ),
            "7",
            "2",
        ),
    ),
)
def test_exact_section_profile_rejects_scope_mismatches(
    op: AmendmentOp,
    target_chapter: str,
    target_part: str,
) -> None:
    context = build_group_observation_context(
        source_ref="2020/1",
        target_unit_kind="section",
        target_norm="53",
        target_chapter=target_chapter,
        target_part=target_part,
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
        group_ops=[op],
    )
    assert context.profile_applicable is False


def test_group_observation_real_parser_elaboration_filter_is_unaccounted() -> None:
    """The production parser/elaborator retains a missing-payload rejection."""
    tree = etree.fromstring(
        '<act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><body /></act>'
    )
    master = ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5"),),
        )
    )
    phase = frontend_compile_module.normalize_and_compile_ops(
        johto="Muutetaan 5 § seuraavasti:",
        muutos_tree=tree,
        master=master,
        amendment_id="2099/1",
        source_title="Production filter witness",
        used_preamble_body_fallback=False,
        parent_id="2000/1",
        strict_profile=None,
    )
    assert len(phase.output) == 1
    collector = _GroupTerminalCollector([])
    result = compile_amendment_ops(
        master,
        phase.output,
        AmendmentSourceModel.from_tree(tree, source_ref="2099/1"),
        "Muutetaan 5 § seuraavasti:",
        "legal_pit",
        source_ref="2099/1",
        compile_group_observation=_group_observation_request(collector),
    )

    assert result.output == []
    assert [terminal.code for terminal in collector.terminals] == [
        FinlandCompileGroupTerminalCode.UNACCOUNTED_GROUP_MEMBERS
    ]
    assert any(
        finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and finding.detail.get("reason_code") == "ELAB.REJECTED_NO_SOURCE_PAYLOAD"
        for finding in result.findings()
    )


def test_numbered_table_split_emits_one_aggregate_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Split groups have no stable subgroup relation, so no child terminal is emitted."""
    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><section><num>53 §</num></section></body>
        </act>
        """
    )
    table_op = AmendmentOp(
        op_id="table-proxy",
        op_type=OpType.REPLACE,
        numbered_table_targets=("1",),
        **fi_section_target("53"),
        source_statute="2020/1",
    )
    child_op = AmendmentOp(
        op_id="child-replace",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="53",
        target_paragraph=1,
        source_statute="2020/1",
    )
    blocked = _scope_terminal_result(table_op, blocked=True)
    monkeypatch.setattr(
        compile_amendment_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    monkeypatch.setattr(
        compile_group_module,
        "resolve_compile_group_scope_recovery",
        lambda _request: blocked,
    )
    collector = _GroupTerminalCollector([])
    compile_amendment_ops(
        master,
        [table_op, child_op],
        AmendmentSourceModel.from_tree(source),
        "Muutetaan 53 § seuraavasti:",
        "legal_pit",
        source_ref="2020/1",
        compile_group_observation=_group_observation_request(collector),
    )

    assert [terminal.code for terminal in collector.terminals] == [
        FinlandCompileGroupTerminalCode.PROFILE_NOT_APPLICABLE
    ]


def test_group_observation_normal_group_has_no_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A surviving group does not manufacture a terminal or lower twice."""
    from lawvm.core.payload_surface import GroupSurface

    master = ReplayState(ir=IRNode(kind=IRNodeKind.BODY, children=()))
    source = etree.fromstring(
        """
        <act xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <body><section><num>53 §</num></section></body>
        </act>
        """
    )
    op = AmendmentOp(
        op_id="normal-observation",
        op_type=OpType.REPLACE,
        **fi_section_target("53"),
        source_statute="2020/1",
        lo=LegalOperation(
            op_id="normal-observation",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "53"),)),
        ),
    )
    recovery = _scope_terminal_result(op, blocked=False)
    monkeypatch.setattr(compile_group_module, "snapshot_replay_lookups", lambda _master: object())
    monkeypatch.setattr(
        compile_group_module,
        "snapshot_target_context",
        lambda *_args, **_kwargs: object(),
    )
    monkeypatch.setattr(
        compile_group_module,
        "build_group_surface",
        lambda _request: PhaseResult(
            output=GroupSurface(
                body_ir=None,
                cross_heading_ir=None,
                source_statute="2020/1",
                target_unit_kind="section",
                target_norm="53",
                target_chapter=None,
            )
        ),
    )
    monkeypatch.setattr(
        compile_group_module,
        "elaborate_group",
        lambda _request: PhaseResult(
            output=ElaboratedGroup(
                muutos_ir=None,
                cross_ir=None,
                group_ops=(op,),
                remapped_target_norm="53",
                slot_assignment=None,
                source_pathologies=(),
                was_filtered=False,
            )
        ),
    )
    monkeypatch.setattr(
        compile_group_module,
        "lower_group",
        lambda *_args, **_kwargs: PhaseResult(output=["incumbent-result"]),
    )
    collector = _GroupTerminalCollector([])
    context = build_group_observation_context(
        source_ref="2020/1",
        target_unit_kind="section",
        target_norm="53",
        target_chapter=None,
        target_part=None,
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
        group_ops=[op],
    )
    result = compile_group_typed(
        CompileGroupRequest(
            master=master,
            target_unit_kind="section",
            target_norm="53",
            target_chapter=None,
            target_part=None,
            group_ops=[op],
            standalone_section_targets=set(),
            inserted_chapter_labels=set(),
            source_model=AmendmentSourceModel.from_tree(source),
            johto="",
            profile=get_replay_profile("legal_pit"),
            strict_profile=None,
            foreign_scoped_standalone_section_targets=set(),
            foreign_scoped_replace_section_targets=set(),
            scope_recovery=recovery,
            observation_context=context,
        ),
        CompileGroupSinks(terminal_observer=collector),
    )

    assert result.output == ["incumbent-result"]
    assert collector.terminals == []


def test_group_observation_context_is_detached_and_hash_stable() -> None:
    left = build_group_observation_context(
        source_ref="2020/1",
        target_unit_kind="section",
        target_norm="53",
        target_chapter="5",
        target_part=None,
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
    )
    right = build_group_observation_context(
        source_ref="2020/1",
        target_unit_kind="section",
        target_norm="53",
        target_chapter="5",
        target_part=None,
        profile=FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE,
    )

    assert left == right
    assert hash(left) == hash(right)
    assert not hasattr(left, "__dict__")
    assert {field.name for field in fields(left)} == {
        "source_ref",
        "target_unit_kind",
        "target_norm",
        "target_chapter",
        "target_part",
        "profile",
        "profile_status",
        "identity_status",
    }
