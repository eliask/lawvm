"""Hermetic Track-C tests: Level-2 de-facsimile fold + verify_ledger + adjudicator.

No network / no model / no fixtures — synthetic ``PageSimulacrum`` stacks built by
hand (per-page node lists with metadata attrs) and a mocked adjudicator ``_chat``.
Covers (spec §2 / the Track-C gate list):
  * the PURE fold + idempotence (fold twice → byte-identical)
  * verify_ledger rejecting phantom-drop / invented-REJOIN-text / multiset-
    violation / claim-disjointness / NUMERIC-change
  * adjudicator parse of canned line replies → claims; repetition-loop → withheld;
    truncation → per-window deterministic fallback
  * the HE-2015/1 defect fixtures: furniture dropped, seam-header dedup'd, annex
    triplicates → one, paragraph rejoined, legit table header KEPT; the "14 §"
    body vs "14" page-number guardrail.
"""
import pytest

from collections.abc import Sequence

from lawvm.core.source_document.anchors import SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.ingest.blackboard import ViewObservation
from lawvm.ingest.defacsimile import (
    DeFacsimileClaim,
    DeFacsimileLedger,
    DeFacsimileOp,
    DeFacsimiledDocument,
    LedgerVerificationError,
    apply_ledger,
    defacsimile,
    verify_ledger,
)
from lawvm.ingest.llm_backends.defacsimile_adjudicator import (
    DeFacsimileAdjudicator,
    document_recurrence,
    parse_window_reply,
)
from lawvm.ingest.metadata import NodeMetadata, encode_metadata
from lawvm.ingest.simulacrum import (
    ConvergenceInfo,
    PageSimulacrum,
    SpanRef,
)

_DIGEST = "a" * 64
_ROOT_ANCHOR = SourceAnchor(artifact_digest=_DIGEST, locator="manifestation")

def _anchor(page: int) -> SourceAnchor:
    return SourceAnchor(artifact_digest=_DIGEST, locator=f"page={page}", page_num=page)


def _node(
    kind: SourceDocumentNodeKind,
    text: str,
    page: int,
    *,
    meta: NodeMetadata | None = None,
    children: tuple[SourceDocumentNode, ...] = (),
    label: str | None = None,
    tier: AssuranceTier = AssuranceTier.SINGLE_WITNESS,
) -> SourceDocumentNode:
    attrs = encode_metadata(meta) if meta is not None else {}
    return SourceDocumentNode(
        kind=kind,
        assurance_tier=tier,
        anchor=_anchor(page),
        text=text,
        children=children,
        label=label,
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


def _cell(text: str, page: int, *, header: bool = False) -> SourceDocumentNode:
    attrs = {"is_header": "1"} if header else {}
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_CELL,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        text=text,
        attrs=attrs,
    )


def _row(cells: tuple[SourceDocumentNode, ...], page: int) -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.TABLE_ROW,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_anchor(page),
        children=cells,
    )


def _reduced_text(root: SourceDocumentNode) -> str:
    parts: list[str] = []

    def _walk(n: SourceDocumentNode) -> None:
        if n.text:
            parts.append(n.text)
        for c in n.children:
            _walk(c)

    _walk(root)
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# The PURE fold + idempotence                                                 #
# --------------------------------------------------------------------------- #


def test_apply_ledger_identity_when_empty() -> None:
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Body one.", 1, meta=NodeMetadata(y_order=0)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.PARAGRAPH, "Body two.", 2, meta=NodeMetadata(y_order=0)),))
    root = apply_ledger([p1, p2], DeFacsimileLedger(), _ROOT_ANCHOR)
    assert [c.text for c in root.children] == ["Body one.", "Body two."]


