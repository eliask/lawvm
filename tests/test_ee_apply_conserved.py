"""Fire-drill tests for the EE conserved apply wrapper (AGENTS.md §1.8, §2.9).

Drives a synthesized statute with at least one skip through
:func:`apply_ee_ops_conserved` and asserts the FilterResult is the right typed
partition of the bare :func:`apply_ee_ops` behaviour, and that the returned
statute IS the bare variant's replayed statute (the conserved wrapper adds the
receipt; it does not change replay semantics).
"""
import pytest

from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    StructuralAction,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import MaterializationCoverage, MaterializationResult
from lawvm.estonia.fetch import AmendmentRef
from lawvm.estonia.ee_instruction_waist import make_text_rewrite_witness
from lawvm.estonia.grafter import (
    EEApplyResult,
    EETimelineSnapshotEmission,
    EE_TIMELINE_SNAPSHOT_COALESCENCE_FINDING_KIND,
    apply_ee_ops,
    apply_ee_ops_conserved,
    coalesce_ee_timeline_snapshot_emissions,
    ee_timeline_snapshot_coalescence_findings,
)
from lawvm.replay_adjudication import CompileAdjudication

def _statute_with_section(label: str = "5", text: str = "Original text") -> IRStatute:
    return IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label=label, text=text),),
        ),
    )


def _replace_op(*, op_id: str, sequence: int, label: str, text: str, source_id: str = "ee/amend") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", label),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label=label, text=text),
        source=OperationSource(statute_id=source_id),
    )


def _snapshot_emission(
    *,
    op_id: str,
    sequence: int,
    text: str = "same snapshot",
    source_id: str = "ee/amend",
    effective: str = "2026-01-01",
    source_text: str = "",
    typed_payload_witness: bool = False,
) -> EETimelineSnapshotEmission:
    attrs = (
        {
            "rewrite_witness": make_text_rewrite_witness(
                "source clause",
                old_surface="old",
                new_surface="new",
            )
        }
        if typed_payload_witness
        else {}
    )
    return EETimelineSnapshotEmission(
        operation=LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "5"),)),
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                text=text,
                attrs=attrs,
            ),
            source=OperationSource(
                statute_id=source_id,
                effective=effective,
                raw_text=source_text,
            ),
        )
    )


def test_timeline_snapshot_coalescence_conserves_one_intrinsic_fact() -> None:
    """Compatibility spelling and unanchored prose cannot mint occurrences."""

    retained = _snapshot_emission(
        op_id="ee_snap_4",
        sequence=4,
        source_text="first parent clause",
    )
    repeated = _snapshot_emission(
        op_id="renamed-compatibility-row",
        sequence=91,
        source_text="second parent clause",
    )

    result = coalesce_ee_timeline_snapshot_emissions((retained, repeated))

    assert result.input_count == 2
    assert result.retained_count == 1
    assert result.coalesced_count == 1
    assert result.operations == (retained.operation,)
    assert len(result.accounts) == 1
    account = result.accounts[0]
    assert account.retained_emission is retained
    assert account.coalesced_emissions == (repeated,)
    assert account.fact.effect_id.startswith("sha256:")
    assert account.fact.occurrence_id is None
    assert account.fact.residual_codes == (
        "occurrence_source_anchor_missing",
    )
    assert account.rule_id == (
        "ee.timeline_snapshot.intrinsic_fact_coalescence.v1"
    )
    assert account.rule_family == "ontology_normalization"
    assert account.strict_mode_disposition == (
        "accepted_exact_equivalence_with_complete_account"
    )

    findings = ee_timeline_snapshot_coalescence_findings(result.accounts)
    assert len(findings) == 1
    finding = findings[0]
    assert finding.kind == EE_TIMELINE_SNAPSHOT_COALESCENCE_FINDING_KIND
    assert not finding.blocking
    assert finding.detail["input_snapshot_count"] == 2
    assert finding.detail["retained_snapshot_count"] == 1
    assert finding.detail["coalesced_snapshot_count"] == 1
    emissions = finding.detail["emissions"]
    assert [row["disposition"] for row in emissions] == [
        "retained",
        "coalesced",
    ]
    assert [row["compatibility_op_id"] for row in emissions] == [
        "ee_snap_4",
        "renamed-compatibility-row",
    ]
    assert [row["source_text"] for row in emissions] == [
        "first parent clause",
        "second parent clause",
    ]
    finding_spec = get_finding_spec(finding.kind)
    assert finding_spec is not None
    assert finding_spec.role == "observation"


