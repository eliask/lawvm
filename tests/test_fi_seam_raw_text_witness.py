"""Witness/conservation coverage for FI raw-text-derived repeal/effect ops.

These tests pin the no-representation-regression witness exception: every legal
operation minted from — or dropped against — raw johtolause text must carry a
``witness_rule_id`` plus a typed Finding/Residual, never vanish silently.

Lanes covered:
- pure-kumotaan whole-section repeal injection (witnessed mint)
- replay-products cited-version ancestor snapshot drop (witnessed drop)
- frontend fallback heuristic op mint (witnessed mint)
- effect-lowering unrecognized commencement shape (non-optional typed residual)
"""
from __future__ import annotations

import datetime as dt

import lxml.etree as etree

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TargetVersionDependency,
)
from lawvm.core.compile_result import StrictProfile
from lawvm.core.semantic_types import IRNodeKind, MetaClauseKind, StructuralAction
from lawvm.finland.op_provenance import Recovered
from lawvm.finland.frontend_compile import (
    FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID,
    FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
    _bind_fallback_canonical_operation,
    normalize_and_compile_ops,
)
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.target_selector_facades import fi_section_target
from lawvm.finland.effect_lowering import lower_johto_effects
from lawvm.finland.source_language import (
    FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
)
from lawvm.finland.kumotaan_replay import (
    FI_RECOVERY_PURE_KUMOTAAN_ITEM_REPEAL_RULE_ID,
    FI_RECOVERY_PURE_KUMOTAAN_REPEAL_RULE_ID,
    _inject_pure_kumotaan_item_repeal_ops,
    _inject_pure_kumotaan_repeal_ops,
)
from lawvm.finland.kumotaan import KumotaanItemTarget
from lawvm.finland.replay_products import (
    FI_CITED_VERSION_SNAPSHOT_DROP_RULE_ID,
    _drop_cited_version_item_ancestor_snapshots,
)
from lawvm.finland.statute import ReplayState


# ---------------------------------------------------------------------------
# Rank 1 — pure-kumotaan whole-section repeal injection mints a witnessed op
# ---------------------------------------------------------------------------


def _single_section_state(label: str) -> ReplayState:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=label,
                children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
            ),
        ),
    )
    return ReplayState(ir=body)


def test_pure_kumotaan_repeal_injection_is_witnessed() -> None:
    state = _single_section_state("7")
    lo_ops: list[LegalOperation] = []

    result = _inject_pure_kumotaan_repeal_ops(
        lo_ops,
        amendment_id="2025/900",
        source_title="Laki",
        amendment_issue_date=dt.date(2025, 1, 1),
        kumotaan_labels=["7"],
        chap_map_sets=None,
        amendment_effective_date=dt.date(2025, 6, 1),
        state=state,
        source_raw_text="kumotaan 7 §",
    )

    # One REPEAL op injected, carrying the witness rule id.
    assert result.injected_count == 1
    assert len(lo_ops) == 1
    injected_op = lo_ops[0]
    assert injected_op.action is StructuralAction.REPEAL
    assert injected_op.witness_rule_id == FI_RECOVERY_PURE_KUMOTAAN_REPEAL_RULE_ID

    # The typed witness record matches the injected op and supports a finding.
    record = result.injected[0]
    assert record.op_id == injected_op.op_id
    assert record.rule_id == FI_RECOVERY_PURE_KUMOTAAN_REPEAL_RULE_ID
    assert record.target_unit_kind == "section"
    assert record.target_norm == "7"
    assert record.finding_detail()["rule_id"] == FI_RECOVERY_PURE_KUMOTAAN_REPEAL_RULE_ID


def test_pure_kumotaan_repeal_injection_negative_when_already_covered() -> None:
    """A section already covered by a parsed REPEAL must NOT be re-injected."""
    state = _single_section_state("7")
    existing = LegalOperation(
        op_id="parsed_repeal_7",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "7"),)),
        source=OperationSource(statute_id="2025/900"),
    )
    lo_ops: list[LegalOperation] = [existing]

    result = _inject_pure_kumotaan_repeal_ops(
        lo_ops,
        amendment_id="2025/900",
        source_title="Laki",
        amendment_issue_date=dt.date(2025, 1, 1),
        kumotaan_labels=["7"],
        chap_map_sets=None,
        amendment_effective_date=dt.date(2025, 6, 1),
        state=state,
        source_raw_text="kumotaan 7 §",
    )

    assert result.injected_count == 0
    assert result.injected == ()
    assert lo_ops == [existing]


