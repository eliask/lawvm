"""Hermetic M3 tests: the stigmergic (blackboard) de-facsimile composer.

No network / no model / no real ``visual.py`` — synthetic ``PageSimulacrum``
stacks built by hand + a FAKE knowledge source / adjudicator (canned per-region
replies) + an injected FAKE crop function. Covers the §7 spec's acceptance list:
  * deterministic mark pre-seeding from the §3 metadata (FURNITURE? / GARBLE / OPEN)
  * affordance dispatch (VIEW / EXPAND / PAGE / NOTES / NOTE / PREFIX / DEFER) with
    fakes + budget bounding
  * controller scheduling on the highest-value live region
  * stigmergic fixpoint termination + budget-exhaustion fallback → context_exhausted
  * journal round-trip (byte-identical) + determinism (twice ⇒ identical journal+ledger)
  * verify_ledger still gates the emitted ledger; the M1 single-pass path is unchanged
"""
import json

import pytest

from lawvm.core.source_document.anchors import BBox, SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.ingest.blackboard import (
    AFFORDANCE_DISPATCH,
    AffordanceKind,
    AffordanceRequest,
    BlackboardBudget,
    BlackboardController,
    BudgetLedger,
    DispatchContext,
    Escalation,
    KnowledgeSource,
    Mark,
    MarkKind,
    OwnerLevel,
    Restart,
    SeamAdjudicatorSource,
    SourceOutput,
    Workspace,
    defacsimile_blackboard,
    deserialize_workspace,
    dispatch_affordance,
    parse_affordance_line,
    preseed_workspace,
    serialize_workspace,
)
from lawvm.ingest.defacsimile import (
    DeFacsimileClaim,
    DeFacsimileOp,
    DE_FACSIMILE_JSON_MAPPING_RULE_ID,
    DE_FACSIMILE_JSON_SCALAR_RULE_ID,
    apply_ledger,
    defacsimile,
    verify_ledger,
)
from lawvm.ingest.metadata import NodeMetadata, encode_metadata
from lawvm.ingest.simulacrum import ConvergenceInfo, PageSimulacrum, SpanRef

_DIGEST = "b" * 64
_ROOT_ANCHOR = SourceAnchor(artifact_digest=_DIGEST, locator="manifestation")

def _anchor(page: int) -> SourceAnchor:
    return SourceAnchor(artifact_digest=_DIGEST, locator=f"page={page}", page_num=page)


def _node(
    kind: SourceDocumentNodeKind,
    text: str,
    page: int,
    *,
    meta: NodeMetadata | None = None,
) -> SourceDocumentNode:
    attrs = encode_metadata(meta) if meta is not None else {}
    return SourceDocumentNode(
        kind=kind,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        text=text,
        attrs=attrs,
    )


def _page(page_num: int, nodes: tuple[SourceDocumentNode, ...]) -> PageSimulacrum:
    return PageSimulacrum(
        page_num=page_num,
        nodes=nodes,
        freeform=(),
        convergence=ConvergenceInfo(
            rounds=1, round_hashes=("h",), termination="empty_patch", gate_reasons=(), patches_total=0
        ),
        assurance=AssuranceTier.SINGLE_WITNESS,
        raw_wire_digests=("d",),
    )


def _seam_pages() -> list[PageSimulacrum]:
    """A 2-page stack: a recurring furniture header + a mid-sentence seam split."""
    p1 = _page(
        1,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "HE 1/2015 vp", 1, meta=NodeMetadata(band="top", furniture=True, band_count=2, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "The provision states that", 1, meta=NodeMetadata(band="body", y_order=1, ends_terminal=False)),
        ),
    )
    p2 = _page(
        2,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "HE 1/2015 vp", 2, meta=NodeMetadata(band="top", furniture=True, band_count=2, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "the deadline is extended.", 2, meta=NodeMetadata(band="body", y_order=1, starts_lower=True)),
        ),
    )
    return [p1, p2]


# --------------------------------------------------------------------------- #
# Fakes                                                                       #
# --------------------------------------------------------------------------- #


class _RegionResult:
    def __init__(self, claims, affordances=(), truncated=False):
        self.claims = tuple(claims)
        self.affordances = tuple(affordances)
        self.truncated = truncated


class _FakeAdjudicator:
    """A blackboard-aware adjudicator: canned claims/affordances per region-id set."""

    def __init__(self, plan):
        # plan: dict[frozenset[node-id-str]] -> (claims, affordances)
        self._plan = plan

    def is_available(self) -> bool:
        return True

    def adjudicate_region(self, window, region, region_marks, region_notes):
        key = frozenset(f"p{r.page_num}n{r.node_path[0]}" for r in region if r.node_path)
        claims, affordances = self._plan.get(key, ((), ()))
        return _RegionResult(claims=claims, affordances=affordances)


def _drop_claim(page: int, idx: int) -> DeFacsimileClaim:
    return DeFacsimileClaim(
        op=DeFacsimileOp.DROP_FURNITURE,
        targets=(SpanRef(page, (idx,)),),
        tier=AssuranceTier.MULTI_WITNESS_ADJUDICATED,
        corroborating_producers=("defacsimile_adjudicator", "affordance:recurrence"),
        rationale="fake drop",
    )


def _rejoin_claim(a: SpanRef, b: SpanRef) -> DeFacsimileClaim:
    return DeFacsimileClaim(
        op=DeFacsimileOp.REJOIN,
        targets=(a, b),
        tier=AssuranceTier.SINGLE_WITNESS,
        corroborating_producers=("defacsimile_adjudicator",),
        rationale="fake rejoin",
    )


# --------------------------------------------------------------------------- #
# 1. Pre-seeding                                                             #
# --------------------------------------------------------------------------- #


def test_preseed_furniture_from_band_count() -> None:
    ws = preseed_workspace(_seam_pages())
    furn = [m for m in ws.marks if m.kind is MarkKind.FURNITURE_Q]
    # Two recurring headers (band_count=2) → two FURNITURE? marks.
    assert {m.region[0] for m in furn} == {SpanRef(1, (0,)), SpanRef(2, (0,))}
    assert all(m.producer_id == "preseed:metadata" for m in furn)


def test_preseed_garble_from_freeform_reason() -> None:
    p = _page(
        1,
        (_node(SourceDocumentNodeKind.MATH_REGION, "sum", 1, meta=NodeMetadata(freeform_reason="image_baked")),),
    )
    ws = preseed_workspace([p])
    garble = [m for m in ws.marks if m.kind is MarkKind.GARBLE]
    assert len(garble) == 1
    assert garble[0].region == (SpanRef(1, (0,)),)


def test_preseed_open_continuation_crosses_edge() -> None:
    ws = preseed_workspace(_seam_pages())
    opens = [m for m in ws.marks if m.kind is MarkKind.OPEN]
    assert len(opens) == 1
    # tail = p1 body, head = p2 body
    assert opens[0].region == (SpanRef(1, (1,)), SpanRef(2, (1,)))


def test_preseed_no_open_when_terminal_punctuation() -> None:
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "A complete sentence.", 1, meta=NodeMetadata(y_order=0, ends_terminal=True)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.PARAGRAPH, "Another one.", 2, meta=NodeMetadata(y_order=0, starts_lower=False)),))
    ws = preseed_workspace([p1, p2])
    assert not [m for m in ws.marks if m.kind is MarkKind.OPEN]


# --------------------------------------------------------------------------- #
# 2. Affordance dispatch                                                     #
# --------------------------------------------------------------------------- #


def _ctx(**kw) -> DispatchContext:
    return DispatchContext(
        workspace=kw.get("workspace", Workspace()),
        region=kw.get("region", (SpanRef(1, (0,)),)),
        simulacra=kw.get("simulacra", _seam_pages()),
        budget=kw.get("budget", BlackboardBudget()),
        used=kw.get("used", BudgetLedger()),
        crop_fn=kw.get("crop_fn"),
    )