def test_timeline_snapshot_coalescence_refuses_semantic_or_unresolved_drift() -> None:
    """Different facts and unprojectable effects remain separate inputs."""

    baseline = _snapshot_emission(op_id="baseline", sequence=1)
    different_payload = _snapshot_emission(
        op_id="different-payload",
        sequence=2,
        text="different snapshot",
    )
    different_source = _snapshot_emission(
        op_id="different-source",
        sequence=3,
        source_id="ee/other-amendment",
    )
    unresolved_first = _snapshot_emission(
        op_id="unresolved-first",
        sequence=4,
        typed_payload_witness=True,
    )
    unresolved_second = _snapshot_emission(
        op_id="unresolved-second",
        sequence=5,
        typed_payload_witness=True,
    )

    emissions = (
        baseline,
        different_payload,
        different_source,
        unresolved_first,
        unresolved_second,
    )
    result = coalesce_ee_timeline_snapshot_emissions(emissions)

    assert result.operations == tuple(
        emission.operation for emission in emissions
    )
    assert result.accounts == ()
    assert result.input_count == len(emissions)
    assert result.coalesced_count == 0


def test_apply_ee_ops_conserved_partitions_accepted_and_skipped() -> None:
    """§1.8: every input op lands in exactly one of accepted / rejected."""
    statute = _statute_with_section("5", "Original.")
    ops = [
        # op #1 — succeeds: REPLACE §5 with a valid payload.
        _replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse."),
        # op #2 — skipped: REPLACE §99 (target not found in the body).
        _replace_op(op_id="ee-replace-missing", sequence=2, label="99", text="Nytt."),
    ]

    result = apply_ee_ops_conserved(statute, ops)

    assert isinstance(result, EEApplyResult)
    assert isinstance(result.filter_result, FilterResult)
    assert result.conservation_report.is_conserved()
    assert result.conservation_report.input_count == len(ops)
    # The returned statute IS the replayed IRStatute — §5's text was replaced,
    # but §99's failed op did not change anything.
    assert result.statute.body is not statute.body
    assert result.statute.body.children[0].text == "Ny lydelse."

    # Conservation contract: every input op appears in exactly one lane.
    assert len(result.applied_ops) == 1
    assert result.applied_ops[0].op_id == "ee-replace-ok"

    assert len(result.skipped_items) == 1
    rejected_by_id = {item.item.op_id: item for item in result.skipped_items}
    assert "ee-replace-missing" in rejected_by_id
    skipped = rejected_by_id["ee-replace-missing"]
    assert isinstance(skipped, RejectedItem)
    assert skipped.reason  # message forwarded from the bare variant's adjudication
    assert skipped.reason_code == "ee_replay_target_not_found"
    assert skipped.blocking is False  # EE conserved skips are recorded, not blocking (mirrors SE)

    # Partition is total (no silent drops, no phantoms). Accepted + rejected = input.
    accepted_ids = {op.op_id for op in result.filter_result.accepted_items}
    rejected_ids = {item.item.op_id for item in result.filter_result.rejected_items}
    input_ids = {op.op_id for op in ops}
    assert accepted_ids | rejected_ids == input_ids
    assert accepted_ids & rejected_ids == set()  # disjoint