def test_fold_is_idempotent_byte_identical() -> None:
    p1 = _page(
        1,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "Running header p1", 1, meta=NodeMetadata(band="top", furniture=True, band_count=3, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "A sentence that is split", 1, meta=NodeMetadata(band="body", y_order=1)),
        ),
    )
    p2 = _page(
        2,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "Running header p2", 2, meta=NodeMetadata(band="top", furniture=True, band_count=3, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "across the page break.", 2, meta=NodeMetadata(band="body", y_order=1)),
        ),
    )
    ledger = DeFacsimileLedger(
        claims=(
            DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (0,)),), AssuranceTier.MULTI_WITNESS_ADJUDICATED, ("defacsimile_adjudicator", "affordance:margin_band")),
            DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(2, (0,)),), AssuranceTier.MULTI_WITNESS_ADJUDICATED, ("defacsimile_adjudicator", "affordance:margin_band")),
            DeFacsimileClaim(DeFacsimileOp.REJOIN, (SpanRef(1, (1,)), SpanRef(2, (1,))), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),
        )
    )
    r1 = apply_ledger([p1, p2], ledger, _ROOT_ANCHOR)
    r2 = apply_ledger([p1, p2], ledger, _ROOT_ANCHOR)
    assert _reduced_text(r1) == _reduced_text(r2)
    # furniture gone, paragraph rejoined into one node.
    assert [c.text for c in r1.children] == ["A sentence that is split across the page break."]


# --------------------------------------------------------------------------- #
# verify_ledger rejections                                                    #
# --------------------------------------------------------------------------- #


def _simple_stack() -> list[PageSimulacrum]:
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Alpha beta gamma.", 1, meta=NodeMetadata(y_order=0)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.PARAGRAPH, "Delta epsilon.", 2, meta=NodeMetadata(y_order=0)),))
    return [p1, p2]


def test_verify_rejects_phantom_drop() -> None:
    stack = _simple_stack()
    ledger = DeFacsimileLedger(
        claims=(DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (5,)),), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),)
    )
    reduced = apply_ledger(stack, ledger, _ROOT_ANCHOR)
    v = verify_ledger(stack, ledger, reduced)
    assert any("phantom-drop" in x for x in v)


def test_verify_rejects_claim_disjointness() -> None:
    stack = _simple_stack()
    ledger = DeFacsimileLedger(
        claims=(
            DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (0,)),), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),
            DeFacsimileClaim(DeFacsimileOp.DEDUP_SEAM, (SpanRef(1, (0,)),), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),
        )
    )
    reduced = apply_ledger(stack, ledger, _ROOT_ANCHOR)
    v = verify_ledger(stack, ledger, reduced)
    assert any("claim-disjointness" in x for x in v)


def test_verify_rejects_invented_rejoin_text() -> None:
    stack = _simple_stack()
    ledger = DeFacsimileLedger(
        claims=(DeFacsimileClaim(DeFacsimileOp.REJOIN, (SpanRef(1, (0,)), SpanRef(2, (0,))), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),)
    )
    reduced = apply_ledger(stack, ledger, _ROOT_ANCHOR)
    # honest rejoin passes; now hand a hand-forged reduced tree with invented text.
    forged = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_ROOT_ANCHOR,
        children=(_node(SourceDocumentNodeKind.PARAGRAPH, "Alpha beta gamma. Delta epsilon. INVENTED WORDS", 1),),
    )
    v = verify_ledger(stack, ledger, forged)
    assert any("multiset-violation" in x for x in v)
    # and the honest fold verifies clean.
    assert verify_ledger(stack, ledger, reduced) == []


def test_verify_rejects_multiset_violation_invented_content() -> None:
    stack = _simple_stack()
    ledger = DeFacsimileLedger()
    forged = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_ROOT_ANCHOR,
        children=(_node(SourceDocumentNodeKind.PARAGRAPH, "Alpha beta gamma delta HALLUCINATED.", 1),),
    )
    v = verify_ledger(stack, ledger, forged)
    assert any("multiset-violation" in x for x in v)


def test_verify_rejects_numeric_change() -> None:
    # A body "§ 14" must not silently become "§ 15" in the reduced tree.
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Under § 14 the amount is 500 €.", 1, meta=NodeMetadata(numeric=True, y_order=0)),))
    stack = [p1]
    ledger = DeFacsimileLedger()
    forged = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
        anchor=_ROOT_ANCHOR,
        children=(_node(SourceDocumentNodeKind.PARAGRAPH, "Under § 15 the amount is 500 €.", 1),),
    )
    v = verify_ledger(stack, ledger, forged)
    assert any("numeric-change" in x for x in v)