def test_parse_affordance_lines() -> None:
    page = parse_affordance_line("PAGE 3")
    assert page is not None and page.kind is AffordanceKind.PAGE and page.page_num == 3
    ex = parse_affordance_line("EXPAND 2 5")
    assert ex is not None and ex.kind is AffordanceKind.EXPAND and ex.args == ("2", "5")
    v = parse_affordance_line("VIEW 4 0.1 0.2 0.3 0.4")
    assert v is not None
    assert v.kind is AffordanceKind.VIEW and v.page_num == 4 and v.bbox == (0.1, 0.2, 0.3, 0.4)
    note = parse_affordance_line("NOTE this is furniture")
    assert note is not None
    assert note.kind is AffordanceKind.NOTE and note.note_text == "this is furniture"
    assert parse_affordance_line("DROP p1n0") is None  # an op line, not an affordance


def test_dispatch_view_uses_injected_fake_crop() -> None:
    calls = []

    def fake_crop(manifestation, page_num, bbox, dpi):
        calls.append((page_num, bbox, dpi))
        return b"PNGBYTES"

    ctx = _ctx(crop_fn=fake_crop)
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.VIEW, page_num=2, bbox=(0.0, 0.0, 1.0, 1.0)))
    # The injected crop receives a BBox (the frozen render_region_crop shape),
    # built from the control-line's 4-float region.
    assert calls == [(2, BBox(0.0, 0.0, 1.0, 1.0), 200)]
    assert ctx.view_bytes == [b"PNGBYTES"]
    assert ctx.used.views_used == 1


def test_dispatch_view_bounded_by_max_views() -> None:
    def fake_crop(manifestation, page_num, bbox, dpi):
        return b"X"

    ctx = _ctx(crop_fn=fake_crop, budget=BlackboardBudget(max_views=1))
    for _ in range(3):
        dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 80., 120.)))
    assert ctx.used.views_used == 1  # budget capped at 1


def test_dispatch_view_no_crop_module_is_noop() -> None:
    # crop_fn None and the real lawvm.ingest.visual absent → a guarded no-op.
    ctx = _ctx(crop_fn=None)
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 80., 120.)))
    assert ctx.view_bytes == []


def test_dispatch_view_failure_is_retained_as_typed_witness() -> None:
    def _broken_crop(*_args):
        raise OSError("rasterizer unavailable")

    ctx = _ctx(crop_fn=_broken_crop)
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.VIEW, page_num=2, bbox=(10., 20., 80., 120.)))

    assert ctx.view_bytes == []
    assert len(ctx.view_failures) == 1
    failure = ctx.view_failures[0]
    assert failure.rule_id == "lawvm_blackboard_view_failed"
    assert failure.page_num == 2
    assert failure.detail == "OSError: rasterizer unavailable"


def test_controller_projects_view_failure_from_real_dispatch_path() -> None:
    pages = _seam_pages()
    workspace = preseed_workspace(pages)

    class _ViewSource(KnowledgeSource):
        source_id = "view-source"

        def run(self, workspace, region, simulacra, *, views=()):
            return SourceOutput(
                affordances=(
                    AffordanceRequest(kind=AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 80., 120.)),
                )
            )

    def _broken_crop(*_args):
        raise RuntimeError("view failed")

    result = BlackboardController([_ViewSource()], budget=BlackboardBudget(max_rounds=1), crop_fn=_broken_crop).run(
        pages, workspace
    )

    assert len(result.view_failures) == 1
    assert result.view_failures[0].detail == "RuntimeError: view failed"


def test_dispatch_expand_and_note_and_defer() -> None:
    ws = Workspace()
    region = (SpanRef(1, (1,)),)
    ctx = _ctx(workspace=ws, region=region)
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.EXPAND, args=("1", "2")))
    assert ctx.expanded_pages == [1, 2]
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.NOTE, note_text="a note"))
    assert ws.notes_for(region) == ("a note",)
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.DEFER, note_text="need more"))
    assert any(m.kind is MarkKind.DEFER for m in ws.marks)


def test_dispatch_table_is_total() -> None:
    # Every affordance kind has a handler (the table is total / extensible).
    assert set(AFFORDANCE_DISPATCH) == set(AffordanceKind)


# --------------------------------------------------------------------------- #
# 3. Controller scheduling + fixpoint                                        #
# --------------------------------------------------------------------------- #


def test_controller_schedules_and_reaches_fixpoint() -> None:
    pages = _seam_pages()
    ws = preseed_workspace(pages)
    plan = {
        frozenset({"p1n0"}): ((_drop_claim(1, 0),), ()),
        frozenset({"p2n0"}): ((_drop_claim(2, 0),), ()),
        frozenset({"p1n1", "p2n1"}): ((_rejoin_claim(SpanRef(1, (1,)), SpanRef(2, (1,))),), ()),
    }
    controller = BlackboardController([SeamAdjudicatorSource(_FakeAdjudicator(plan))])
    result = controller.run(pages, ws)
    assert result.termination == "fixpoint"
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, result.ledger, reduced) == []
    # furniture dropped, body rejoined
    assert [c.text for c in reduced.children] == [
        "The provision states that the deadline is extended."
    ]


def test_controller_contest_detected_and_scheduled_first() -> None:
    pages = _seam_pages()
    ws = Workspace()
    region = (SpanRef(1, (1,)),)
    # Two producers post conflicting decisions on the same region.
    ws.post(Mark(kind=MarkKind.DECIDE_DROP, region=region, producer_id="src_a", round=1,
                 claim=_drop_claim(1, 1)))
    ws.post(Mark(kind=MarkKind.DECIDE_KEEP, region=region, producer_id="src_b", round=1,
                 claim=DeFacsimileClaim(op=DeFacsimileOp.KEEP, targets=region,
                                        tier=AssuranceTier.SINGLE_WITNESS,
                                        corroborating_producers=("src_b",))))

    class _Resolver(KnowledgeSource):
        source_id = "resolver"

        def run(self, workspace, region, simulacra, *, views=()):
            # Resolve the contest by KEEPing (deterministic bias to retention).
            return SourceOutput(marks=(Mark(
                kind=MarkKind.DECIDE_KEEP, region=region, producer_id="resolver", round=workspace.round,
                claim=DeFacsimileClaim(op=DeFacsimileOp.KEEP, targets=tuple(region),
                                       tier=AssuranceTier.SINGLE_WITNESS,
                                       corroborating_producers=("resolver",)),
                resolves=workspace.conflict_refs(tuple(region))),))

    controller = BlackboardController([_Resolver()])
    result = controller.run(pages, ws)
    # The CONTESTED region was scheduled and the resolver's KEEP was recorded.
    assert any(m.kind is MarkKind.CONTESTED for m in result.workspace.marks)
    assert any(m.producer_id == "resolver" for m in result.workspace.marks)
    # The resolver's KEEP (posted LAST) supersedes the earlier DROP in the ledger.
    region_claims = [c for c in result.ledger.claims if c.targets == region]
    assert region_claims and all(c.op is DeFacsimileOp.KEEP for c in region_claims)


def test_controller_budget_exhaustion_falls_back_to_context_exhausted() -> None:
    pages = _seam_pages()
    ws = preseed_workspace(pages)

    class _NeverDecides(KnowledgeSource):
        source_id = "never"

        def run(self, workspace, region, simulacra, *, views=()):
            # Posts a NEW candidate every round (band-count regions stay live) but
            # never a decision → the loop must hit the round budget, then residue.
            return SourceOutput(marks=(Mark(
                kind=MarkKind.KEEP_Q, region=region, producer_id=f"never-{workspace.round}",
                round=workspace.round, rationale="stalling"),))

    controller = BlackboardController([_NeverDecides()], budget=BlackboardBudget(max_rounds=3))
    result = controller.run(pages, ws)
    assert result.termination == "budget_exhausted"
    assert result.context_exhausted_regions  # residue typed
    # The residue ledger is verified + the reduced doc keeps all body content.
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, result.ledger, reduced) == []
    # The OPEN body seam was decided by the deterministic fallback (context_exhausted).
    methods = {c.method for c in result.ledger.claims}
    assert "context_exhausted" in methods


# --------------------------------------------------------------------------- #
# 4. Journal round-trip + determinism                                        #
# --------------------------------------------------------------------------- #