def test_apply_ee_ops_conserved_content_identical_noop_is_rejected_not_accepted() -> None:
    """§1.8 / I1-strong: an op that produces NO content write must be REJECTED.

    Regression for the #185 conservation leak. EE's per-op ``changed`` signal was
    the seam's OBJECT-IDENTITY signal (``new_state is not base_state``). EE's
    materializer rebuilds the targeted subtree on every REPLACE, so a REPLACE
    whose payload text EQUALS the live text returns a fresh-but-content-equal
    node — object identity reported ``applied=True`` and the op was counted
    ACCEPTED even though it landed NOTHING (no write receipt, no ``ee_replay_noop``
    adjudication). That violated I1's strong form ("accepted ⟺ op landed a
    write"): a silent no-op was overstated as an applied op.

    The write receipt (the identity-pruned content diff) is the ground truth:
    a content-identical no-op mints ZERO receipts. The conserved partition must
    agree — the op lands in the REJECTED lane with ``ee_replay_noop``.
    """
    from lawvm.core.write_receipt import WriteReceipt
    from lawvm.estonia.grafter import apply_ee_ops

    statute = _statute_with_section("5", "Identical text.")
    # REPLACE §5 with a payload whose text is byte-identical to the live text.
    noop = _replace_op(op_id="ee-noop", sequence=1, label="5", text="Identical text.")

    # Ground truth: the write-receipt lane emits ZERO receipts for this op (the
    # identity-pruned diff is empty — no write landed).
    receipts: list[WriteReceipt] = []
    apply_ee_ops(statute, [noop], write_receipts_out=receipts)
    assert receipts == [], "a content-identical no-op must mint no write receipt"

    result = apply_ee_ops_conserved(statute, [noop])

    # The no-op lands in the REJECTED lane (not the accepted lane).
    assert [op.op_id for op in result.applied_ops] == [], (
        "a content-identical no-op REPLACE landed no write and must NOT be "
        "counted accepted (I1-strong conservation leak, #185)."
    )
    assert len(result.skipped_items) == 1
    rejected = result.skipped_items[0]
    assert isinstance(rejected, RejectedItem)
    assert rejected.item.op_id == "ee-noop"
    assert rejected.reason_code == "ee_replay_noop"
    assert rejected.blocking is False

    # Partition stays total + disjoint.
    accepted_ids = {op.op_id for op in result.filter_result.accepted_items}
    rejected_ids = {item.item.op_id for item in result.filter_result.rejected_items}
    assert accepted_ids | rejected_ids == {"ee-noop"}
    assert accepted_ids & rejected_ids == set()


def test_apply_ee_ops_conserved_blocked_occupancy_is_rejected_and_state_preserved() -> None:
    """Production conservation consumes the enforcing seam gate's disposition."""
    statute = IRStatute(
        statute_id="ee/test",
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    text="",
                    attrs={"kehtetu": True},
                ),
            ),
        ),
    )
    op = _replace_op(
        op_id="ee-blocked-tombstone",
        sequence=1,
        label="5",
        text="must not land",
    )

    result = apply_ee_ops_conserved(statute, [op])

    assert result.statute.body is statute.body
    assert result.applied_ops == ()
    assert len(result.skipped_items) == 1
    rejected = result.skipped_items[0]
    assert rejected.item is op
    assert rejected.reason_code == "ee_replay_apply_seam_block_violation"
    assert rejected.blocking
    assert result.conservation_report.is_conserved()


def test_apply_ee_ops_conserved_genuine_write_still_accepted() -> None:
    """The #185 content-diff fix must NOT reclassify a GENUINE write.

    A REPLACE whose payload text differs from the live text lands a real content
    mutation (non-empty identity-pruned diff) and stays ACCEPTED — the fix only
    reclassifies false-positive content-identical no-ops, so every op that truly
    mutated is byte-identically accepted.
    """
    statute = _statute_with_section("5", "Old text.")
    real = _replace_op(op_id="ee-real", sequence=1, label="5", text="New text.")

    result = apply_ee_ops_conserved(statute, [real])

    assert [op.op_id for op in result.applied_ops] == ["ee-real"]
    assert result.skipped_items == ()
    assert result.statute.body.children[0].text == "New text."


def test_apply_ee_ops_conserved_statute_identical_to_bare_variant() -> None:
    """The conserved wrapper mirrors the bare variant — same replay output.

    Both the conserved result's statute field and the bare variant's return
    value are the same replay semantics on the same input; the only difference
    is the typed FilterResult receipt the conserved wrapper adds.
    """
    statute = _statute_with_section("5", "Original.")
    ops = [
        _replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse."),
        _replace_op(op_id="ee-replace-missing", sequence=2, label="99", text="Nytt."),
    ]

    bare_adjudications: list[CompileAdjudication] = []
    bare_statute = apply_ee_ops(statute, list(ops), adjudications_out=bare_adjudications)

    conserved = apply_ee_ops_conserved(statute, ops)

    # The two statutes are byte-identical — same replay semantics, same op order.
    assert bare_statute == conserved.statute
    assert bare_statute.body is not statute.body  # both produced a new body
    # The conserved wrapper preserves the bare variant's adjudication ledger too.
    assert len(bare_adjudications) == 1  # one skip (ee-replace-missing)