def test_verify_page_number_14_droppable_but_body_14_paragraph_protected() -> None:
    # Guardrail: a page-number furniture "14" is droppable; a body "14 §" is not.
    page_number = _node(SourceDocumentNodeKind.PARAGRAPH, "14", 1, meta=NodeMetadata(band="bottom", furniture=True, band_count=5, y_order=9))
    body = _node(SourceDocumentNodeKind.PARAGRAPH, "This 14 § governs the case.", 1, meta=NodeMetadata(numeric=True, y_order=0))
    p1 = _page(1, (body, page_number))
    stack = [p1]
    # Dropping the page-number "14" is fine — the body "14" survives.
    drop_ledger = DeFacsimileLedger(
        claims=(DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (1,)),), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),)
    )
    reduced = apply_ledger(stack, drop_ledger, _ROOT_ANCHOR)
    assert verify_ledger(stack, drop_ledger, reduced) == []
    assert "14 §" in _reduced_text(reduced)
    # But dropping the BODY paragraph loses the "14" the page number can't cover.
    drop_body = DeFacsimileLedger(
        claims=(DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (0,)),), AssuranceTier.SINGLE_WITNESS, ("defacsimile_adjudicator",)),)
    )
    reduced2 = apply_ledger(stack, drop_body, _ROOT_ANCHOR)
    v = verify_ledger(stack, drop_body, reduced2)
    assert any("numeric-change" in x for x in v)


# --------------------------------------------------------------------------- #
# Adjudicator: parse of canned line replies → claims                          #
# --------------------------------------------------------------------------- #


class _MockAdjudicator(DeFacsimileAdjudicator):
    """A DeFacsimileAdjudicator whose ``_chat`` returns canned per-window replies."""

    def __init__(self, replies: dict[str, str] | str) -> None:
        super().__init__()
        self._replies = replies

    def is_available(self) -> bool:
        return True

    def _chat(self, system: str, user: str, *, window: str, views: Sequence[ViewObservation] = ()) -> str:
        if isinstance(self._replies, str):
            return self._replies
        return self._replies[window]


def _window_pages() -> list[PageSimulacrum]:
    p1 = _page(
        1,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "Government Proposal HE 1/2015", 1, meta=NodeMetadata(band="top", furniture=True, band_count=4, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "The provision states that", 1, meta=NodeMetadata(band="body", y_order=1)),
        ),
    )
    p2 = _page(
        2,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "Government Proposal HE 1/2015", 2, meta=NodeMetadata(band="top", furniture=True, band_count=4, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "the deadline is extended.", 2, meta=NodeMetadata(band="body", y_order=1)),
        ),
    )
    return [p1, p2]


def test_adjudicator_parses_canned_lines_into_claims() -> None:
    pages = _window_pages()
    reply = "DROP p1n0\nDROP p2n0\nREJOIN p1n1 p2n1\n"
    claims, pathological = parse_window_reply(reply, pages)
    assert not pathological
    ops = sorted(str(c.op) for c in claims)
    assert ops == ["drop_furniture", "drop_furniture", "rejoin"]
    rejoin = next(c for c in claims if c.op is DeFacsimileOp.REJOIN)
    assert rejoin.targets == (SpanRef(1, (1,)), SpanRef(2, (1,)))


def test_adjudicator_tier_multiwitness_when_affordance_fires() -> None:
    pages = _window_pages()
    claims, _ = parse_window_reply("DROP p1n0\n", pages)
    drop = claims[0]
    # p1n0 sits in the top band with recurrence 4 → both affordances fire.
    assert drop.tier is AssuranceTier.MULTI_WITNESS_ADJUDICATED
    assert "affordance:margin_band" in drop.corroborating_producers
    assert "affordance:recurrence" in drop.corroborating_producers


def test_adjudicator_tier_single_witness_when_no_affordance() -> None:
    pages = _window_pages()
    # A REJOIN over body nodes with no margin-band / recurrence affordance.
    claims, _ = parse_window_reply("REJOIN p1n1 p2n1\n", pages)
    assert claims[0].tier is AssuranceTier.SINGLE_WITNESS
    assert claims[0].corroborating_producers == ("defacsimile_adjudicator",)


def test_adjudicator_ignores_invented_ids() -> None:
    pages = _window_pages()
    claims, _ = parse_window_reply("DROP p9n9\nDROP p1n0\n", pages)
    # p9n9 does not exist in this window — it cannot conjure a node.
    assert len(claims) == 1
    assert claims[0].targets == (SpanRef(1, (0,)),)