def test_workspace_journal_roundtrip_byte_identical() -> None:
    pages = _seam_pages()
    ws = preseed_workspace(pages)
    ws.add_note((SpanRef(1, (1,)),), "carried note")
    ws.post(Mark(kind=MarkKind.DECIDE_REJOIN,
                 region=(SpanRef(1, (1,)), SpanRef(2, (1,))),
                 producer_id="seam_adjudicator", round=2,
                 claim=_rejoin_claim(SpanRef(1, (1,)), SpanRef(2, (1,)))))
    blob = serialize_workspace(ws)
    restored = deserialize_workspace(blob)
    assert serialize_workspace(restored) == blob
    assert restored.notes_for((SpanRef(1, (1,)),)) == ("carried note",)


def test_workspace_deserializer_rejects_scalar_producer_sequence() -> None:
    ws = Workspace()
    ws.post(
        Mark(
            kind=MarkKind.DECIDE_DROP,
            region=(SpanRef(1, (0,)),),
            producer_id="producer",
            round=1,
            claim=_drop_claim(1, 0),
        )
    )
    payload = json.loads(serialize_workspace(ws).decode("utf-8"))
    payload["marks"][0]["claim"]["corroborating_producers"] = "producer"

    with pytest.raises(
        TypeError,
        match=r"ingest\.defacsimile_json\.sequence_shape",
    ):
        deserialize_workspace(json.dumps(payload).encode("utf-8"))


@pytest.mark.parametrize("raw", ["[]", '"not-an-object"'])
def test_workspace_deserializer_rejects_non_object_root(raw: str) -> None:
    """A scalar JSON root must not silently become an empty workspace."""
    with pytest.raises(TypeError, match=DE_FACSIMILE_JSON_MAPPING_RULE_ID):
        deserialize_workspace(raw.encode("utf-8"))


@pytest.mark.parametrize(
    ("field_name", "value"),
    [("producer_id", 0), ("round", "1"), ("rationale", None)],
)
def test_workspace_deserializer_rejects_scalar_mark_fields(
    field_name: str, value: object
) -> None:
    """Mark identity/audit fields must not be stringified or int-coerced."""
    ws = Workspace()
    ws.post(
        Mark(
            kind=MarkKind.DECIDE_DROP,
            region=(SpanRef(1, (0,)),),
            producer_id="producer",
            round=1,
            claim=_drop_claim(1, 0),
        )
    )
    payload = json.loads(serialize_workspace(ws).decode("utf-8"))
    payload["marks"][0][field_name] = value

    with pytest.raises(TypeError, match=DE_FACSIMILE_JSON_SCALAR_RULE_ID):
        deserialize_workspace(json.dumps(payload).encode("utf-8"))


def test_workspace_deserializer_rejects_scalar_claim_method() -> None:
    ws = Workspace()
    ws.post(
        Mark(
            kind=MarkKind.DECIDE_DROP,
            region=(SpanRef(1, (0,)),),
            producer_id="producer",
            round=1,
            claim=_drop_claim(1, 0),
        )
    )
    payload = json.loads(serialize_workspace(ws).decode("utf-8"))
    payload["marks"][0]["claim"]["method"] = 0

    with pytest.raises(TypeError, match=DE_FACSIMILE_JSON_SCALAR_RULE_ID):
        deserialize_workspace(json.dumps(payload).encode("utf-8"))


def test_blackboard_determinism_twice_identical() -> None:
    pages = _seam_pages()
    plan = {
        frozenset({"p1n0"}): ((_drop_claim(1, 0),), ()),
        frozenset({"p2n0"}): ((_drop_claim(2, 0),), ()),
        frozenset({"p1n1", "p2n1"}): ((_rejoin_claim(SpanRef(1, (1,)), SpanRef(2, (1,))),), ()),
    }
    doc1, ws1 = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan))
    doc2, ws2 = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan))
    assert serialize_workspace(ws1) == serialize_workspace(ws2)
    assert ws1.digest() == ws2.digest()
    assert [c.text for c in doc1.root.children] == [c.text for c in doc2.root.children]


# --------------------------------------------------------------------------- #
# 5. verify_ledger gates + M1 unchanged                                      #
# --------------------------------------------------------------------------- #


def test_blackboard_verify_ledger_gates_bad_model_ledger() -> None:
    pages = _seam_pages()

    # A malicious plan: DROP a real body line (would violate NUMERIC/multiset when
    # combined). Use a phantom target so verify_ledger rejects → fallback path.
    bad = DeFacsimileClaim(
        op=DeFacsimileOp.DROP_FURNITURE,
        targets=(SpanRef(9, (9,)),),  # phantom
        tier=AssuranceTier.SINGLE_WITNESS,
        corroborating_producers=("x",),
    )
    plan = {frozenset({"p1n0"}): ((bad,), ())}
    doc, ws = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan))
    # The promoted ledger failed verification → deterministic fallback used; the
    # emitted ledger passes verify_ledger (never emitted unverified) and no phantom.
    reduced = apply_ledger(pages, doc.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, doc.ledger, reduced) == []
    assert all(t.page_num != 9 for c in doc.ledger.claims for t in c.targets)


def test_blackboard_no_adjudicator_uses_deterministic_fallback() -> None:
    pages = _seam_pages()
    doc, ws = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=None)
    reduced = apply_ledger(pages, doc.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, doc.ledger, reduced) == []


def test_m1_single_pass_unchanged_by_mode_default() -> None:
    pages = _seam_pages()
    # The default mode is the M1 single-pass fold; it must not raise and must gate.
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=None)
    reduced = apply_ledger(pages, doc.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, doc.ledger, reduced) == []


def test_defacsimile_blackboard_mode_matches_direct_entry() -> None:
    pages = _seam_pages()
    plan = {frozenset({"p1n0"}): ((_drop_claim(1, 0),), ())}
    via_mode = defacsimile(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan), mode="blackboard")
    direct, _ = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan))
    assert [c.text for c in via_mode.root.children] == [c.text for c in direct.root.children]


def test_defacsimile_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError):
        defacsimile(_seam_pages(), _ROOT_ANCHOR, mode="nonsense")


# --------------------------------------------------------------------------- #
# 6. Store round-trip (ParsedIrStore.put_workspace / get_workspace)          #
# --------------------------------------------------------------------------- #


def test_put_get_workspace_roundtrip_via_store() -> None:
    import tempfile
    from pathlib import Path

    from lawvm.ingest.parsed_store import (
        ParsedIrStore,
        defacsimile_workspace_locator,
    )

    ws = preseed_workspace(_seam_pages())
    ws.post(Mark(kind=MarkKind.DECIDE_REJOIN,
                 region=(SpanRef(1, (1,)), SpanRef(2, (1,))),
                 producer_id="seam_adjudicator", round=1,
                 claim=_rejoin_claim(SpanRef(1, (1,)), SpanRef(2, (1,)))))
    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "parsed.farchive")
        store = ParsedIrStore(path)
        try:
            locator = defacsimile_workspace_locator(_DIGEST, "adjudicated_vision", "v1+compose=blackboard.v1")
            store.put_workspace(locator, ws, source_digest=_DIGEST)
            got = store.get_workspace(locator)
        finally:
            store.close()
    assert got is not None
    assert serialize_workspace(got) == serialize_workspace(ws)


def test_get_workspace_absent_is_none() -> None:
    import tempfile
    from pathlib import Path

    from lawvm.ingest.parsed_store import ParsedIrStore

    with tempfile.TemporaryDirectory() as d:
        path = str(Path(d) / "parsed.farchive")
        store = ParsedIrStore(path)
        try:
            assert store.get_workspace("parsed/nope/x@y/defacsimile_workspace.json") is None
        finally:
            store.close()


# --------------------------------------------------------------------------- #
# 7. SEAM NORM: L2 never originates text (fold copies verbatim)              #
# --------------------------------------------------------------------------- #


def test_seam_norm_composer_never_originates_text() -> None:
    # Every word in the composed tree must appear in the simulacra (verify_ledger
    # check 4). A REJOIN is exact concatenation; the fold copies node text verbatim.
    pages = _seam_pages()
    plan = {
        frozenset({"p1n1", "p2n1"}): ((_rejoin_claim(SpanRef(1, (1,)), SpanRef(2, (1,))),), ()),
    }
    doc, _ = defacsimile_blackboard(pages, _ROOT_ANCHOR, adjudicator=_FakeAdjudicator(plan))
    sim_words = set()
    for p in pages:
        for n in p.nodes:
            sim_words.update(n.text.split())

    def _walk(n):
        for w in n.text.split():
            assert w in sim_words, f"composer originated text: {w!r}"
        for c in n.children:
            _walk(c)

    _walk(doc.root)