def test_pure_kumotaan_recovery_uses_explicit_source_local_precedence() -> None:
    state = _single_section_state("7")
    target = LegalAddress(path=(("section", "7"),))
    existing = LegalOperation(
        op_id="snapshot_section_7",
        sequence=7,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="7", text="Snapshot context"),
        source=OperationSource(
            statute_id="2025/900",
            enacted="2025-01-01",
            effective="2025-06-01",
        ),
    )
    lo_ops = [existing]

    result = _inject_pure_kumotaan_repeal_ops(
        lo_ops,
        amendment_id="2025/900",
        source_title="Laki",
        amendment_issue_date=dt.date(2025, 1, 1),
        kumotaan_labels=["7"],
        chap_map_sets=None,
        amendment_effective_date=dt.date(2025, 6, 1),
        state=state,
        source_raw_text="kumotaan 7 §",
    )

    assert result.injected_count == 1
    assert len(lo_ops) == 2
    assert lo_ops[-1].sequence == 8
    assert lo_ops[-1].witness_rule_id == FI_RECOVERY_PURE_KUMOTAAN_REPEAL_RULE_ID


def test_pure_kumotaan_item_repeal_injection_is_witnessed() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(
                            IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),
                        ),
                    ),
                ),
            ),
        ),
    )
    state = ReplayState(ir=body)
    lo_ops: list[LegalOperation] = []

    result = _inject_pure_kumotaan_item_repeal_ops(
        lo_ops,
        amendment_id="2025/900",
        source_title="Asetus",
        kumotaan_item_targets=(
            KumotaanItemTarget(section_label="2", subsection_label=None, item_label="4"),
        ),
        amendment_effective_date=dt.date(2025, 6, 1),
        amendment_issue_date=dt.date(2025, 1, 1),
        state=state,
        source_raw_text="kumotaan 2 §:n 4 kohta",
    )

    assert result.injected_count == 1
    assert len(lo_ops) == 1
    injected_op = lo_ops[0]
    assert injected_op.action is StructuralAction.REPLACE
    assert injected_op.target == LegalAddress(
        path=(("section", "2"), ("subsection", "1"), ("paragraph", "4"))
    )
    assert injected_op.payload is not None
    assert injected_op.payload.attrs.get("lawvm_repeal_placeholder") == "1"
    assert injected_op.witness_rule_id == FI_RECOVERY_PURE_KUMOTAAN_ITEM_REPEAL_RULE_ID

    record = result.injected[0]
    assert record.op_id == injected_op.op_id
    assert record.rule_id == FI_RECOVERY_PURE_KUMOTAAN_ITEM_REPEAL_RULE_ID
    assert record.target_unit_kind == "item"
    assert record.target_norm == "2:1:4"
    assert record.finding_detail()["rule_id"] == FI_RECOVERY_PURE_KUMOTAAN_ITEM_REPEAL_RULE_ID


def test_pure_kumotaan_item_repeal_injection_skips_ambiguous_subsection_scope() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="2",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="4"),),
                    ),
                ),
            ),
        ),
    )
    state = ReplayState(ir=body)
    lo_ops: list[LegalOperation] = []

    result = _inject_pure_kumotaan_item_repeal_ops(
        lo_ops,
        amendment_id="2025/900",
        source_title="Asetus",
        kumotaan_item_targets=(
            KumotaanItemTarget(section_label="2", subsection_label=None, item_label="4"),
        ),
        amendment_effective_date=dt.date(2025, 6, 1),
        amendment_issue_date=dt.date(2025, 1, 1),
        state=state,
        source_raw_text="kumotaan 2 §:n 4 kohta",
    )

    assert result.injected_count == 0
    assert lo_ops == []
    assert len(result.skipped_targets) == 1
    skipped = result.skipped_targets[0]
    assert skipped.reason == "ambiguous_item_label_without_subsection_scope"
    assert {address.path for address in skipped.candidate_paths} == {
        (("section", "2"), ("subsection", "1"), ("paragraph", "4")),
        (("section", "2"), ("subsection", "2"), ("paragraph", "4")),
    }


# ---------------------------------------------------------------------------
# Rank 2 — cited-version ancestor snapshot drop is witnessed, never silent
# ---------------------------------------------------------------------------


def _snapshot_payload(*subsection_labels: str, text: str = "") -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=tuple(
            IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)
            for label in subsection_labels
        ),
    )