def test_adjudicator_repetition_loop_withholds_claims() -> None:
    pages = _window_pages()
    loop = "\n".join(["DROP p1n0"] * 20)
    claims, pathological = parse_window_reply(loop, pages)
    assert pathological
    assert claims == []


def test_adjudicator_document_merges_windows_disjoint() -> None:
    pages = _window_pages()
    adj = _MockAdjudicator("DROP p1n0\nDROP p2n0\nREJOIN p1n1 p2n1\n")
    ledger = adj.adjudicate_document(pages)
    # verify_ledger must pass on the produced ledger.
    reduced = apply_ledger(pages, ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, ledger, reduced) == []
    assert [c.text for c in reduced.children] == ["The provision states that the deadline is extended."]


def test_adjudicator_truncation_falls_back_per_window() -> None:
    pages = _window_pages()

    class _TruncAdj(DeFacsimileAdjudicator):
        def is_available(self) -> bool:
            return True

        def _chat(self, system: str, user: str, *, window: str, views: Sequence[ViewObservation] = ()) -> str:
            from lawvm.ingest.llm_backends.defacsimile_adjudicator import (
                AdjudicationTruncated,
            )

            raise AdjudicationTruncated(window=window, detail="truncated")

    result = _TruncAdj().adjudicate_window(pages)
    assert result.truncated
    # compose_pages would REJOIN the split body paragraph (unterminated → lower).
    assert all(c.method == "deterministic_fallback" for c in result.claims)


# --------------------------------------------------------------------------- #
# defacsimile() orchestrator: fallback adapter (Decision 8)                    #
# --------------------------------------------------------------------------- #


def _region_kinds(root: SourceDocumentNode) -> list[SourceDocumentNodeKind]:
    found: list[SourceDocumentNodeKind] = []

    def walk(node: SourceDocumentNode) -> None:
        if node.kind in (
            SourceDocumentNodeKind.MATH_REGION,
            SourceDocumentNodeKind.IMAGE_REGION,
        ):
            found.append(node.kind)
        for child in node.children:
            walk(child)

    walk(root)
    return found


def _rich_child_pages(first_text: str) -> list[PageSimulacrum]:
    """Two paragraphs. The second continues only when ``first_text`` is open."""
    math = _node(
        SourceDocumentNodeKind.MATH_REGION,
        "first formula",
        1,
        tier=AssuranceTier.HUMAN_CONFIRMED,
    )
    image = _node(
        SourceDocumentNodeKind.IMAGE_REGION,
        "second image",
        2,
        tier=AssuranceTier.HUMAN_CONFIRMED,
    )
    first = _node(
        SourceDocumentNodeKind.PARAGRAPH,
        first_text,
        1,
        children=(math,),
        tier=AssuranceTier.HUMAN_CONFIRMED,
    )
    second = _node(
        SourceDocumentNodeKind.PARAGRAPH,
        "continues here.",
        2,
        children=(image,),
        tier=AssuranceTier.HUMAN_CONFIRMED,
    )
    return [_page(1, (first,)), _page(2, (second,))]


def test_defacsimile_rejoin_keeps_later_rich_children() -> None:
    # A continuation join arranges the paragraph containers. It must carry the
    # later image child, and the content tier stays human-confirmed.
    pages = _rich_child_pages("A sentence")
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=None)
    assert [child.text for child in doc.root.children] == ["A sentence continues here."]
    assert _region_kinds(doc.root) == [
        SourceDocumentNodeKind.MATH_REGION,
        SourceDocumentNodeKind.IMAGE_REGION,
    ]
    assert doc.root.children[0].assurance_tier is AssuranceTier.HUMAN_CONFIRMED
    assert doc.root.assurance_tier is AssuranceTier.HUMAN_CONFIRMED
    assert verify_ledger(pages, doc.ledger, doc.root) == []