# --------------------------------------------------------------------------- #
# 8. EXPAND increment: multi-page (3+) table via carried-open-tail            #
# --------------------------------------------------------------------------- #


def _cell(text: str, page: int) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_CELL,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        text=text,
    )


def _row(text: str, page: int) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_ROW,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        children=(_cell(text, page),),
    )


def _table(text: str, page: int) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        children=(_row(text, page),),
        attrs=encode_metadata(NodeMetadata(y_order=0)),
    )


def _four_page_table() -> list[PageSimulacrum]:
    return [
        _page(1, (_table("alpha", 1),)),
        _page(2, (_table("beta", 2),)),
        _page(3, (_table("gamma", 3),)),
        _page(4, (_table("delta", 4),)),
    ]


class _ExpandThenRejoinAdjudicator:
    """First scheduling (window 1-3) emits EXPAND to reach the open tail on page 4;
    the second (window 1-4) REJOINs all four table fragments into one table."""

    def is_available(self) -> bool:
        return True

    def adjudicate_region(self, window, region, region_marks, region_notes):
        page_nums = tuple(sorted(p.page_num for p in window))
        if 4 not in page_nums:
            # The carried-open table tail is still off-window → widen to reach page 4.
            return _RegionResult(claims=(), affordances=(
                AffordanceRequest(kind=AffordanceKind.EXPAND, args=("1", "4")),
            ))
        rejoin = DeFacsimileClaim(
            op=DeFacsimileOp.REJOIN,
            targets=tuple(SpanRef(n, (0,)) for n in (1, 2, 3, 4)),
            tier=AssuranceTier.SINGLE_WITNESS,
            corroborating_producers=("defacsimile_adjudicator",),
            rationale="multi-page table rejoin after EXPAND",
        )
        return _RegionResult(claims=(rejoin,), affordances=())


def test_expand_increment_joins_four_page_table() -> None:
    pages = _four_page_table()
    ws = preseed_workspace(pages)
    region = (SpanRef(1, (0,)), SpanRef(2, (0,)))
    # Seed an OPEN region on the first seam so the controller schedules it.
    ws.post(Mark(kind=MarkKind.OPEN, region=region, producer_id="test", round=0))
    controller = BlackboardController(
        [SeamAdjudicatorSource(_ExpandThenRejoinAdjudicator())],
        budget=BlackboardBudget(max_rounds=6, max_expansions=2, max_context_pages=4),
    )
    result = controller.run(pages, ws)
    # The EXPAND was recorded on the workspace (reaching the page-4 open tail).
    assert ws.expansion_for(region) == (1, 2, 3, 4)
    assert result.termination == "fixpoint"
    assert any(claim.op is DeFacsimileOp.REJOIN and claim.method == "model_adjudicated" for claim in result.ledger.claims)
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, result.ledger, reduced) == []
    tables = [c for c in reduced.children if c.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 1
    rows = [cell.text for row in tables[0].children for cell in row.children]
    assert rows == ["alpha", "beta", "gamma", "delta"]


def test_expand_bounded_by_max_expansions() -> None:
    ws = Workspace()
    region = (SpanRef(1, (0,)),)
    ctx = _ctx(workspace=ws, region=region, budget=BlackboardBudget(max_expansions=1))
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.EXPAND, args=("1", "2")))
    dispatch_affordance(ctx, AffordanceRequest(kind=AffordanceKind.EXPAND, args=("5", "6")))
    # Only the first EXPAND consumed budget; the second is a no-op.
    assert ctx.used.expansions_used == 1
    assert ws.expansion_for(region) == (1, 2)


# --------------------------------------------------------------------------- #
# 9. GARBLE routed BACK to Level 1 (a finding, NOT a repair)                 #
# --------------------------------------------------------------------------- #


def test_garble_routes_back_to_level_1_as_reread_not_repair() -> None:
    p = _page(
        1,
        (_node(SourceDocumentNodeKind.MATH_REGION, "sum", 1, meta=NodeMetadata(freeform_reason="garbled_source")),),
    )
    controller = BlackboardController([])  # no source needed; preseed already marked GARBLE
    ws = preseed_workspace([p])
    result = controller.run([p], ws)
    assert len(result.rereads) == 1
    rr = result.rereads[0]
    assert rr.region == (SpanRef(1, (0,)),)
    assert rr.reason == "garbled_source"
    # The garble is a FINDING (re-read request) — it never became a claim/edit.
    assert result.ledger.claims == ()


# --------------------------------------------------------------------------- #
# 10. ESCALATE as a condition-and-restarts carrier                          #
# --------------------------------------------------------------------------- #


def test_escalate_affordance_signals_condition_with_restarts() -> None:
    ws = Workspace()
    region = (SpanRef(1, (0,)),)
    ctx = _ctx(workspace=ws, region=region)
    dispatch_affordance(ctx, AffordanceRequest(
        kind=AffordanceKind.ESCALATE, note_text="looks like a Level-1 read defect"))
    esc = ws.unhandled_escalations()
    assert len(esc) == 1
    cond = esc[0]
    assert cond.violated_expectation == "unanticipated"
    assert Restart.DEFER_TO_HUMAN in cond.restarts
    assert cond.suggested_owner is OwnerLevel.ORCHESTRATOR
    assert "Level-1" in cond.rationale


def test_escalate_parse_control_line() -> None:
    req = parse_affordance_line("ESCALATE out of scope contradiction")
    assert req is not None
    assert req.kind is AffordanceKind.ESCALATE
    assert req.note_text == "out of scope contradiction"


def test_escalate_surfaced_in_result_when_unhandled() -> None:
    pages = _seam_pages()
    ws = preseed_workspace(pages)

    class _Escalator(KnowledgeSource):
        source_id = "escalator"

        def run(self, workspace, region, simulacra, *, views=()):
            return SourceOutput(affordances=(
                AffordanceRequest(kind=AffordanceKind.ESCALATE, note_text="unexpected"),
            ))

    controller = BlackboardController([_Escalator()], budget=BlackboardBudget(max_rounds=3))
    result = controller.run(pages, ws)
    assert len(result.escalations) >= 1


def test_escalate_resolution_journaled_and_replays() -> None:
    ws = Workspace()
    region = (SpanRef(1, (0,)),)
    cond = Escalation(
        origin_producer="seam_adjudicator",
        origin_level=OwnerLevel.COMPOSER,
        region=region,
        violated_expectation="table has no header row",
        restarts=(Restart.ROUTE_TO_LEVEL_1, Restart.DEFER_TO_HUMAN),
        suggested_owner=OwnerLevel.LEVEL_1,
        resume_state="seam=1-2;carried_open=table",
        rationale="unexpected headerless table",
    )
    assert ws.signal_escalation(cond)
    assert ws.unhandled_escalations() == (cond,)
    # A handler picks an OFFERED restart → journaled triple; now handled.
    ws.resolve_escalation(cond, Restart.ROUTE_TO_LEVEL_1, OwnerLevel.ORCHESTRATOR)
    assert ws.unhandled_escalations() == ()
    assert len(ws.resolutions) == 1
    assert ws.resolutions[0].chosen_restart is Restart.ROUTE_TO_LEVEL_1
    # The resolution round-trips byte-identically (deterministic replay).
    blob = serialize_workspace(ws)
    restored = deserialize_workspace(blob)
    assert serialize_workspace(restored) == blob
    assert restored.unhandled_escalations() == ()
    assert restored.resolutions[0].chosen_restart is Restart.ROUTE_TO_LEVEL_1


def test_resolve_rejects_unoffered_restart() -> None:
    ws = Workspace()
    cond = Escalation(
        origin_producer="x", origin_level=OwnerLevel.COMPOSER, region=(SpanRef(1, (0,)),),
        violated_expectation="unanticipated", restarts=(Restart.DEFER_TO_HUMAN,),
        suggested_owner=OwnerLevel.HUMAN,
    )
    ws.signal_escalation(cond)
    with pytest.raises(ValueError):
        ws.resolve_escalation(cond, Restart.ABORT_REGION, OwnerLevel.HUMAN)