def test_cited_version_ancestor_snapshot_drop_emits_residual() -> None:
    target = LegalAddress(path=(("section", "5"),))
    # Cited act's broader same-effective snapshot (more nodes AND materially more text).
    cited = LegalOperation(
        op_id="snapshot_section_5_cited",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=_snapshot_payload("1", "2", "3", text="x" * 60),
        source=OperationSource(
            statute_id="2010/100",
            effective="2024-01-01",
        ),
    )
    # Later act's stale ancestor snapshot for a local item cited-version clause.
    stale = LegalOperation(
        op_id="snapshot_section_5_stale",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=_snapshot_payload("1"),
        source=OperationSource(
            statute_id="2024/200",
            effective="2024-01-01",
            raw_text=(
                "muutetaan 5 §:n 1 kohta, sellaisena kuin se on laissa 100/2010"
            ),
        ),
        target_version_dependency=TargetVersionDependency(
            source_statute_id="2010/100",
            target=target,
            rule_id=FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
            source_span=(0, 63),
        ),
    )

    result = _drop_cited_version_item_ancestor_snapshots([cited, stale])

    # Conservation: every input op is accounted for (accepted or rejected).
    assert len(result.filtered.accepted_items) + len(result.filtered.rejected_items) == 2
    accepted_ids = {op.op_id for op in result.filtered.accepted_items}
    # The cited (broader) snapshot is kept; the stale ancestor is dropped.
    assert "snapshot_section_5_cited" in accepted_ids
    assert "snapshot_section_5_stale" not in accepted_ids
    assert [rej.item.op_id for rej in result.filtered.rejected_items] == [
        "snapshot_section_5_stale"
    ]
    rejected = result.filtered.rejected_items[0]
    assert rejected.reason_code == FI_CITED_VERSION_SNAPSHOT_DROP_RULE_ID
    assert rejected.reason  # non-empty human reason
    assert rejected.blocking is False


def test_cited_version_snapshot_no_drop_keeps_all_ops() -> None:
    """An op without a cited-version item clause is kept and never residualized."""
    plain = LegalOperation(
        op_id="snapshot_section_9",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "9"),)),
        payload=_snapshot_payload("1"),
        source=OperationSource(
            statute_id="2024/200",
            effective="2024-01-01",
            raw_text="muutetaan 9 § seuraavasti",
        ),
    )

    result = _drop_cited_version_item_ancestor_snapshots([plain])

    assert [op.op_id for op in result.filtered.accepted_items] == ["snapshot_section_9"]
    assert result.filtered.rejected_items == ()


def test_cited_version_snapshot_no_drop_when_text_longer_without_extra_shape() -> None:
    """Negative: longer cited text alone does not drop the current op.

    The prior decision boundary additionally rendered both payloads to text and
    required ``len(cited_text) >= len(current_text) + 80``. That signal is a §1.12
    representation regression — it MISFIRES when a cited snapshot simply carries
    longer prose (whitespace padding, editorial comments, comment-rich expansion)
    on the SAME structural shape: a text-length-only boundary would let the drop
    fire even though the cited payload does not structurally cover any additional
    state. The typed IRNode payload is the §1.12 owner; the typed shape-counts
    criterion requires the cited shapes to (a) cover every current ``(kind,
    label)`` tuple AND (b) carry strictly more shape instances. Neither holds
    when the cited payload is just longer prose on the same shape, so the drop
    must NOT fire and the stale current op stays in the stream.
    """
    target = LegalAddress(path=(("section", "5"),))
    # Same structural shape (section + subsection "1") in both payloads, but
    # the cited snapshot's text is materially longer than current + 80 chars —
    # the exact signal the prior text-length boundary would have admitted.
    cited = LegalOperation(
        op_id="snapshot_section_5_cited",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=_snapshot_payload("1", text=" ".join(["content"] * 50)),
        source=OperationSource(
            statute_id="2010/100",
            effective="2024-01-01",
        ),
    )
    stale = LegalOperation(
        op_id="snapshot_section_5_stale",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=target,
        payload=_snapshot_payload("1", text="content"),
        source=OperationSource(
            statute_id="2024/200",
            effective="2024-01-01",
            raw_text=(
                "muutetaan 5 §:n 1 kohta, sellaisena kuin se on laissa 100/2010"
            ),
        ),
    )

    result = _drop_cited_version_item_ancestor_snapshots([cited, stale])

    # Conservation: every input op is accounted for (accepted + rejected == 2).
    assert len(result.filtered.accepted_items) + len(result.filtered.rejected_items) == 2
    # The drop must NOT fire — typed shape counts are equal, so the cited snapshot
    # does not materially cover the current one despite the longer text.
    assert result.filtered.rejected_items == ()
    accepted_ids = {op.op_id for op in result.filtered.accepted_items}
    assert accepted_ids == {"snapshot_section_5_cited", "snapshot_section_5_stale"}