def test_verify_ledger_rejects_rejoin_that_omits_later_child() -> None:
    # The old fold kept only the first part's children. Joined text still
    # satisfies the word multiset, so the production verifier must reject the
    # missing image node itself.
    pages = _rich_child_pages("A sentence")
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=None)
    first = pages[0].nodes[0]
    omitted = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=AssuranceTier.HUMAN_CONFIRMED,
        anchor=_ROOT_ANCHOR,
        children=(
            SourceDocumentNode(
                kind=SourceDocumentNodeKind.PARAGRAPH,
                assurance_tier=AssuranceTier.HUMAN_CONFIRMED,
                anchor=first.anchor,
                text="A sentence continues here.",
                children=first.children,
                attrs=dict(first.attrs),
            ),
        ),
    )
    violations = verify_ledger(pages, doc.ledger, omitted)
    assert violations
    assert any("omitted-descendant" in item and "image_region" in item for item in violations)
    assert not any("multiset-violation" in item for item in violations)


def test_defacsimile_complete_sentence_does_not_join_rich_children() -> None:
    pages = _rich_child_pages("Complete sentence.")
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=None)
    assert len(doc.root.children) == 2
    assert doc.ledger.claims == ()
    assert _region_kinds(doc.root) == [
        SourceDocumentNodeKind.MATH_REGION,
        SourceDocumentNodeKind.IMAGE_REGION,
    ]
    assert all(
        child.assurance_tier is AssuranceTier.HUMAN_CONFIRMED for child in doc.root.children
    )
    assert verify_ledger(pages, doc.ledger, doc.root) == []


def test_defacsimile_none_adjudicator_uses_deterministic_fallback() -> None:
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "A sentence continuing", 1, meta=NodeMetadata(y_order=0)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.PARAGRAPH, "onto the next page.", 2, meta=NodeMetadata(y_order=0)),))
    doc = defacsimile([p1, p2], _ROOT_ANCHOR, adjudicator=None)
    assert isinstance(doc, DeFacsimiledDocument)
    assert doc.page_count == 2
    assert all(c.method == "deterministic_fallback" for c in doc.ledger.claims)
    assert [c.text for c in doc.root.children] == ["A sentence continuing onto the next page."]


def test_defacsimile_falls_back_when_model_ledger_fails_verification() -> None:
    pages = _window_pages()
    # A model that emits a phantom drop → verify fails → deterministic fallback.
    bad = _MockAdjudicator("DROP p1n5\n")
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=bad)
    assert all(c.method == "deterministic_fallback" for c in doc.ledger.claims)
    # verify passes on the emitted (fallback) ledger.
    assert verify_ledger(pages, doc.ledger, doc.root) == []


def test_defacsimile_uses_model_ledger_when_it_verifies() -> None:
    pages = _window_pages()
    good = _MockAdjudicator("DROP p1n0\nDROP p2n0\nREJOIN p1n1 p2n1\n")
    doc = defacsimile(pages, _ROOT_ANCHOR, adjudicator=good)
    assert any(c.method == "model_adjudicated" for c in doc.ledger.claims)


# --------------------------------------------------------------------------- #
# HE-2015/1 defect fixtures (spec §2 / §8)                                     #
# --------------------------------------------------------------------------- #


def test_he_defect_annex_triplicate_dedup_to_one() -> None:
    # The same annex boilerplate line recurs on 3 consecutive pages at the seam.
    def annex(page: int) -> SourceDocumentNode:
        return _node(SourceDocumentNodeKind.PARAGRAPH, "Annex I boilerplate clause.", page, meta=NodeMetadata(band="body", band_count=3, y_order=0))

    pages = [_page(1, (annex(1),)), _page(2, (annex(2),)), _page(3, (annex(3),))]
    adj = _MockAdjudicator(
        {
            "1+2": "DEDUP p1n0 p2n0\n",
            "2+3": "DEDUP p2n0 p3n0\n",
        }
    )
    ledger = adj.adjudicate_document(pages)
    reduced = apply_ledger(pages, ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, ledger, reduced) == []
    # triplicate collapsed to exactly one.
    assert [c.text for c in reduced.children] == ["Annex I boilerplate clause."]