def test_apply_ee_ops_conserved_forwards_adjudications_out_when_passed() -> None:
    """When the caller passes an ``adjudications_out`` list, the conserved
    wrapper surfaces the bare variant's adjudications there too — the typed
    carrier does NOT replace the existing descriptive adjudication path.
    Both share the same evidence ledger (mirrors the SE wrapper)."""
    statute = _statute_with_section("5", "Original.")
    ops = [
        _replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse."),
        _replace_op(op_id="ee-replace-missing", sequence=2, label="99", text="Nytt."),
    ]
    adjudications: list[CompileAdjudication] = []
    result = apply_ee_ops_conserved(statute, ops, adjudications_out=adjudications)

    # The conserved wrapper surfaces the bare variant's adjudication ledger.
    assert len(adjudications) == 1
    assert adjudications[0].kind == "ee_replay_target_not_found"
    assert adjudications[0].op_id == "ee-replace-missing"
    # The conserved result still carries the typed partition.
    assert len(result.applied_ops) == 1
    assert len(result.skipped_items) == 1


def test_apply_ee_ops_conserved_does_not_silently_accept_empty_op_id_skip() -> None:
    """§1.8 conservation: a SKIPPED op with an empty op_id must NOT silently
    land in the accepted lane. The op_id keying would drop empty op_ids from
    the skipped set; the conserved wrapper fails loud instead of mis-partitioning.
    (Mirrors the SE conserved wrapper's guard for the same invariant.)"""
    statute = _statute_with_section("5", "Original.")
    ops = [
        LegalOperation(
            op_id="",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "99"),)),  # skipped (not found)
            payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="Nytt."),
            source=OperationSource(statute_id="ee/amend"),
        ),
    ]
    with pytest.raises(ValueError, match="non-empty op_id"):
        apply_ee_ops_conserved(statute, ops)


def test_apply_ee_ops_conserved_rejects_duplicate_op_ids() -> None:
    """§1.8 conservation: duplicate op_ids mis-partition. The conserved wrapper
    fails loud on duplicate op_ids rather than mis-partitioning."""
    statute = _statute_with_section("5", "Original.")
    ops = [
        _replace_op(op_id="dup", sequence=1, label="5", text="Ny 5."),
        LegalOperation(
            op_id="dup",  # shared id with op #1 — not a robust identity
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "99"),)),  # skipped (not found)
            payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="Nytt."),
            source=OperationSource(statute_id="ee/amend"),
        ),
    ]
    with pytest.raises(ValueError, match="unique"):
        apply_ee_ops_conserved(statute, ops)