def test_condition_carriers_extracted_to_conditions_and_re_exported() -> None:
    # The level-neutral condition/restart carriers now LIVE in lawvm.ingest.conditions
    # and are re-exported from blackboard — every existing import site keeps working,
    # and the two module paths bind the SAME objects (a pure mechanical extraction).
    from lawvm.ingest import conditions as C
    from lawvm.ingest import blackboard as B

    assert B.Escalation is C.Escalation
    assert B.EscalationResolution is C.EscalationResolution
    assert B.OwnerLevel is C.OwnerLevel
    assert B.Restart is C.Restart
    # The carriers are fully constructible from the new module and behave identically.
    cond = C.Escalation(
        origin_producer="x",
        origin_level=C.OwnerLevel.LEVEL_1,
        region=(SpanRef(1, (0,)),),
        violated_expectation="unanticipated",
        restarts=(C.Restart.ROUTE_TO_LEVEL_1,),
        suggested_owner=C.OwnerLevel.COMPOSER,
    )
    assert isinstance(cond, B.Escalation)
    assert str(C.Restart.DEFER_TO_HUMAN) == "defer-to-human"
    assert str(C.OwnerLevel.HUMAN) == "human"


# Receiving, conflict and context sequences through actual L2 consumers.
def _body_stack(count=3):
    return tuple(_page(n, (_node(SourceDocumentNodeKind.PARAGRAPH, f"Body {n}: 123 euros.", n),)) for n in range(1, count + 1))


def _keep_mark(refs, producer="keep", *, round=0, resolves=()):
    return Mark(kind=MarkKind.DECIDE_KEEP, region=tuple(refs), producer_id=producer, round=round,
                claim=DeFacsimileClaim(op=DeFacsimileOp.KEEP, targets=tuple(refs),
                                      tier=AssuranceTier.SINGLE_WITNESS, corroborating_producers=()),
                resolves=resolves)


def _opposed_workspace():
    ref = SpanRef(1, (0,))
    first = _keep_mark((ref,))
    drop = Mark(kind=MarkKind.DECIDE_DROP, region=(ref,), producer_id="drop", round=0, claim=_drop_claim(1, 0))
    ws = Workspace()
    ws.post(first)
    ws.post(drop)
    return ws, first, drop


@pytest.mark.parametrize("defect", ("missing", "op", "region", "duplicate", "absorbed", "absent", "tier", "producers"))
def test_decision_binding_receives_prepopulated_and_mutated_journals(defect):
    from dataclasses import replace
    pages = _body_stack(2)
    ref, foreign = SpanRef(1, (0,)), SpanRef(2, (0,))
    good = _keep_mark((ref,))
    if defect == "missing": bad = replace(good, claim=None)
    elif defect == "op": bad = replace(good, claim=_drop_claim(1, 0))
    elif defect == "region": bad = replace(good, region=(foreign,))
    elif defect == "duplicate": bad = replace(good, region=(ref, ref))
    elif defect == "absorbed": bad = replace(good, claim=replace(good.claim, absorbed=(ref,)))
    elif defect == "tier": bad = replace(good, claim=replace(good.claim, tier="single_witness"))
    elif defect == "producers":
        claim = replace(good.claim)
        object.__setattr__(claim, "corroborating_producers", (True,))
        bad = replace(good, claim=claim)
    else: bad = _keep_mark((SpanRef(1, (99,)),))
    ws = Workspace(marks=[bad])
    with pytest.raises(ValueError, match="blackboard.decision_binding"):
        BlackboardController([]).run(pages, ws)
    with pytest.raises(ValueError, match="blackboard.decision_binding"):
        BlackboardController([])._promote(pages, ws)
    ws = Workspace()
    ws.marks.append(bad)
    with pytest.raises(ValueError, match="blackboard.decision_binding"):
        BlackboardController([]).run(pages, ws)


def test_binding_guard_liveness_at_actual_document_consumer(monkeypatch):
    import lawvm.ingest.blackboard as owner
    pages = (_page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Preserved A.", 1),
                       _node(SourceDocumentNodeKind.PARAGRAPH, "Preserved B.", 1))),)
    bad = Mark(kind=MarkKind.DECIDE_KEEP, region=(SpanRef(1, (0,)),), producer_id="foreign", round=0, claim=_drop_claim(1, 1))
    with pytest.raises(ValueError, match="decision_binding"):
        BlackboardController([]).run(pages, Workspace(marks=[bad]))
    monkeypatch.setattr(owner, "_validate_decision", lambda *args: None)
    unsafe = BlackboardController([]).run(pages, Workspace(marks=[bad]))
    reduced = apply_ledger(pages, unsafe.ledger, _ROOT_ANCHOR)
    assert [n.text for n in reduced.children] == ["Preserved A."]
    assert verify_ledger(pages, unsafe.ledger, reduced) == []


def test_changed_order_is_conflict_and_named_resolution_reopens_truthfully():
    from dataclasses import replace
    import lawvm.ingest.blackboard as owner
    refs = (SpanRef(1, (0,)), SpanRef(2, (0,)))
    claim = DeFacsimileClaim(DeFacsimileOp.REORDER, refs, AssuranceTier.SINGLE_WITNESS, ())
    first = Mark(kind=MarkKind.DECIDE_REORDER, region=refs, producer_id="ordering", round=0, claim=claim)
    ws = Workspace()
    assert ws.post(first)
    assert not ws.post(replace(first, round=9))
    second = replace(first, round=1, claim=replace(claim, targets=tuple(reversed(refs))))
    assert ws.post(second)
    assert owner._detect_contests(ws)
    historical = tuple(m for m in ws.marks if m.kind is MarkKind.CONTESTED)
    unresolved = BlackboardController([]).run(_body_stack(2), ws)
    assert unresolved.termination == "stalled" and unresolved.context_exhausted_regions
    assert all(c.method == "context_exhausted" for c in unresolved.ledger.claims)
    resolution = _keep_mark(refs, "resolver", round=2, resolves=ws.conflict_refs(refs))
    assert ws.post(resolution)
    assert not ws.post(replace(resolution, round=3))
    assert not ws.post(first)  # exact old evidence does not reopen the conflict
    assert not owner._live_regions(ws)
    assert tuple(m for m in ws.marks if m.kind is MarkKind.CONTESTED) == historical
    settled = BlackboardController([]).run(_body_stack(2), ws)
    assert settled.termination == "fixpoint" and settled.ledger.claims == (resolution.claim,)
    assert ws.post(replace(second, rationale="new evidence", round=4))
    assert owner._live_regions(ws)
    assert not ws.post(resolution)  # old resolution retry cannot close new population
    assert owner._live_regions(ws)


@pytest.mark.parametrize("bad_refs", ("missing", "duplicate", "foreign", "forward", "superset", "wrong_region"))
def test_resolution_must_bind_all_current_candidate_ids(bad_refs):
    ws, first, second = _opposed_workspace()
    refs = (first.mark_id, second.mark_id)
    if bad_refs == "missing": refs = refs[:1]
    elif bad_refs == "duplicate": refs = (refs[0], refs[0])
    elif bad_refs == "foreign": refs = ("not-this-journal", refs[1])
    elif bad_refs == "forward": refs = (_keep_mark(first.region, "future").mark_id, refs[1])
    elif bad_refs == "superset": refs = (*refs, "extra")
    region = (SpanRef(2, (0,)),) if bad_refs == "wrong_region" else first.region
    with pytest.raises(ValueError, match="resolution_binding"):
        ws.post(_keep_mark(region, "resolver", resolves=refs))


def test_resolution_denominator_keeps_equivalent_producer_assertions_and_stale_refusal():
    from dataclasses import replace
    ws, first, second = _opposed_workspace()
    equivalent = replace(first, producer_id="second witness")
    ws.post(equivalent)
    assert set(ws.conflict_refs(first.region)) == {first.mark_id, second.mark_id, equivalent.mark_id}
    with pytest.raises(ValueError, match="resolution_binding"):
        ws.post(_keep_mark(first.region, "resolver", resolves=(first.mark_id, second.mark_id)))
    resolved = _keep_mark(first.region, "resolver", resolves=ws.conflict_refs(first.region))
    ws.post(resolved)
    ws.post(replace(second, rationale="changed payload", round=1))
    with pytest.raises(ValueError, match="resolution_binding"):
        ws.post(replace(resolved, rationale="stale resolving attempt", round=2))
    restored = deserialize_workspace(serialize_workspace(ws))
    assert restored.conflict_refs(first.region) == ws.conflict_refs(first.region)
    broken = json.loads(serialize_workspace(ws))
    next(m for m in broken["marks"] if m.get("resolves"))["resolves"] = ["foreign"]
    with pytest.raises(ValueError, match="resolution_binding"):
        deserialize_workspace(json.dumps(broken).encode())