def test_he_defect_legit_table_header_kept_not_dedup() -> None:
    # A printed table's per-page header is a legitimate repeat → KEEP, not DEDUP.
    def table(page: int) -> SourceDocumentNode:
        return _node(
            SourceDocumentNodeKind.TABLE,
            "",
            page,
            meta=NodeMetadata(band="body", y_order=0),
            children=(
                _row((_cell("Year", page, header=True), _cell("Sum", page, header=True)), page),
                _row((_cell(f"201{page}", page), _cell(f"{page}00", page)), page),
            ),
        )

    pages = [_page(1, (table(1),)), _page(2, (table(2),))]
    adj = _MockAdjudicator({"1+2": "KEEP p2n0\n"})
    ledger = adj.adjudicate_document(pages)
    reduced = apply_ledger(pages, ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, ledger, reduced) == []
    # both table blocks survive (a KEEP is non-destructive).
    assert sum(1 for c in reduced.children if c.kind is SourceDocumentNodeKind.TABLE) == 2


def test_he_defect_table_rejoin_absorbs_repeated_header() -> None:
    # A multi-page table: page-2 leading table continues page-1's; its repeated
    # header row is ABSORBED (Decision 3), not re-emitted.
    t1 = _node(
        SourceDocumentNodeKind.TABLE,
        "",
        1,
        meta=NodeMetadata(band="body", y_order=0),
        children=(
            _row((_cell("Year", 1, header=True), _cell("Sum", 1, header=True)), 1),
            _row((_cell("2011", 1), _cell("100", 1)), 1),
        ),
    )
    t2 = _node(
        SourceDocumentNodeKind.TABLE,
        "",
        2,
        meta=NodeMetadata(band="body", y_order=0),
        children=(
            _row((_cell("Year", 2, header=True), _cell("Sum", 2, header=True)), 2),
            _row((_cell("2012", 2), _cell("200", 2)), 2),
        ),
    )
    pages = [_page(1, (t1,)), _page(2, (t2,))]
    # REJOIN the two tables, absorbing page-2's repeated header row (p2n0's row 0).
    ledger = DeFacsimileLedger(
        claims=(
            DeFacsimileClaim(
                DeFacsimileOp.REJOIN,
                (SpanRef(1, (0,)), SpanRef(2, (0,))),
                AssuranceTier.SINGLE_WITNESS,
                ("defacsimile_adjudicator",),
                absorbed=(SpanRef(2, (0, 0)),),
            ),
        )
    )
    reduced = apply_ledger(pages, ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, ledger, reduced) == []
    tables = [c for c in reduced.children if c.kind is SourceDocumentNodeKind.TABLE]
    assert len(tables) == 1
    merged = tables[0]
    # data rows preserved; the second "Year"/"Sum" header row absorbed (one header).
    header_rows = sum(
        1 for r in merged.children if any(c.attrs.get("is_header") == "1" for c in r.children)
    )
    assert header_rows == 1
    txt = _reduced_text(merged)
    assert "2011" in txt and "2012" in txt


def test_he_defect_seam_header_dedup_and_furniture_drop_and_rejoin() -> None:
    # Combined: running header dropped both pages, body paragraph rejoined.
    p1 = _page(
        1,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "HE 1/2015 vp", 1, meta=NodeMetadata(band="top", furniture=True, band_count=6, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "Section 3 provides for the transfer of", 1, meta=NodeMetadata(band="body", y_order=1)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "1", 1, meta=NodeMetadata(band="bottom", furniture=True, band_count=6, y_order=9)),
        ),
    )
    p2 = _page(
        2,
        (
            _node(SourceDocumentNodeKind.PARAGRAPH, "HE 1/2015 vp", 2, meta=NodeMetadata(band="top", furniture=True, band_count=6, y_order=0)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "competence to the new authority.", 2, meta=NodeMetadata(band="body", y_order=1)),
            _node(SourceDocumentNodeKind.PARAGRAPH, "2", 2, meta=NodeMetadata(band="bottom", furniture=True, band_count=6, y_order=9)),
        ),
    )
    adj = _MockAdjudicator("DROP p1n0\nDROP p1n2\nDROP p2n0\nDROP p2n2\nREJOIN p1n1 p2n1\n")
    ledger = adj.adjudicate_document([p1, p2])
    reduced = apply_ledger([p1, p2], ledger, _ROOT_ANCHOR)
    assert verify_ledger([p1, p2], ledger, reduced) == []
    assert [c.text for c in reduced.children] == [
        "Section 3 provides for the transfer of competence to the new authority."
    ]