def test_apply_ee_ops_conserved_supports_blame_map_and_lo_ops_out() -> None:
    """The conserved wrapper forwards the bare variant's out-parameters
    (``blame_map``, ``lo_ops_out``) so existing call-site expectations still
    apply when production routes through the conserved path."""
    statute = _statute_with_section("5", "Original.")
    ops = [_replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse.")]
    blame_map: dict[str, LegalOperation] = {}
    lo_ops: list[LegalOperation] = []

    result = apply_ee_ops_conserved(
        statute,
        ops,
        blame_map=blame_map,
        lo_ops_out=lo_ops,
    )

    # The conserved result still carries the partition...
    assert len(result.applied_ops) == 1
    assert len(result.skipped_items) == 0
    # ...and the bare variant's out-parameters are still populated.
    assert "section:5" in blame_map or any("section" in k for k in blame_map)
    # lo_ops_out accumulates a snapshot of the post-op section-level node tree.
    assert len(lo_ops) >= 1
    assert all(lo.action.value == "replace" or hasattr(lo.action, "value") for lo in lo_ops)


def test_replay_ee_to_pit_routes_apply_through_conserved_wrapper(monkeypatch) -> None:
    """§2.9 guard-liveness fire-drill: the production lane ``replay_ee_to_pit``
    MUST route the apply fold through ``apply_ee_ops_conserved`` (not the bare
    ``apply_ee_ops``) and surface the typed ``FilterResult`` on the
    ``EEPitResult.apply_filter_result`` field.

    The production call must not bypass the conserved wrapper by invoking
    bare ``apply_ee_ops`` directly; doing so would make its accounting guard
    unreachable from the serving lane.

    Drives a synthesized op set through the FULL ``replay_ee_to_pit`` path:

    * one REPLACE §5 op (succeeds — target is in the synthesized base body)
    * one REPLACE §99 op (skips — target not in the base body, surfaces as a
      ``RejectedItem`` with ``reason_code == 'ee_replay_target_not_found'``)

    Mirrors ``test_check_se_official_replay_emits_renumber_receipt_with_migration_rule_id``
    (SE production fire-drill) in shape: drive-through + assertion that the
    typed receipt landed on the production result. Mirrors the
    ``_patch_replay_for_crash_drill`` helper in ``test_ee_guard_liveness.py``
    for the upstream-phase monkeypatches (parse / fetch / plan / filter / pit
    mocks) so the synthesized ops reach the apply fold.
    """
    from types import SimpleNamespace

    from lawvm.estonia import replay as ee_replay
    from lawvm.estonia.grafter import apply_ee_ops_conserved as real_apply_ee_ops_conserved
    from lawvm.estonia.replay import replay_ee_to_pit

    base = IRStatute(
        statute_id="ee/base",
        title="Test statute",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="Original."),),
        ),
    )
    synthesized_ops = [
        _replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse."),
        _replace_op(op_id="ee-replace-missing", sequence=2, label="99", text="Nytt."),
    ]

    amendment_ref = AmendmentRef(
        aktViide="118122025003",
        passed="2025-12-03",
        joustumine="2026-01-01",
    )
    pair_plan = SimpleNamespace(
        grupi_id="g1",
        oracle_id=None,
        source_basis=SimpleNamespace(value="pairwise_terviktekst_delta"),
        comparison_class="commensurable_delta",
        source_adjudication=None,
        oracle_is_base=True,
        oracle_refs=[],
        amendments_to_apply=[amendment_ref],
        base_is_consolidated=True,
        base_refs=[amendment_ref],
    )

    # Spy: replace ``apply_ee_ops_conserved`` in the replay module with a
    # wrapper that records the call and delegates to the real function. If the
    # production lane regresses to bare ``apply_ee_ops``, the spy is never
    # invoked — the §2.9 worst-class silent failure.
    invocations: list[tuple] = []

    def spy_apply_ee_ops_conserved(statute, ops, **kwargs):
        invocations.append((statute, list(ops), dict(kwargs)))
        return real_apply_ee_ops_conserved(statute, ops, **kwargs)

    # Upstream-phase mocks mirror ``_patch_replay_for_crash_drill`` so the
    # synthesized ops reach the apply fold. The bare ``apply_ee_ops`` is NOT
    # patched in the grafter module — the conserved wrapper resolves it via
    # its own module globals, which remain the real implementation. Patching
    # ``ee_replay.apply_ee_ops`` here would only replace the (now-unused)
    # local reference in the replay module that the bare call site no longer
    # touches.
    monkeypatch.setattr(ee_replay, "parse_ee_statute", lambda xml, statute_id: base)
    monkeypatch.setattr(ee_replay, "fetch_rt_xml", lambda akt_viide, archive: b"<base-xml/>")
    monkeypatch.setattr(
        ee_replay,
        "plan_ee_oracle_pair",
        lambda **kw: SimpleNamespace(plan=pair_plan, oracle_xml=b"<oracle-xml/>"),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_filter_cancelled_pending_refs",
        lambda refs, **kw: FilterResult(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_precompose_pending_source_act_commencements",
        lambda refs, **kw: FilterResult(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(ee_replay, "parse_ee_amendment_ops", lambda *a, **kw: synthesized_ops)
    # ``_ee_precompose_pending_amendment_text_patches`` parses real amendment
    # XML for cross-act title-matching; pass through unchanged because the
    # synthesized ops already represent the executable surface.
    monkeypatch.setattr(
        ee_replay,
        "_ee_precompose_pending_amendment_text_patches",
        lambda ops, *, refs, amendment_xml_by_ref: (ops, ()),
    )
    monkeypatch.setattr(ee_replay, "apply_ee_ops_conserved", spy_apply_ee_ops_conserved)
    monkeypatch.setattr(
        ee_replay,
        "compile_timelines_ex",
        lambda base_ir, lo_ops_out, temporal_events=(), checked_transition_history_input=None: SimpleNamespace(
            timelines={},
            absence_admission_context=None,
            required_effect_influence_account=None,
        ),
    )
    monkeypatch.setattr(
        ee_replay,
        "materialize_pit_ex",
        lambda timelines, as_of, base, **kwargs: MaterializationResult(
            materialization_status="materialized",
            statute=base,
            certificate=MaterializationCoverage(as_of=as_of, query_type="governing"),
        ),
    )
    monkeypatch.setattr(ee_replay, "ingest_consolidated", lambda oracle, as_of: oracle)
    monkeypatch.setattr(ee_replay, "verify_consistency", lambda *a, **kw: [])

    result = replay_ee_to_pit("base", "2025-01-01", archive=object())

    # The production lane routed through ``apply_ee_ops_conserved`` — the spy
    # was invoked. If this assertion fails, the production call site has
    # regressed to bare ``apply_ee_ops`` (the §2.9 worst-class silent failure).
    assert invocations, (
        "apply_ee_ops_conserved was not invoked by the production lane — "
        "the production call site may have regressed to bare apply_ee_ops "
        "(§2.9 worst-class silent failure: a guard that exists but is "
        "unreachable from production)."
    )
    assert result.error is None, f"replay_ee_to_pit errored: {result.error!r}"

    # The typed ``FilterResult`` landed on the production result's
    # ``apply_filter_result`` field. Without this assignment, the conserved
    # wrapper's partition is computed and then silently dropped — same §2.9
    # worst-class silent failure (field exists, but is never populated from
    # production).
    assert result.apply_filter_result is not None, (
        "result.apply_filter_result is None — the conserved wrapper was "
        "invoked but the typed FilterResult was not threaded to the production "
        "result carrier (§2.9 worst-class silent failure)."
    )
    assert isinstance(result.apply_filter_result, FilterResult)

    # The additive EE receipt lane is also reachable from production. Only the
    # landed replacement has a receipt; the missing target remains represented
    # by its typed rejection rather than a fabricated write.
    assert result.write_receipts
    assert len(result.write_receipts) == 1
    assert result.write_receipts[0].op_id == "ee-replace-ok-1"
    assert result.write_receipts[0].action == "replace"
    assert invocations[0][2]["write_receipts_out"] is not None

    rejected_items = list(result.apply_filter_result.rejected_items)
    assert len(rejected_items) == 1, [
        (item.item.op_id, item.reason_code) for item in rejected_items
    ]
    rejected = rejected_items[0]
    assert isinstance(rejected, RejectedItem)
    # Full ``replay_ee_to_pit`` pipeline stamps each op with its global sequence
    # (replay.py "renumber to global sequence"), so the rejected op carries the
    # ``-2`` global-sequence suffix here (unlike the direct-``apply_ee_ops`` tests).
    assert rejected.item.op_id == "ee-replace-missing-2"
    assert rejected.reason_code == "ee_replay_target_not_found"
    assert rejected.reason  # message forwarded from the bare variant's adjudication
    assert rejected.blocking is False  # EE conserved skips are recorded, not blocking

    # Accepted lane carries the §5 op; conservation partition is total.
    accepted_ids = {op.op_id for op in result.apply_filter_result.accepted_items}
    rejected_ids = {item.item.op_id for item in result.apply_filter_result.rejected_items}
    # The pipeline stamps each op with its global sequence (see above), so the
    # conserved partition is over the renumbered ids; assert conservation against
    # the input ids carried through that same stamp.
    input_ids = {f"{op.op_id}-{op.sequence}" for op in synthesized_ops}
    assert accepted_ids | rejected_ids == input_ids
    assert accepted_ids & rejected_ids == set()  # disjoint


def test_replay_ee_to_pit_propagates_partial_adjudications_on_apply_raise(monkeypatch) -> None:
    """§2.9 + §1.0/§1.8/§1.10 fire-drill (silent-failure review HIGH #1):

    When ``apply_ee_ops_conserved`` raises mid-apply (e.g. any §1.10 fail-loud
    path under a future EE strict mode, or any other bare-apply exception),
    the production lane ``replay_ee_to_pit`` MUST:

    * preserve the partial adjudication witnesses emitted BEFORE the raise on
      ``EEPitResult.adjudications`` (the §1.0 "evidence is not silently
      destroyed" + §1.8 "no unsupported lane disappears" contracts);
    * append a typed ``ee_replay_apply_raise`` orchestration adjudication per
      §1.10 embed-exception-as-clause-text rule, so a downstream consumer can
      diagnose the apply raise without re-running extraction.

    Mirrors ``test_replay_no_to_pit_strict_action_family_rejects_recovery`` in
    end-to-end assertion shape (the NO precedent pins the same §1.0
    evidence-not-destroyed contract through ``replay_no_to_pit`` with
    ``strict_action_family=True``). Pre-fix state: the EE production caller
    built a LOCAL ``adjudications`` list and early-returned on raise BEFORE the
    ``result.adjudications = [..., *adjudications]`` assignment — bare-apply's
    partial witnesses were silently discarded (the §1.0/§1.8 partial-loss
    failure, silent-failure review HIGH #1). Iter2 W2 closed the
    conserved-wrapper propagate-on-raise contract; iter3 W3 (this test) pins
    the production caller's half of the contract — the wrapper's propagation
    is unreachable from production unless the caller threads
    ``result.adjudications`` directly through ``apply_ee_ops_conserved``.
    """
    from types import SimpleNamespace

    from lawvm.estonia import replay as ee_replay
    from lawvm.estonia.replay import replay_ee_to_pit
    from lawvm.replay_adjudication import CompileAdjudication

    base = IRStatute(
        statute_id="ee/base",
        title="Test statute",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="5", text="Original."),),
        ),
    )
    synthesized_ops = [
        _replace_op(op_id="ee-replace-ok", sequence=1, label="5", text="Ny lydelse."),
        _replace_op(op_id="ee-replace-then-raise", sequence=2, label="99", text="Nytt."),
    ]

    amendment_ref = AmendmentRef(
        aktViide="118122025003",
        passed="2025-12-03",
        joustumine="2026-01-01",
    )
    pair_plan = SimpleNamespace(
        grupi_id="g1",
        oracle_id=None,
        source_basis=SimpleNamespace(value="pairwise_terviktekst_delta"),
        comparison_class="commensurable_delta",
        source_adjudication=None,
        oracle_is_base=True,
        oracle_refs=[],
        amendments_to_apply=[amendment_ref],
        base_is_consolidated=True,
        base_refs=[amendment_ref],
    )

    raise_message = "synthesized mid-apply raise (e.g. strict_action_family=True)"

    # Spy: replace ``apply_ee_ops_conserved`` in the replay module with a
    # wrapper that (a) appends a known pre-raise adjudication to
    # ``adjudications_out`` (mirroring what bare apply does when it processes
    # the synthesized skip op BEFORE the §1.10 fail-loud raise), then (b)
    # raises ValueError. Mirrors the NO precedent at
    # ``test_apply_no_ops_conserved_propagates_recovery_adjudication_on_raise``
    # which drives a synthesized INSERT op into an occupied target under
    # ``strict_action_family=True`` — bare apply first emits the recovery
    # adjudication then raises. Here the synthesised skip + raise is wired
    # through the spy so the EE production caller's on-raise handling is
    # reached through the FULL ``replay_ee_to_pit`` path (the §2.9
    # guard-liveness discipline).
    def spy_apply_ee_ops_conserved(statute, ops, **kwargs):
        adjudications_out = kwargs.get("adjudications_out")
        if adjudications_out is not None:
            adjudications_out.append(
                CompileAdjudication(
                    kind="ee_replay_target_not_found",
                    message=(
                        "Synthesized pre-raise skip adjudication — op target "
                        "not in base body (mirrors bare-apply's per-op skip "
                        "emission BEFORE the §1.10 fail-loud raise)."
                    ),
                    source_statute="ee/amend",
                    blocking=False,
                    phase="replay",
                    op_id="ee-replace-then-raise",
                    detail={
                        "rule_id": "ee_replay_target_not_found",
                        "phase": "replay",
                        "blocking": False,
                    },
                )
            )
        raise ValueError(raise_message)

    # Upstream-phase mocks mirror ``_patch_replay_for_crash_drill`` (same as
    # ``test_replay_ee_to_pit_routes_apply_through_conserved_wrapper``) so the
    # synthesized ops reach the apply fold.
    monkeypatch.setattr(ee_replay, "parse_ee_statute", lambda xml, statute_id: base)
    monkeypatch.setattr(ee_replay, "fetch_rt_xml", lambda akt_viide, archive: b"<base-xml/>")
    monkeypatch.setattr(
        ee_replay,
        "plan_ee_oracle_pair",
        lambda **kw: SimpleNamespace(plan=pair_plan, oracle_xml=b"<oracle-xml/>"),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_filter_cancelled_pending_refs",
        lambda refs, **kw: FilterResult(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(
        ee_replay,
        "_ee_precompose_pending_source_act_commencements",
        lambda refs, **kw: FilterResult(accepted_items=tuple(refs)),
    )
    monkeypatch.setattr(ee_replay, "parse_ee_amendment_ops", lambda *a, **kw: synthesized_ops)
    monkeypatch.setattr(
        ee_replay,
        "_ee_precompose_pending_amendment_text_patches",
        lambda ops, *, refs, amendment_xml_by_ref: (ops, ()),
    )
    monkeypatch.setattr(ee_replay, "apply_ee_ops_conserved", spy_apply_ee_ops_conserved)
    monkeypatch.setattr(
        ee_replay,
        "compile_timelines_ex",
        lambda base_ir, lo_ops_out, temporal_events=(), checked_transition_history_input=None: SimpleNamespace(
            timelines={},
            absence_admission_context=None,
            required_effect_influence_account=None,
        ),
    )
    monkeypatch.setattr(
        ee_replay,
        "materialize_pit_ex",
        lambda timelines, as_of, base, **kwargs: MaterializationResult(
            materialization_status="materialized",
            statute=base,
            certificate=MaterializationCoverage(as_of=as_of, query_type="governing"),
        ),
    )
    monkeypatch.setattr(ee_replay, "ingest_consolidated", lambda oracle, as_of: oracle)
    monkeypatch.setattr(ee_replay, "verify_consistency", lambda *a, **kw: [])

    result = replay_ee_to_pit("base", "2025-01-01", archive=object())

    # The apply raise is surfaced on ``result.error`` (mirrors the pre-fix
    # EE/NO production-caller contract — the partial-loss hole is closed on
    # the adjudications lane, the error-string lane is unchanged).
    assert result.error is not None, (
        "result.error is None despite apply_ee_ops_conserved raising — the "
        "production caller's on-raise handling regressed (§2.9 worst-class "
        "silent failure: a guard that exists but cannot fire)."
    )
    assert "Failed to apply ops" in result.error
    assert raise_message in result.error

    # §1.0 / §1.8 partial-witness preservation: the pre-raise skip adjudication
    # emitted by the spy (mirroring bare-apply's per-op skip emission BEFORE
    # the raise) IS on ``result.adjudications``. Pre-fix the list was empty
    # (the early-return skipped the ``result.adjudications = [...,
    # *adjudications]`` assignment at production-line ~1877).
    pre_raise = [
        a for a in result.adjudications if a.kind == "ee_replay_target_not_found"
    ]
    assert pre_raise, (
        "result.adjudications does not carry the pre-raise ee_replay_target_"
        "not_found witness — the §1.0/§1.8 partial-loss failure (silent-"
        "failure review HIGH #1: pre-fix the early-return discarded "
        "bare-apply's partial witnesses; this assertion fires if the caller "
        "regresses to a local-list-and-early-return shape)."
    )
    assert pre_raise[0].op_id == "ee-replace-then-raise"

    # §1.10 typed orchestration adjudication: ``ee_replay_apply_raise`` IS on
    # the result with ``exception_type`` / ``exception`` / ``clause_text``
    # fields embedded in its ``detail`` (per §1.10 the snippet is the offending
    # context truncated to ~400 chars — here the exception string itself).
    orchestration = next(
        (a for a in result.adjudications if a.kind == "ee_replay_apply_raise"),
        None,
    )
    assert orchestration is not None, (
        "result.adjudications does not carry the typed ee_replay_apply_raise "
        "orchestration adjudication — the §1.10 embed-snippet contract is "
        "unmet (silent-failure review HIGH #1)."
    )
    assert orchestration.detail["exception_type"] == "ValueError"
    assert orchestration.detail["exception"] == raise_message
    assert orchestration.detail["clause_text"] == raise_message  # ≤400 chars
    # The orchestration adjudication is non-blocking — it is a WITNESS, not the
    # gate (mirrors the EE conserved-wrapper's ``RejectedItem.blocking=False``
    # pattern). The blocking gate lives on ``result.error`` (the EE/NO
    # convention for apply-fold failure: it short-circuits ``replay_ee_to_pit``
    # and ``classify_ee_replayability`` maps it to ``REPLAY_ERROR_OTHER``).
    assert orchestration.blocking is False
    assert orchestration.phase == "replay"
    assert orchestration.source_statute == "ee/base"
    assert orchestration.detail["rule_id"] == "ee_replay_apply_raise"
    assert orchestration.detail["family"] == "orchestration_failure"