@pytest.mark.parametrize("reverse", (False, True))
@pytest.mark.parametrize("absorbed", (False, True))
def test_overlapping_decisions_are_withheld_without_append_order_precedence(reverse, absorbed):
    from dataclasses import replace
    pages = _body_stack(3)
    a, b, c = (SpanRef(n, (0,)) for n in (1, 2, 3))
    if absorbed:
        claim = DeFacsimileClaim(DeFacsimileOp.REJOIN, (a, b), AssuranceTier.SINGLE_WITNESS, (), absorbed=(c,))
        destructive = Mark(kind=MarkKind.DECIDE_REJOIN, region=(a, b, c), producer_id="join", round=0, claim=claim)
        keep = _keep_mark((c,))
    else:
        claim = replace(_drop_claim(1, 0), targets=(a, b))
        destructive = Mark(kind=MarkKind.DECIDE_DROP, region=(a, b), producer_id="drop", round=0, claim=claim)
        keep = _keep_mark((a,))
    marks = [destructive, keep]
    if reverse: marks.reverse()
    result = BlackboardController([]).run(pages, Workspace(marks=marks))
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert [n.text for n in reduced.children] == [p.nodes[0].text for p in pages]
    assert verify_ledger(pages, result.ledger, reduced) == []
    assert result.termination == "stalled" and result.context_exhausted_regions
    assert all(claim.method == "context_exhausted" for claim in result.ledger.claims)


def test_disjoint_and_equivalent_decisions_still_promote():
    from dataclasses import replace
    pages = _body_stack(2)
    first = _keep_mark((SpanRef(1, (0,)),))
    equivalent = replace(first, producer_id="other")
    second = _keep_mark((SpanRef(2, (0,)),))
    result = BlackboardController([]).run(pages, Workspace(marks=[first, equivalent, second]))
    assert result.termination == "fixpoint" and result.ledger.claims == (first.claim, second.claim)
    assert not result.context_exhausted_regions


def test_legacy_healthy_journal_keeps_exact_bytes():
    ref = SpanRef(1, (0,))
    ws = Workspace(marks=[Mark(kind=MarkKind.OPEN, region=(ref,), producer_id="seed", round=0, rationale="legacy")])
    expected = {"marks": [{"kind": "open", "region": [{"page_num": 1, "node_path": [0]}],
                           "producer_id": "seed", "round": 0, "evidence_refs": [],
                           "rationale": "legacy", "claim": None, "escalation": None}],
                "notes": [], "expansions": [], "resolutions": []}
    raw = json.dumps(expected, ensure_ascii=False, sort_keys=True).encode()
    assert serialize_workspace(ws) == raw
    assert serialize_workspace(deserialize_workspace(raw)) == raw


def _open_body_workspace():
    ref = SpanRef(1, (0,))
    ws = Workspace()
    ws.post(Mark(kind=MarkKind.OPEN, region=(ref,), producer_id="seed", round=0))
    return ws, (ref,)


def test_page_note_and_actual_cumulative_window_reach_next_source():
    pages = _body_stack(10)
    ws, region = _open_body_workspace()
    calls = []
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            calls.append(([p.page_num for p in simulacra], workspace.notes_for(region)))
            if len(calls) == 1:
                return SourceOutput(affordances=(AffordanceRequest(AffordanceKind.PAGE, page_num=7),
                                                 AffordanceRequest(AffordanceKind.NOTE, note_text="next input")))
            if len(calls) == 2:
                return SourceOutput(affordances=(AffordanceRequest(AffordanceKind.EXPAND, args=("8", "10")),))
            return SourceOutput()
    result = BlackboardController([Source()], budget=BlackboardBudget(max_context_pages=4)).run(pages, ws)
    assert calls[0] == ([1, 2], ())
    assert calls[1] == ([1, 2, 7], ("next input",))
    assert all(len(window) <= 4 for window, _ in calls)
    assert ws.expansion_for(region) == (7,)
    assert any("context_budget" in m.rationale for m in ws.marks)
    assert result.termination == "stalled"
    assert verify_ledger(pages, result.ledger, apply_ledger(pages, result.ledger, _ROOT_ANCHOR)) == []


def test_note_only_progress_and_duplicate_request_eventually_stall():
    pages = _body_stack(2)
    ws, region = _open_body_workspace()
    seen = []
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            seen.append(workspace.notes_for(region))
            return SourceOutput(affordances=(AffordanceRequest(AffordanceKind.NOTE, note_text="evidence"),))
    result = BlackboardController([Source()]).run(pages, ws)
    assert seen == [(), ("evidence",)]
    assert ws.notes_for(region) == ("evidence",) and result.termination == "stalled"


@pytest.mark.parametrize("affordance", (AffordanceRequest(AffordanceKind.PAGE, page_num=99),
                                      AffordanceRequest(AffordanceKind.EXPAND, args=("4", "2")),
                                      AffordanceRequest(AffordanceKind.EXPAND, args=("3", "6"))))
def test_unavailable_or_over_cap_context_is_named_residue(affordance):
    ctx = _ctx(simulacra=_body_stack(10))
    dispatch_affordance(ctx, affordance)
    assert not ctx.expanded_pages and ctx.workspace.marks[-1].kind is MarkKind.DEFER
    assert ctx.used.expansions_used == ctx.used.pages_read == 0


def test_mandatory_context_over_cap_and_uninterested_source_never_call():
    class Unrelated(KnowledgeSource):
        def wants(self, workspace, region_key): return False
        def run(self, *args, **kwargs): raise AssertionError("unrelated source selected")
    ws, _ = _open_body_workspace()
    result = BlackboardController([Unrelated()], budget=BlackboardBudget(max_context_pages=1)).run(_body_stack(2), ws)
    assert result.termination == "budget_exhausted"
    assert result.context_exhausted_regions
    ws, _ = _open_body_workspace()
    assert BlackboardController([Unrelated()]).run(_body_stack(2), ws).termination == "stalled"


def test_source_cannot_mutate_journal_to_claim_outside_delivered_window():
    pages = _body_stack(5)
    ws, _ = _open_body_workspace()
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            workspace.marks.append(_keep_mark((SpanRef(5, (0,)),)))
            return SourceOutput()
    with pytest.raises(ValueError, match="binding"):
        BlackboardController([Source()]).run(pages, ws)


def test_view_duplicate_and_bboxless_are_explicit_and_bounded():
    calls = []
    def crop(*args): calls.append(args); return b"png"
    ctx = _ctx(crop_fn=crop)
    request = AffordanceRequest(AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 40., 70.))
    dispatch_affordance(ctx, request)
    dispatch_affordance(ctx, request)
    assert len(calls) == ctx.used.views_used == len(ctx.views) == 1
    assert ctx.views[0].bbox == BBox(10., 20., 40., 70.)
    dispatch_affordance(ctx, AffordanceRequest(AffordanceKind.VIEW, page_num=1))
    assert "view_bbox_unavailable" in ctx.view_failures[-1].detail


def test_view_receiving_rejects_other_region_or_source_revision():
    from dataclasses import replace
    from lawvm.ingest.blackboard import receive_views
    ctx = _ctx(crop_fn=lambda *args: b"png")
    dispatch_affordance(ctx, AffordanceRequest(AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 40., 70.)))
    view, = ctx.views
    with pytest.raises(ValueError, match="view_binding"):
        receive_views((view,), (SpanRef(2, (0,)),), ctx.simulacra)
    with pytest.raises(ValueError, match="view_binding"):
        receive_views((view,), ctx.region, tuple(replace(p) for p in ctx.simulacra))