# --------------------------------------------------------------------------- #
# CONSERVATISM: the model over-calls DROP/DEDUP/REJOIN; the deterministic gates #
# bias hard toward KEEP so real content (a heading, a body line, an ambiguous   #
# node) is never silently lost. A false DROP (MISSING) >> a missed furniture    #
# line (EXTRA).                                                                  #
# --------------------------------------------------------------------------- #


def _mixed_window() -> list[PageSimulacrum]:
    """A window with a furniture line + a legit repeat + real headings + a body
    line the model might mis-label furniture. No band/recurrence metadata — the
    conservatism must work from text/kind + the cross-page recurrence witness."""
    p1 = _page(
        1,
        (
            _node(SourceDocumentNodeKind.HEADING, "HE 1/2015 vp", 1, meta=NodeMetadata(y_order=0)),   # running header (recurs)
            _node(SourceDocumentNodeKind.HEADING, "2 Ehdotetut muutokset", 1, meta=NodeMetadata(y_order=1)),  # REAL heading
            _node(SourceDocumentNodeKind.PARAGRAPH, "Tämä on oikeaa tekstiä joka jatkuu", 1, meta=NodeMetadata(y_order=2)),  # real body (unterminated)
        ),
    )
    p2 = _page(
        2,
        (
            _node(SourceDocumentNodeKind.HEADING, "HE 1/2015 vp", 2, meta=NodeMetadata(y_order=0)),   # running header (recurs)
            _node(SourceDocumentNodeKind.PARAGRAPH, "seuraavalle sivulle asti.", 2, meta=NodeMetadata(y_order=1)),  # continuation
            _node(SourceDocumentNodeKind.PARAGRAPH, "3", 2, meta=NodeMetadata(y_order=9)),  # bare page number
        ),
    )
    return [p1, p2]


def test_conservatism_uncorroborated_drop_downgraded_to_keep() -> None:
    # The model DROPs a real heading ("2 Ehdotetut muutokset") as "furniture". It
    # neither recurs nor is a page number → NOT chrome → DOWNGRADED to KEEP.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DROP p1n1\n", pages, rec)
    assert len(claims) == 1
    assert claims[0].op is DeFacsimileOp.KEEP
    assert claims[0].targets == (SpanRef(1, (1,)),)
    assert "downgraded to KEEP" in claims[0].rationale


def test_conservatism_recurring_running_header_drop_honored() -> None:
    # "HE 1/2015 vp" recurs across p1 and p2 → deterministic chrome → DROP honored.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DROP p1n0\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.DROP_FURNITURE
    assert claims[0].targets == (SpanRef(1, (0,)),)


def test_conservatism_bare_page_number_drop_honored() -> None:
    # A lone "3" is a bare page number → chrome → DROP honored.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DROP p2n2\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.DROP_FURNITURE


def test_conservatism_body_line_mislabeled_furniture_kept() -> None:
    # The model mis-calls a real body line "furniture"; it is not chrome → KEEP.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DROP p1n2\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.KEEP  # real body content survives


def test_conservatism_spurious_dedup_of_distinct_content_downgraded() -> None:
    # DEDUP of two DISTINCT lines is not a near-duplicate → KEEP the second, never
    # delete distinct content.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DEDUP p1n1 p1n2\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.KEEP
    assert claims[0].targets == (SpanRef(1, (2,)),)


def test_conservatism_genuine_dedup_of_near_duplicate_honored() -> None:
    # The two "HE 1/2015 vp" running headers ARE near-duplicates → DEDUP honored.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DEDUP p1n0 p2n0\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.DEDUP_SEAM
    assert claims[0].targets == (SpanRef(2, (0,)),)


def test_conservatism_rejoin_refused_when_folding_a_heading() -> None:
    # The model REJOINs a HEADING into the following paragraph — refused (would
    # destroy the section boundary); both parts KEPT as separate nodes.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("REJOIN p1n1 p1n2\n", pages, rec)
    assert all(c.op is DeFacsimileOp.KEEP for c in claims)
    assert {c.targets[0] for c in claims} == {SpanRef(1, (1,)), SpanRef(1, (2,))}