# ---------------------------------------------------------------------------
# Rank 3 — fallback heuristic op mint is witnessed on the production lane
# ---------------------------------------------------------------------------


def _twelve_section_master() -> ReplayState:
    return ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=tuple(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label=str(n),
                    children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
                )
                for n in range(1, 13)
            ),
        )
    )


_JOHTO_ONLY_TREE = etree.fromstring(
    b'<akn xmlns=""><statute><johdantokappale>x</johdantokappale></statute></akn>'
)


def test_fallback_minted_op_emits_witnessed_finding_on_production_lane() -> None:
    """Drive the real frontend lane: a heuristic-minted op carries a finding.

    ``kumoaa 6 §`` uses a non-canonical verb the structured parser does not
    model, so the op is minted by ``parse_ops_fallback_heuristic`` from raw text.
    The mint must surface a witnessed finding on the PhaseResult ledger.
    """
    master = _twelve_section_master()
    phase = normalize_and_compile_ops(
        johto="kumoaa 6 §",
        muutos_tree=_JOHTO_ONLY_TREE,
        master=master,
        base_ir=master.ir,
        amendment_id="9999/1",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="9999/0",
        strict_profile=None,
    )

    op = phase.output[0]
    assert isinstance(op.provenance, Recovered) and op.provenance.from_fallback_provenance
    assert op.witness_rule_id == FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID

    fallback_findings = [
        f for f in phase.findings() if f.kind == "PARSE.FALLBACK_OP_FROM_RAW_TEXT"
    ]
    assert len(fallback_findings) == 1
    finding = fallback_findings[0]
    assert finding.role == "observation"
    assert finding.blocking is False
    assert finding.detail["fallback_source"] == "parse_ops_fallback_heuristic"
    assert finding.detail["rule_id"] == FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID
    assert finding.detail["op_type"] == "REPEAL"


def test_scoped_fallback_claim_composes_canonical_operation_without_payload() -> None:
    """The producer composes only typed action/target/source owners.

    Complete body payload is deliberately left for group elaboration, the first
    phase that owns the matching source node and its completeness proof.
    """

    source = OperationSource(statute_id="9999/1", raw_text="source clause")
    op = AmendmentOp(
        op_id="fallback-scoped",
        op_type=OpType.INSERT,
        **fi_section_target("5", chapter="2"),
        witness_rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
    )

    bound = _bind_fallback_canonical_operation(
        op,
        source=source,
        rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
    )

    assert bound.lo is not None
    assert bound.lo.action is StructuralAction.INSERT
    assert bound.lo.target == LegalAddress(
        path=(("chapter", "2"), ("section", "5"))
    )
    assert bound.lo.source == source
    assert bound.lo.payload is None
    assert bound.lo.parse_witness is not None
    assert (
        bound.lo.parse_witness.rule_id
        == FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID
    )
    assert bound.lo.parse_witness.source_span is None


def test_unscoped_fallback_claim_does_not_gain_canonical_target() -> None:
    source = OperationSource(statute_id="9999/1")
    op = AmendmentOp(
        op_id="fallback-unscoped",
        op_type=OpType.REPEAL,
        **fi_section_target("6"),
        witness_rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
    )

    bound = _bind_fallback_canonical_operation(
        op,
        source=source,
        rule_id=FI_FALLBACK_EXTRACTION_RECOVERY_RULE_ID,
    )

    assert bound.lo is None


def _ceremonial_body_replace_tree() -> etree._Element:
    return etree.fromstring(
        """
        <act xmlns="urn:test">
          <body>
            <hcontainer name="statuteProvisionsWrapper">
              <section>
                <num>30 §</num>
                <subsection><content><p>updated text</p></content></subsection>
              </section>
            </hcontainer>
          </body>
        </act>
        """
    )