def test_view_reaches_actual_http_payload_with_asymmetric_pdf_bottom_left_crop(monkeypatch):
    import base64
    import hashlib
    import io
    from dataclasses import replace
    from datetime import datetime, timezone
    from PIL import Image
    import lawvm.ingest.llm_backends.defacsimile_adjudicator as receiver
    from lawvm.core.source_document.extraction import SourceManifestation
    image = Image.new("RGB", (100, 200), "red")
    image.paste("blue", (0, 100, 100, 200))
    pdf = io.BytesIO()
    image.save(pdf, format="PDF", resolution=72)
    data = pdf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    manifestation = SourceManifestation(artifact_digest=digest, source_bytes=data, locator="fixture.pdf",
                                        source_role="statute", fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc), media_type="application/pdf")
    node = replace(_node(SourceDocumentNodeKind.PARAGRAPH, "Original 123 euros.", 1),
                   anchor=SourceAnchor(artifact_digest=digest, locator="page=1", page_num=1))
    pages = (_page(1, (node,)),)
    payloads = []
    replies = iter(("VIEW 1 5 10 40 60\nNOTE inspect crop", "KEEP p1n0"))
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return json.dumps({"choices": [{"message": {"content": next(replies)}, "finish_reason": "stop"}]}).encode()
    def urlopen(request, **kwargs):
        payloads.append(json.loads(request.data))
        return Response()
    monkeypatch.setattr(receiver.urllib.request, "urlopen", urlopen)
    ws, region = _open_body_workspace()
    source = SeamAdjudicatorSource(receiver.DeFacsimileAdjudicator(model="fixture"))
    result = BlackboardController([source], manifestation=manifestation, view_dpi=72).run(pages, ws)
    assert len(payloads) == 2 and len(result.views) == 1
    assert isinstance(payloads[0]["messages"][1]["content"], str)
    content = payloads[1]["messages"][1]["content"]
    assert "inspect crop" in content[0]["text"]
    assert "bottom-left" in content[1]["text"] and digest in content[1]["text"]
    raw = base64.b64decode(content[2]["image_url"]["url"].split(",", 1)[1])
    assert raw == result.views[0].png
    crop = Image.open(io.BytesIO(raw)).convert("RGB")
    assert crop.size == (35, 50)
    actual_pixel = crop.getpixel((10, 10))
    assert isinstance(actual_pixel, tuple)
    red, green, blue = actual_pixel
    assert blue > 200 and red < 30 and green < 30  # bottom-left PDF crop is blue
    assert result.termination == "fixpoint"
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert [n.text for n in reduced.children] == ["Original 123 euros."]
    assert verify_ledger(pages, result.ledger, reduced) == []


@pytest.mark.parametrize("rounds", (1, 3))
def test_new_context_and_same_turn_decision_cannot_silently_discard_next_input(rounds):
    pages = _body_stack(2)
    ws, region = _open_body_workspace()
    seen = []
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            seen.append(workspace.notes_for(region))
            return SourceOutput(marks=(_keep_mark(region),),
                                affordances=(AffordanceRequest(AffordanceKind.NOTE, note_text="new evidence"),))
    result = BlackboardController([Source()], budget=BlackboardBudget(max_rounds=rounds)).run(pages, ws)
    if rounds == 1:
        assert result.termination == "budget_exhausted" and result.context_exhausted_regions
        assert all(c.method == "context_exhausted" for c in result.ledger.claims)
        assert any("acquired input awaits" in m.rationale for m in ws.marks)
    else:
        assert seen == [(), ("new evidence",)]
        assert result.termination == "fixpoint" and not result.context_exhausted_regions
        assert result.ledger.claims == (_keep_mark(region).claim,)


def test_adjudicator_cannot_resolve_candidates_that_changed_during_its_call():
    from dataclasses import replace
    ws, first, _second = _opposed_workspace()
    class ChangingAdjudicator:
        def adjudicate_region(self, window, region, marks, notes):
            ws.marks.append(replace(first, producer_id="arrived during call", claim=replace(first.claim, rationale="new source")))
            return _RegionResult((first.claim,))
    with pytest.raises(ValueError, match="resolution_binding"):
        BlackboardController([SeamAdjudicatorSource(ChangingAdjudicator())]).run(_body_stack(2), ws)


def test_transitive_overlap_withholds_entire_population():
    from dataclasses import replace
    pages = _body_stack(3)
    refs = tuple(SpanRef(n, (0,)) for n in (1, 2, 3))
    drop = Mark(kind=MarkKind.DECIDE_DROP, region=refs[:2], producer_id="drop", round=0,
                claim=replace(_drop_claim(1, 0), targets=refs[:2]))
    middle = _keep_mark(refs[1:], "middle")
    last = _keep_mark(refs[2:], "last")
    result = BlackboardController([]).run(pages, Workspace(marks=[drop, middle, last]))
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert [n.text for n in reduced.children] == [p.nodes[0].text for p in pages]
    assert len(result.context_exhausted_regions) == 3
    assert verify_ledger(pages, result.ledger, reduced) == []


def test_external_waiting_depends_on_exact_unhandled_conditions():
    ws = Workspace()
    condition = Escalation(origin_producer="external", origin_level=OwnerLevel.COMPOSER,
                           region=(SpanRef(1, (0,)),), violated_expectation="needs a handler",
                           restarts=(Restart.DEFER_TO_HUMAN,), suggested_owner=OwnerLevel.ORCHESTRATOR)
    ws.signal_escalation(condition)
    assert BlackboardController([]).run(_body_stack(1), ws).termination == "externally_waiting"
    ws.resolve_escalation(condition, Restart.DEFER_TO_HUMAN, OwnerLevel.ORCHESTRATOR)
    assert BlackboardController([]).run(_body_stack(1), ws).termination == "fixpoint"


def test_explicit_resolution_roundtrips_through_actual_parsed_store(tmp_path):
    from lawvm.ingest.parsed_store import ParsedIrStore
    ws, first, _second = _opposed_workspace()
    ws.post(_keep_mark(first.region, "resolver", resolves=ws.conflict_refs(first.region)))
    store = ParsedIrStore(str(tmp_path / "resolved.farchive"))
    try:
        locator = "parsed/test/resolved_workspace.json"
        store.put_workspace(locator, ws, source_digest=_DIGEST)
        restored = store.get_workspace(locator)
    finally:
        store.close()
    assert restored is not None and serialize_workspace(restored) == serialize_workspace(ws)
    result = BlackboardController([]).run(_body_stack(1), restored)
    assert result.termination == "fixpoint" and result.ledger.claims[0].op is DeFacsimileOp.KEEP


def test_real_prompt_window_observes_cumulative_page_cap(monkeypatch):
    import lawvm.ingest.llm_backends.defacsimile_adjudicator as receiver
    payloads = []
    replies = iter(("PAGE 7\nEXPAND 3 6\nNOTE inspect seven", "PAGE 8", "EXPAND 9 10"))
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return json.dumps({"choices": [{"message": {"content": next(replies)}, "finish_reason": "stop"}]}).encode()
    def urlopen(request, **kwargs):
        payloads.append(json.loads(request.data))
        return Response()
    monkeypatch.setattr(receiver.urllib.request, "urlopen", urlopen)
    ws, _ = _open_body_workspace()
    pages = _body_stack(10)
    result = BlackboardController([SeamAdjudicatorSource(receiver.DeFacsimileAdjudicator(model="fixture"))],
                                  budget=BlackboardBudget(max_context_pages=4)).run(pages, ws)
    assert len(payloads) == 3
    for payload, expected in zip(payloads, ((1, 2), (1, 2, 7), (1, 2, 7, 8)), strict=True):
        text = payload["messages"][1]["content"]
        assert tuple(n for n in range(1, 11) if f"--- page {n} ---" in text) == expected
    assert "inspect seven" in payloads[1]["messages"][1]["content"]
    assert result.termination == "stalled" and result.context_exhausted_regions
    assert verify_ledger(pages, result.ledger, apply_ledger(pages, result.ledger, _ROOT_ANCHOR)) == []


def test_window_budget_guard_is_live_at_actual_next_adjudicator_call(monkeypatch):
    from dataclasses import replace
    import lawvm.ingest.blackboard as owner
    pages = _body_stack(6)
    seen = []
    class Adjudicator:
        def adjudicate_region(self, window, region, marks, notes):
            seen.append(tuple(p.page_num for p in window))
            return _RegionResult((), (AffordanceRequest(AffordanceKind.EXPAND, args=("3", "6")),))
    window = owner._source_window
    monkeypatch.setattr(owner, "_source_window", lambda pages, region, expansion, budget: window(pages, region, expansion, replace(budget, max_context_pages=100)))
    ws, _ = _open_body_workspace()
    BlackboardController([SeamAdjudicatorSource(Adjudicator())], budget=BlackboardBudget(max_context_pages=4)).run(pages, ws)
    assert seen[1] == (1, 2, 3, 4, 5, 6)