def test_conservatism_rejoin_refused_when_both_paragraphs_complete() -> None:
    # Two ALREADY-COMPLETE paragraphs (first ends terminal) are not a seam-split;
    # REJOIN refused (would flatten structure into a continuous block).
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Ensimmäinen kappale päättyy.", 1, meta=NodeMetadata(y_order=0)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.PARAGRAPH, "Toinen kappale alkaa.", 2, meta=NodeMetadata(y_order=0)),))
    pages = [p1, p2]
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("REJOIN p1n0 p2n0\n", pages, rec)
    assert all(c.op is DeFacsimileOp.KEEP for c in claims)


def test_conservatism_rejoin_genuine_midsentence_split_honored() -> None:
    # A genuine split (first ends WITHOUT terminal punctuation, second starts
    # lower-case) → REJOIN honored.
    pages = _mixed_window()
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("REJOIN p1n2 p2n1\n", pages, rec)
    assert claims[0].op is DeFacsimileOp.REJOIN
    assert claims[0].targets == (SpanRef(1, (2,)), SpanRef(2, (1,)))


def test_conservatism_confirmed_chrome_drop_propagates_to_all_recurrences() -> None:
    # The model DROPs "HE 1/2015 vp" on one page only; the deterministic propagation
    # extends the drop to EVERY recurrence (the identical running header) — closing
    # the residual EXTRA the model's uneven per-page coverage leaves. Never touches
    # content (only the model-confirmed, recurring header line).
    pages = _mixed_window()
    adj = _MockAdjudicator({"1+2": "DROP p2n0\n"})  # model drops the p2 header only
    ledger = adj.adjudicate_document(pages)
    dropped = {
        (r.page_num, r.node_path)
        for c in ledger.claims
        if c.op is DeFacsimileOp.DROP_FURNITURE
        for r in c.targets
    }
    # BOTH header occurrences dropped (p1n0 propagated from the model's p2n0 DROP).
    assert (1, (0,)) in dropped and (2, (0,)) in dropped
    # The real heading + body are NEVER dropped.
    reduced = apply_ledger(pages, ledger, _ROOT_ANCHOR)
    assert verify_ledger(pages, ledger, reduced) == []
    txt = _reduced_text(reduced)
    assert "2 Ehdotetut muutokset" in txt
    assert "HE 1/2015 vp" not in txt


def test_conservatism_pageno_glued_running_header_is_chrome() -> None:
    # "4HE 1/2015 vp" — a page number glued to the recurring running header — is
    # chrome once the leading page-number is stripped and the residual recurs.
    p1 = _page(1, (_node(SourceDocumentNodeKind.HEADING, "HE 1/2015 vp", 1, meta=NodeMetadata(y_order=0)),))
    p2 = _page(2, (_node(SourceDocumentNodeKind.HEADING, "HE 1/2015 vp", 2, meta=NodeMetadata(y_order=0)),))
    p3 = _page(3, (_node(SourceDocumentNodeKind.HEADING, "4HE 1/2015 vp", 3, meta=NodeMetadata(y_order=0)),))
    pages = [p1, p2, p3]
    rec = document_recurrence(pages)
    claims, _ = parse_window_reply("DROP p3n0\n", [p2, p3], rec)
    assert claims[0].op is DeFacsimileOp.DROP_FURNITURE


def test_verify_error_raised_only_via_orchestrator_guard() -> None:
    # The orchestrator NEVER emits an unverified ledger — even the fallback is
    # verified; a fabricated un-foldable state would raise. Here we assert the
    # public contract that a passing doc's ledger verifies clean.
    p1 = _page(1, (_node(SourceDocumentNodeKind.PARAGRAPH, "Only body.", 1, meta=NodeMetadata(y_order=0)),))
    doc = defacsimile([p1], _ROOT_ANCHOR, adjudicator=None)
    assert verify_ledger([p1], doc.ledger, doc.root) == []
    with pytest.raises(LedgerVerificationError):
        # A directly-forged ledger with a phantom drop, fed to a strict re-check,
        # is what the orchestrator guards against; simulate the raise path.
        bad = DeFacsimileLedger(
            claims=(DeFacsimileClaim(DeFacsimileOp.DROP_FURNITURE, (SpanRef(1, (7,)),), AssuranceTier.SINGLE_WITNESS, ("x",)),)
        )
        reduced = apply_ledger([p1], bad, _ROOT_ANCHOR)
        if verify_ledger([p1], bad, reduced):
            raise LedgerVerificationError("phantom")