def _chapter_three_section_thirty_state() -> ReplayState:
    return ReplayState(
        ir=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="30",
                            children=(
                                IRNode(kind=IRNodeKind.SUBSECTION, label="1"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )


def test_scoped_ceremonial_body_replace_composes_canonical_operation() -> None:
    phase = normalize_and_compile_ops(
        johto="Eduskunnan päätöksen mukaisesti",
        muutos_tree=_ceremonial_body_replace_tree(),
        master=_chapter_three_section_thirty_state(),
        amendment_id="9999/1",
        source_title="Laki lain 30 §:n muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="9999/0",
        strict_profile=None,
    )

    assert len(phase.output) == 1
    op = phase.output[0]
    assert op.witness_rule_id == "fi_unique_live_section_chapter_scope"
    assert (
        "extraction_enacting_formula_body_replace"
        in op.extraction_provenance_tags
    )
    assert op.lo is not None
    assert op.lo.action is StructuralAction.REPLACE
    assert op.lo.target == LegalAddress(
        path=(("chapter", "3"), ("section", "30"))
    )
    assert op.lo.source is not None
    assert op.lo.source.statute_id == "9999/1"
    assert op.lo.payload is None
    assert op.lo.parse_witness is not None
    assert (
        op.lo.parse_witness.rule_id
        == FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID
    )
    finding = next(
        finding
        for finding in phase.findings()
        if finding.kind == "PARSE.FALLBACK_OP_FROM_RAW_TEXT"
    )
    assert finding.detail["rule_id"] == (
        FI_ENACTING_FORMULA_BODY_REPLACE_FALLBACK_RULE_ID
    )


def test_strict_ceremonial_body_replace_does_not_gain_canonical_operation() -> None:
    phase = normalize_and_compile_ops(
        johto="Eduskunnan päätöksen mukaisesti",
        muutos_tree=_ceremonial_body_replace_tree(),
        master=_chapter_three_section_thirty_state(),
        amendment_id="9999/1",
        source_title="Laki lain 30 §:n muuttamisesta",
        used_preamble_body_fallback=False,
        parent_id="9999/0",
        strict_profile=StrictProfile(name="no-target-guessing"),
    )

    assert phase.output == []
    assert any(
        finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and finding.blocking
        and finding.detail["description"] == "REPLACE 30 §"
        for finding in phase.findings()
    )


def test_canonical_verb_does_not_trigger_fallback_finding() -> None:
    """Negative: canonical ``kumotaan`` is parsed structurally, no fallback mint."""
    master = _twelve_section_master()
    phase = normalize_and_compile_ops(
        johto="kumotaan 6 §",
        muutos_tree=_JOHTO_ONLY_TREE,
        master=master,
        base_ir=master.ir,
        amendment_id="9999/1",
        source_title="",
        used_preamble_body_fallback=False,
        parent_id="9999/0",
        strict_profile=None,
    )

    assert all(
        not (isinstance(op.provenance, Recovered) and op.provenance.from_fallback_provenance)
        for op in phase.output
    )
    assert not [
        f for f in phase.findings() if f.kind == "PARSE.FALLBACK_OP_FROM_RAW_TEXT"
    ]


# ---------------------------------------------------------------------------
# Rank 9 — unrecognized commencement shape → typed residual via non-optional sink
# ---------------------------------------------------------------------------


def test_recognized_meta_clause_with_no_effect_is_residualized_via_mandatory_sink() -> None:
    """A recognized clause that lowers to no intent flows into the mandatory sink.

    A delegation clause is recognized by ``extract_meta_clauses`` but produces no
    executable EffectIntent. The mandatory ``unsupported_out`` sink records it as
    a typed residual instead of dropping it silently.
    """
    johto = (
        "Valtioneuvosto voidaan antaa tarkempia säännöksiä tämän lain "
        "täytäntöönpanosta."
    )
    unsupported: list = []

    intents = lower_johto_effects(johto, unsupported_out=unsupported)

    assert intents == []
    assert len(unsupported) == 1
    record = unsupported[0]
    assert record.reason_code == "delegation_clause_not_executable_effect"
    assert record.clause_kind == MetaClauseKind.DELEGATION.value
    assert "säännöksiä" in record.raw_text


def test_unsupported_sink_is_mandatory() -> None:
    """The sink is non-optional: callers cannot silently drop unrecognized shapes.

    A keyword-only parameter with no default means omitting the sink is a call
    error, so the silent-drop path is closed structurally rather than by
    convention.
    """
    import inspect

    sig = inspect.signature(lower_johto_effects)
    sink = sig.parameters["unsupported_out"]
    assert sink.default is inspect.Parameter.empty
    assert sink.kind is inspect.Parameter.KEYWORD_ONLY


def test_commencement_with_date_does_not_residualize() -> None:
    """Negative: a well-formed commencement lowers to an intent, no residual."""
    johto = "Tämä laki tulee voimaan 1 päivänä maaliskuuta 2026."
    unsupported: list = []

    intents = lower_johto_effects(johto, unsupported_out=unsupported)

    assert len(intents) == 1
    assert unsupported == []