def test_nonempty_views_require_receiving_support_and_actual_subject_binding():
    from dataclasses import replace
    from lawvm.ingest.llm_backends.defacsimile_adjudicator import DeFacsimileAdjudicator
    ctx = _ctx(crop_fn=lambda *args: b"png")
    dispatch_affordance(ctx, AffordanceRequest(AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 40., 70.)))
    view, = ctx.views
    bad = replace(view, page=replace(view.page))
    with pytest.raises(ValueError, match="view_binding"):
        SeamAdjudicatorSource(DeFacsimileAdjudicator(model="fixture")).run(ctx.workspace, ctx.region, ctx.simulacra, views=(bad,))
    class Unsupported:
        def adjudicate_region(self, window, region, marks, notes):
            raise AssertionError("an image must not be dropped into a text-only call")
    with pytest.raises(TypeError, match="views"):
        SeamAdjudicatorSource(Unsupported()).run(ctx.workspace, ctx.region, ctx.simulacra, views=(view,))


def test_forged_external_resolution_cannot_clear_waiting_at_receiver():
    from lawvm.ingest.blackboard import EscalationResolution
    ws = Workspace()
    condition = Escalation(origin_producer="external", origin_level=OwnerLevel.COMPOSER,
                           region=(SpanRef(1, (0,)),), violated_expectation="needs handler",
                           restarts=(Restart.DEFER_TO_HUMAN,), suggested_owner=OwnerLevel.ORCHESTRATOR)
    ws.signal_escalation(condition)
    ws.resolutions.append(EscalationResolution(condition=condition, chosen_restart=Restart.ABORT_REGION, handler=OwnerLevel.HUMAN))
    with pytest.raises(ValueError, match="escalation_binding"):
        BlackboardController([]).run(_body_stack(1), ws)
    with pytest.raises(ValueError, match="escalation_binding"):
        deserialize_workspace(serialize_workspace(ws))


def test_view_pages_share_the_actual_window_union_before_crop_acquisition():
    crops = []
    def crop(*args): crops.append(args); return b"png"
    ctx = _ctx(simulacra=_body_stack(10), crop_fn=crop, budget=BlackboardBudget(max_context_pages=4, max_views=3))
    for page in (7, 8, 9):
        dispatch_affordance(ctx, AffordanceRequest(AffordanceKind.VIEW, page_num=page, bbox=(10., 20., 40., 70.)))
    assert len(crops) == ctx.used.views_used == len(ctx.views) == 2
    assert ctx.expanded_pages == [7, 8]
    assert any("context_budget" in mark.rationale for mark in ctx.workspace.marks)


def test_context_custody_does_not_depend_on_source_python_equality_or_hash():
    seen = []
    class Source(KnowledgeSource):
        __hash__ = None
        def __eq__(self, other): return True
        def run(self, workspace, region, simulacra, *, views=()):
            seen.append(workspace.notes_for(region))
            return SourceOutput(marks=(_keep_mark(region),), affordances=(AffordanceRequest(AffordanceKind.NOTE, note_text="pending"),))
    ws, _ = _open_body_workspace()
    result = BlackboardController([Source()]).run(_body_stack(1), ws)
    assert seen == [(), ("pending",)] and result.termination == "fixpoint"


def test_prefix_has_explicit_unavailable_residue_in_selected_profile():
    ctx = _ctx()
    dispatch_affordance(ctx, AffordanceRequest(AffordanceKind.PREFIX))
    assert ctx.workspace.marks[-1].kind is MarkKind.DEFER
    assert "prefix_unavailable" in ctx.workspace.marks[-1].rationale


@pytest.mark.parametrize("parent_conflict", (False, True))
def test_nested_ownership_conflicts_on_parent_not_on_siblings(parent_conflict):
    from dataclasses import replace
    table = _table("first", 1)
    row = table.children[0]
    second = replace(row, children=(replace(row.children[0], text="second"),))
    pages = (_page(1, (replace(table, children=(row, second)),)),)
    marks = [_keep_mark((SpanRef(1, (0, 0)),), "first"), _keep_mark((SpanRef(1, (0, 1)),), "second")]
    if parent_conflict:
        marks.append(Mark(kind=MarkKind.DECIDE_DROP, region=(SpanRef(1, (0,)),), producer_id="parent", round=0, claim=_drop_claim(1, 0)))
    result = BlackboardController([]).run(pages, Workspace(marks=marks))
    reduced = apply_ledger(pages, result.ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, result.ledger, reduced) == []
    assert [row.children[0].text for row in reduced.children[0].children] == ["first", "second"]
    assert result.termination == ("stalled" if parent_conflict else "fixpoint")


def test_uninterested_source_cannot_publish_through_applicability_callback():
    pages = _body_stack(5)
    ws, _ = _open_body_workspace()
    class Source(KnowledgeSource):
        def wants(self, workspace, region_key):
            workspace.marks.append(_keep_mark((SpanRef(5, (0,)),)))
            return False
        def run(self, *args, **kwargs): raise AssertionError("uninterested source ran")
    with pytest.raises(ValueError, match="context_binding"):
        BlackboardController([Source()]).run(pages, ws)


@pytest.mark.parametrize("remove", (False, True))
def test_source_cannot_rewrite_or_remove_prior_journal_evidence(remove):
    from dataclasses import replace
    ws, _ = _open_body_workspace()
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            if remove: workspace.marks.clear()
            else: workspace.marks[0] = replace(workspace.marks[0], rationale="rewritten")
            return SourceOutput()
    with pytest.raises(ValueError, match="journal_conservation"):
        BlackboardController([Source()]).run(_body_stack(1), ws)


@pytest.mark.parametrize("affordance", (AffordanceRequest(AffordanceKind.VIEW, page_num=1),
                                       AffordanceRequest(AffordanceKind.PAGE, page_num=99),
                                       AffordanceRequest(AffordanceKind.DEFER, note_text="still need context")))
def test_unavailable_or_deferred_input_with_same_turn_claim_is_unsettled(affordance):
    seen = []
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            seen.append(True)
            return SourceOutput(marks=(_keep_mark(region),), affordances=(affordance,))
    ws, _ = _open_body_workspace()
    result = BlackboardController([Source()]).run(_body_stack(1), ws)
    assert len(seen) == 2 and result.termination == "stalled"
    assert result.context_exhausted_regions
    assert all(claim.method == "context_exhausted" for claim in result.ledger.claims)


def test_later_defer_requires_new_assertion_not_old_retry_even_after_reentry():
    from dataclasses import replace
    ws = Workspace()
    first = _keep_mark((SpanRef(1, (0,)),))
    ws.post(first)
    ws.post(Mark(kind=MarkKind.DEFER, region=first.region, producer_id="request", round=1, rationale="new need"))
    assert not ws.post(replace(first, round=2))
    restored = deserialize_workspace(serialize_workspace(ws))
    pending = BlackboardController([]).run(_body_stack(1), restored)
    assert pending.termination == "stalled" and pending.context_exhausted_regions
    restored.post(replace(first, round=3, rationale="fresh reassessment of the need"))
    settled = BlackboardController([]).run(_body_stack(1), restored)
    assert settled.termination == "fixpoint" and settled.ledger.claims == (first.claim,)


def test_duplicate_failed_view_is_not_reacquired_or_reported_settled():
    crops = []
    def crop(*args): crops.append(args); raise OSError("failed crop")
    class Source(KnowledgeSource):
        def run(self, workspace, region, simulacra, *, views=()):
            return SourceOutput(marks=(_keep_mark(region),), affordances=(AffordanceRequest(AffordanceKind.VIEW, page_num=1, bbox=(10., 20., 40., 70.)),))
    ws, _ = _open_body_workspace()
    result = BlackboardController([Source()], crop_fn=crop).run(_body_stack(1), ws)
    assert len(crops) == 1 and result.termination == "stalled"
    assert result.view_failures and result.context_exhausted_regions
