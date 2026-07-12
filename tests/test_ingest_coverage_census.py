"""Deterministic OMISSION census hermetic tests (no backend / PDF lib / model).

Drives ``ingest.coverage_census`` on SYNTHETIC ``PageElements`` + a real born-digital
simulacrum, proving the DROP blind-spot fix: a seeded dropped section/op surfaces
both an ``pdf.omission_suspect`` (its ink region claimed by no emitted unit) and a
``pdf.sequence_gap`` (the ``§`` ordinal hole); a clean page flags NOTHING; page-number
furniture is distinguished by GEOMETRY (not flagged when unclaimed); and a printed
page-number gap surfaces as a dropped-page sequence gap. Ingest-carrier family.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from lawvm.core.source_document.anchors import BBox
from lawvm.core.source_document.coverage import RegionOwnership, ResidualFamily
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.ingest.born_digital import born_digital_page
from lawvm.ingest.coverage_census import (
    ink_regions_from_page_elements,
    page_census,
    page_ordinals,
    run_census,
    section_ordinals,
    sequence_gap_residuals,
)
from lawvm.ingest.page_elements import PageElements, PageLine
from lawvm.ingest.simulacrum import PageSimulacrum

PAGE_H = 800.0
PAGE_W = 500.0
DIGEST = "a" * 64


def _man() -> SourceManifestation:
    return SourceManifestation(
        artifact_digest=DIGEST,
        source_bytes=b"%PDF-1.4",
        locator="doc.pdf",
        source_role="government_proposal_draft",
        fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        media_type="application/pdf",
    )


def _pl(
    text: str,
    y_order: int,
    *,
    x0: float = 60.0,
    top: float,
    h: float = 12.0,
    w: float = 380.0,
    band: str = "body",
) -> PageLine:
    return PageLine(
        text=text,
        y_order=y_order,
        bbox=BBox(x0=x0, y0=top - h, x1=x0 + w, y1=top),
        band=band,
        indent=int(x0 // 18),
    )


def _sectioned_page(page_num: int = 1) -> PageElements:
    """Title + three ``§`` sections (3/4/5) + bottom page-number furniture."""
    lines = [
        _pl("LAKI VALMISTEVEROSTA", 0, top=770, band="top"),
        _pl("3 §", 1, top=752),
        _pl("Kolmannen pykalan sisalto jatkuu tassa kohdassa aivan.", 2, top=738),
        _pl("4 §", 3, top=716),
        _pl("Sen lisaksi, mita 1 momentissa saadetaan, hakijalle nyt", 4, top=700),
        _pl("palautetaan valmisteveroa nelja senttia litralta seka", 5, top=686),
        _pl("muita maksuja koskevien saannosten mukaisesti kaikki.", 6, top=672),
        _pl("5 §", 7, top=650),
        _pl("Viidennen pykalan teksti tulee kokonaan tahan kohtaan nyt.", 8, top=636),
        _pl("12", 9, top=40, band="bottom"),
    ]
    return PageElements(
        page_num=page_num,
        lines=tuple(x.text for x in lines),
        page_lines=tuple(lines),
        page_width=PAGE_W,
        page_height=PAGE_H,
    )


def _drop_units(sim: PageSimulacrum, first_words: set[str]) -> PageSimulacrum:
    """Return a simulacrum with the units whose head starts with any given token removed."""
    kept = tuple(
        n
        for n in sim.nodes
        if n.text.split("\n", 1)[0].split(" ", 1)[0] not in first_words
    )
    return PageSimulacrum(
        page_num=sim.page_num,
        nodes=kept,
        freeform=sim.freeform,
        convergence=sim.convergence,
        assurance=sim.assurance,
        raw_wire_digests=sim.raw_wire_digests,
    )


# --------------------------------------------------------------------------- #
# Clean page — the no-false-flag baseline.                                      #
# --------------------------------------------------------------------------- #


def test_clean_page_flags_nothing_and_furniture_is_claimed() -> None:
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    led = run_census([pe], [sim], artifact_digest=DIGEST)
    assert led.omission_count == 0
    assert led.sequence_residuals == ()
    (pc,) = led.pages
    assert pc.coverage_ratio == 1.0
    # The bottom "12" is recognized as furniture by geometry AND claimed by a unit.
    assert pc.ink_furniture == 1
    ink = ink_regions_from_page_elements(pe, page_count=1)
    assert any(r.is_furniture and r.text.strip() == "12" for r in ink)


# --------------------------------------------------------------------------- #
# Seeded drop — the core proof (unclaimed ink + sequence gap).                  #
# --------------------------------------------------------------------------- #


def test_seeded_section_drop_flags_ink_and_sequence_gap() -> None:
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    # Drop the §4 heading unit AND its body paragraph (a dropped op/section).
    dropped = _drop_units(sim, {"4", "Sen"})
    led = run_census([pe], [dropped], artifact_digest=DIGEST)

    omissions = [
        r for r in led.residuals if r.family is ResidualFamily.PDF_OMISSION_SUSPECT
    ]
    seq = [r for r in led.residuals if r.family is ResidualFamily.PDF_SEQUENCE_GAP]
    # Every line of the dropped section is now unclaimed ink → flagged.
    snippets = " || ".join(r.snippet for r in omissions)
    assert "4 §" in snippets
    assert "Sen lisaksi" in snippets
    assert len(omissions) >= 2
    # And the §-ordinal run 3, 5 (4 missing) surfaces one sequence gap at 4.
    assert len(seq) == 1
    assert seq[0].snippet == "4"
    assert "section ordinal 4 is missing" in seq[0].detail
    # All findings ride the existing typed-residual channel (RESIDUAL, never OWNED).
    for r in led.residuals:
        assert r.ownership is RegionOwnership.RESIDUAL
        assert r.anchor.artifact_digest == DIGEST


def test_unclaimed_furniture_is_not_flagged_as_omission() -> None:
    # Drop the page-number ("12") unit but leave everything else claimed: the
    # unclaimed region is FURNITURE (bottom band + bare page number) → NOT an omission.
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    dropped = _drop_units(sim, {"12"})
    led = run_census([pe], [dropped], artifact_digest=DIGEST)
    assert led.omission_count == 0
    assert all(
        r.family is not ResidualFamily.PDF_OMISSION_SUSPECT for r in led.residuals
    )


def test_missing_simulacrum_flags_all_content_ink() -> None:
    # A page with NO produced simulacrum (unread page) → every content region is a
    # silent hole; err toward flagging (furniture still excluded).
    pe = _sectioned_page()
    led = run_census([pe], [None], artifact_digest=DIGEST)
    (pc,) = led.pages
    assert pc.coverage_ratio == 0.0
    # 10 ink lines, 1 furniture → 9 content omissions.
    assert pc.unclaimed_content == 9


# --------------------------------------------------------------------------- #
# Page-number sequence continuity (dropped-page omission on the ink itself).    #
# --------------------------------------------------------------------------- #


def test_printed_page_number_gap_is_a_sequence_gap() -> None:
    # Three physical pages whose printed page numbers jump 10, 11, 13 (12 dropped).
    def _numbered(printed: int) -> PageElements:
        lines = [
            _pl("Jokin runsaasti sisaltoa kantava leipatekstin rivi tassa.", 0, top=700),
            _pl(str(printed), 1, top=40, band="bottom"),
        ]
        return PageElements(
            page_num=printed,
            lines=tuple(x.text for x in lines),
            page_lines=tuple(lines),
            page_width=PAGE_W,
            page_height=PAGE_H,
        )

    pages = [_numbered(10), _numbered(11), _numbered(13)]
    ords = page_ordinals(pages)
    assert [v for v, _ in ords] == [10, 11, 13]
    gaps = sequence_gap_residuals(ords, artifact_digest=DIGEST, kind="page")
    assert len(gaps) == 1
    assert gaps[0].snippet == "12"
    assert gaps[0].family is ResidualFamily.PDF_SEQUENCE_GAP


def test_wide_structural_jump_is_not_flagged() -> None:
    # A legitimate large renumber (chapter restart) 3 -> 40 is NOT a per-integer flood.
    gaps = sequence_gap_residuals(
        ((3, 1), (40, 2)), artifact_digest=DIGEST, kind="section"
    )
    assert gaps == ()


# --------------------------------------------------------------------------- #
# Producer-neutral interface + determinism.                                     #
# --------------------------------------------------------------------------- #


def test_section_ordinals_derived_from_emitted_units() -> None:
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    assert [v for v, _ in section_ordinals([sim])] == [3, 4, 5]


def test_census_is_deterministic() -> None:
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    dropped = _drop_units(sim, {"4", "Sen"})

    def _key(led) -> List[tuple]:
        return [(r.family.value, r.snippet, r.anchor.locator) for r in led.residuals]

    a = run_census([pe], [dropped], artifact_digest=DIGEST)
    b = run_census([pe], [dropped], artifact_digest=DIGEST)
    assert _key(a) == _key(b)


def test_wired_verify_pass_is_additive_over_born_digital_lane() -> None:
    # The opt-in verify pass wired at the born-digital lane consumes the produced
    # pages WITHOUT touching them (byte-identical), and returns typed omissions.
    from lawvm.ingest.born_digital import (
        born_digital_page as _bdp,
        census_born_digital_coverage,
    )

    pe = _sectioned_page()
    bd = _bdp(_man(), 1, pe)
    before = tuple(n.text for n in bd.simulacrum.nodes)
    # Clean pass: nothing flagged, and the simulacrum is untouched.
    clean = census_born_digital_coverage(_man(), [pe], [bd])
    assert clean.omission_count == 0
    assert tuple(n.text for n in bd.simulacrum.nodes) == before  # additive, no mutation
    # A page the geom lane did not produce (None) → all content ink flagged.
    holed = census_born_digital_coverage(_man(), [pe], [None])
    assert holed.omission_count == 9


def test_page_census_direct_over_synthetic_claims() -> None:
    # The core coverage primitive over hand-built ink + claim bboxes (producer-free).
    ink = ink_regions_from_page_elements(_sectioned_page(), page_count=1)
    # Claim a box covering only the very top title line.
    title = ink[0].bbox
    pc = page_census([ink[0], ink[1]], [title], artifact_digest=DIGEST, page_num=1)
    # Title claimed; the "3 §" line below is unclaimed content → one omission.
    assert pc.unclaimed_content == 1
    assert pc.residuals[0].snippet.strip() == "3 §"


# --------------------------------------------------------------------------- #
# Hierarchical conservation (doc→page→block→line) + two-unitizer escalation.    #
# --------------------------------------------------------------------------- #


from lawvm.core.source_document.anchors import SourceAnchor
from lawvm.core.source_document.ir import (
    AssuranceTier,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.ingest.coverage_census import (
    InkRegion,
    bottom_up_units,
    hierarchy_omission_residuals,
    parent_child_reconciliation_residuals,
    top_down_units,
    unitizer_disagreement_residuals,
)


def _ink(text: str, *, top: float, x0: float = 60.0, w: float = 380.0, h: float = 12.0,
         page: int = 1, furniture: bool = False) -> InkRegion:
    return InkRegion(
        page_num=page,
        bbox=BBox(x0=x0, y0=top - h, x1=x0 + w, y1=top),
        text=text,
        is_furniture=furniture,
    )


def _two_paragraph_page(page_num: int = 1) -> PageElements:
    """Two paragraphs separated by a LARGE vertical gap (a clean block boundary)."""
    lines = [
        _pl("Ensimmaisen kappaleen alkurivi kantaa runsaasti tekstia.", 0, top=740),
        _pl("Ensimmaisen kappaleen toinen rivi jatkaa samaa asiaa nyt.", 1, top=726),
        _pl("Ensimmaisen kappaleen kolmas rivi paattaa taman kohdan.", 2, top=712),
        _pl("Toinen kappale alkaa selvasti erillaan isolla valilla.", 3, top=520),
        _pl("Toinen kappale toinen rivi kantaa lisaa sisaltoa tahan.", 4, top=506),
        _pl("Toinen kappale kolmas rivi paattaa koko sivun tekstin.", 5, top=492),
    ]
    return PageElements(
        page_num=page_num,
        lines=tuple(x.text for x in lines),
        page_lines=tuple(lines),
        page_width=PAGE_W,
        page_height=PAGE_H,
    )


def test_clean_doc_flags_nothing_at_every_hierarchy_level() -> None:
    # The clean sectioned page: NO omission, NO sequence gap, NO coarse-level drop,
    # NO parent-child mismatch, NO unitizer crossing — zero flags of every kind.
    pe = _sectioned_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    led = run_census([pe], [sim], artifact_digest=DIGEST)
    assert led.omission_count == 0
    assert led.sequence_residuals == ()
    assert led.hierarchy_residuals == ()
    assert led.reconciliation_residuals == ()
    assert led.unitizer_residuals == ()
    assert led.residuals == ()


def test_seeded_page_level_drop_is_flagged() -> None:
    # A whole page the producer never emitted (sim None) → one COARSE level=page drop
    # (the coarsest unit fully unclaimed), distinct from the per-line omissions.
    pe = _sectioned_page()
    led = run_census([pe], [None], artifact_digest=DIGEST)
    page_drops = [r for r in led.hierarchy_residuals if "[level=page]" in r.detail]
    assert len(page_drops) == 1
    assert page_drops[0].family is ResidualFamily.PDF_OMISSION_SUSPECT
    assert page_drops[0].ownership is RegionOwnership.RESIDUAL
    # A page drop does NOT also emit block noise (coarsest level only).
    assert all("[level=block]" not in r.detail for r in led.hierarchy_residuals)


def test_seeded_block_level_drop_is_flagged() -> None:
    # Drop the SECOND paragraph's emitted units: its whole bottom-up block is now
    # claimed by nothing → a COARSE level=block omission (page 1 still has para 1).
    pe = _two_paragraph_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    dropped = _drop_units(sim, {"Toinen"})
    led = run_census([pe], [dropped], artifact_digest=DIGEST)
    block_drops = [r for r in led.hierarchy_residuals if "[level=block]" in r.detail]
    assert len(block_drops) == 1
    assert block_drops[0].family is ResidualFamily.PDF_OMISSION_SUSPECT
    assert "Toinen kappale" in block_drops[0].snippet
    # Para 1 stays claimed → NOT a whole-page drop.
    assert all("[level=page]" not in r.detail for r in led.hierarchy_residuals)


def test_seeded_line_level_drop_is_flagged() -> None:
    # A single paragraph with the MIDDLE line uncovered → a line-level omission; the
    # block is only PARTIALLY dropped, so no coarse block/page roll-up fires.
    ink = [
        _ink("rivi yksi kantaa tekstia", top=700),
        _ink("rivi kaksi jaa kattamatta", top=686),
        _ink("rivi kolme paattaa kohdan", top=672),
    ]
    claims = [ink[0].bbox, ink[2].bbox]  # middle line claimed by nothing
    pc = page_census(ink, claims, artifact_digest=DIGEST, page_num=1)
    assert pc.unclaimed_content == 1
    assert "[level=line]" in pc.residuals[0].detail
    # The one-to-one top-down partition owns lines 0 and 2 and leaves 1 a singleton.
    parts = {frozenset(u) for u in top_down_units(ink, claims)}
    assert frozenset({1}) in parts  # the dropped middle line is its own unowned unit
    bottom_up = bottom_up_units(ink, page_width=PAGE_W)
    coarse = hierarchy_omission_residuals(
        ink, claims, bottom_up, artifact_digest=DIGEST, page_num=1
    )
    assert coarse == ()  # partial block → no coarse roll-up, only the line-level flag


def test_two_unitizers_disagreeing_escalates_typed() -> None:
    # A CROSSING: top-down splits {0,1}|{2,3} while bottom-up finds {0}|{1,2}|{3};
    # the boundary between 1 and 2 mutually conflicts → typed escalation.
    ink = [
        _ink("nolla", top=700),
        _ink("yksi", top=686),
        _ink("kaksi", top=672),
        _ink("kolme", top=658),
    ]
    top_down = [(0, 1), (2, 3)]
    bottom_up = [(0,), (1, 2), (3,)]
    esc = unitizer_disagreement_residuals(
        top_down, bottom_up, ink, artifact_digest=DIGEST, page_num=1
    )
    assert len(esc) >= 1
    assert all(r.family is ResidualFamily.PDF_READING_ORDER_AMBIGUOUS for r in esc)
    assert all(r.ownership is RegionOwnership.RESIDUAL for r in esc)
    # A pure refinement (one unitizer strictly finer) is NOT a crossing → no escalation.
    refined = unitizer_disagreement_residuals(
        [(0,), (1,), (2, 3)], [(0, 1), (2, 3)], ink, artifact_digest=DIGEST, page_num=1
    )
    assert refined == ()


def test_parent_child_text_mismatch_is_typed() -> None:
    # A unit whose emitted text DROPPED an interior word relative to the raw source
    # line its bbox claims → a typed reconciliation residual (not a silent success).
    ink = [_ink("alpha beta gamma delta", top=700)]
    box = ink[0].bbox

    def _node(text: str) -> SourceDocumentNode:
        return SourceDocumentNode(
            kind=SourceDocumentNodeKind.PARAGRAPH,
            assurance_tier=AssuranceTier.SINGLE_WITNESS,
            anchor=SourceAnchor(
                artifact_digest=DIGEST, locator="page=1;n=0", page_num=1, bbox=box
            ),
            text=text,
        )

    def _sim(text: str) -> PageSimulacrum:
        return PageSimulacrum(
            page_num=1,
            nodes=(_node(text),),
            freeform=(),
            convergence=born_digital_page(_man(), 1, _sectioned_page()).simulacrum.convergence,
            assurance=AssuranceTier.SINGLE_WITNESS,
            raw_wire_digests=(),
        )

    bad = parent_child_reconciliation_residuals(
        _sim("alpha gamma delta"), ink, artifact_digest=DIGEST, page_num=1
    )
    assert len(bad) == 1
    assert bad[0].family is ResidualFamily.PDF_OMISSION_SUSPECT
    assert "[level=parent_child]" in bad[0].detail
    # An exact (conserved) unit reconciles → no residual.
    good = parent_child_reconciliation_residuals(
        _sim("alpha beta gamma delta"), ink, artifact_digest=DIGEST, page_num=1
    )
    assert good == ()


def test_multicolumn_gate_scopes_unitizer_escalation() -> None:
    # The two-unitizer escalation is trustworthy only where the deterministic bottom-up
    # unitizer is: a single-column page. A multi-column page (both x-halves populated)
    # is detected and its unit-boundary crossings are NOT escalated (they would fire on
    # nearly every multi-column page — column-major reading order is a separate problem).
    from lawvm.ingest.coverage_census import _is_multicolumn_page

    single = ink_regions_from_page_elements(_sectioned_page(), page_count=1)
    assert _is_multicolumn_page(single, PAGE_W) is False

    def _two_col_line(text: str, *, top: float, right: bool) -> InkRegion:
        x0 = 300.0 if right else 40.0
        return InkRegion(
            page_num=1,
            bbox=BBox(x0=x0, y0=top - 12.0, x1=x0 + 150.0, y1=top),
            text=text,
        )

    two_col = [
        _two_col_line("vasen yksi", top=700, right=False),
        _two_col_line("vasen kaksi", top=686, right=False),
        _two_col_line("vasen kolme", top=672, right=False),
        _two_col_line("oikea yksi", top=700, right=True),
        _two_col_line("oikea kaksi", top=686, right=True),
        _two_col_line("oikea kolme", top=672, right=True),
    ]
    assert _is_multicolumn_page(two_col, PAGE_W) is True


def test_hierarchical_residuals_are_deterministic() -> None:
    pe = _two_paragraph_page()
    sim = born_digital_page(_man(), 1, pe).simulacrum
    dropped = _drop_units(sim, {"Toinen"})

    def _key(led) -> List[tuple]:
        return [(r.family.value, r.snippet, r.anchor.locator, r.detail) for r in led.residuals]

    a = run_census([pe], [dropped], artifact_digest=DIGEST)
    b = run_census([pe], [dropped], artifact_digest=DIGEST)
    assert _key(a) == _key(b)
