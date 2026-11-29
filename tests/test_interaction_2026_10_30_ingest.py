"""Interaction-review fixes for ingest geometry, residuals, and Docling (2026-10-30).

Synthetic where the production function is called directly. Not a corpus proof.
"""

import importlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, BinaryIO

import pytest

from lawvm.core.source_document.anchors import BBox
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.ingest.llm_backends.docling_producer import (
    DoclingBlockView,
    DoclingDocumentViews,
    DoclingItemDropped,
    DoclingPageUnread,
    DoclingPageView,
    DoclingStructuralProducer,
    _docling_document_to_page_views,
    _docling_item_page,
    docling_document_to_nodes,
    structural_pages,
)
from lawvm.ingest.llm_backends.vision_producer import (
    PageAppraisal,
    VisionPageProducer,
)
from lawvm.core.op_equivalence import DEFAULT_FOLD_PROFILE
from lawvm.ingest.page_elements import PageElementProducer, PageElements, PageLine
from lawvm.ingest.page_level import (
    PAGE_LINE_BINDING_LOST_RULE_ID,
    PAGE_LINE_RANK_SHIFT_RULE_ID,
    PAGE_LINE_UNBOUND_RULE_ID,
    _apply_delta_wire,
    _merge_region_readings,
    _select_region_text,
    build_page_simulacrum,
    converge_page,
)
from lawvm.ingest.parsed_store import _optional_parsed_at, _producer_residual_lines
from lawvm.ingest.struct_wire import STRUCT_COMMAND_SEPARATOR, StructBuildNode
from lawvm.core.source_document.ir import SourceDocumentNodeKind

US = STRUCT_COMMAND_SEPARATOR
_DIGEST = "d" * 64


def _manifestation() -> SourceManifestation:
    return SourceManifestation(
        artifact_digest=_DIGEST,
        source_bytes=b"%PDF-1.4",
        locator="doc.pdf",
        source_role="government_proposal_draft",
        fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        media_type="application/pdf",
    )


class _FakeTextpage:
    def __init__(self, text: str, rects: list[tuple[str, tuple[float, float, float, float] | None]]) -> None:
        self._text = text
        self._rects = rects

    def get_text_range(self) -> str:
        return self._text

    def count_rects(self) -> int:
        return len(self._rects)

    def get_rect(self, index: int) -> tuple[float, float, float, float]:
        rect = self._rects[index][1]
        if rect is None:
            raise ValueError(f"bad rect {index}")
        return rect

    def get_text_bounded(self, *, left: float, bottom: float, right: float, top: float) -> str:
        for text, rect in self._rects:
            if rect == (left, bottom, right, top):
                return text
        return ""


def test_bad_rect_keeps_a_null_bbox_row_and_empty_cell_stays_dropped() -> None:
    producer = PageElementProducer()
    bad = _FakeTextpage(
        "alpha\nbeta\ngamma",
        [
            ("alpha", (0.0, 30.0, 10.0, 40.0)),
            ("beta", None),
            ("gamma", (0.0, 10.0, 10.0, 20.0)),
        ],
    )
    rows = producer._line_rects(bad, page_h=100.0)
    assert rows is not None
    assert rows[1] == ("", None)
    assert [text for text, _bbox in rows] == ["alpha", "", "gamma"]

    empty = _FakeTextpage(
        "alpha\ngamma",
        [
            ("alpha", (0.0, 30.0, 10.0, 40.0)),
            ("", (0.0, 20.0, 10.0, 30.0)),
            ("gamma", (0.0, 10.0, 10.0, 20.0)),
        ],
    )
    kept = producer._line_rects(empty, page_h=100.0)
    assert kept is not None
    assert [text for text, _bbox in kept] == ["alpha", "gamma"]


def test_low_bind_disagreement_does_not_zip_and_names_the_finding() -> None:
    producer = PageElementProducer()
    textpage = _FakeTextpage(
        "alpha\nbeta",
        [
            ("zzzz", (0.0, 30.0, 10.0, 40.0)),
            ("yyyy", (0.0, 10.0, 10.0, 20.0)),
        ],
    )
    _lines, page_lines, notes = producer._extract_lines_with_geometry(textpage, page_h=100.0)
    assert [line.bbox for line in page_lines] == [None, None]
    assert any("lawvm_ingest_geometry_positional_disagreement" in note for note in notes)


def test_whole_page_raster_is_a_named_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("PIL")

    class _Image:
        width = 8
        height = 8

        def save(self, buf: BinaryIO, format: str) -> None:  # noqa: A002
            del format
            buf.write(b"png-page")

    class _Render:
        def to_pil(self) -> _Image:
            return _Image()

    class _Page:
        def get_objects(self) -> list[object]:
            return [_ImageObject()]

        def render(self, scale: float) -> _Render:
            del scale
            return _Render()

        def get_width(self) -> float:
            return 0.0

        def get_height(self) -> float:
            return 0.0

    class _ImageObject:
        type = 3

        def get_bounds(self) -> tuple[float, float, float, float]:
            return (10.0, 10.0, 40.0, 40.0)

    _images, notes = PageElementProducer()._enumerate_images(_Page(), 1)
    assert any("lawvm_ingest_whole_page_raster" in note for note in notes)
    assert _images and _images[0].element.role == "rasterized_region"


def test_two_region_crops_render_the_page_once() -> None:
    pytest.importorskip("PIL")
    renders: dict[str, Any] = {"n": 0}

    class _Image:
        width = 100
        height = 100

        def crop(self, box: tuple[int, int, int, int]) -> "_Image":
            renders.setdefault("boxes", []).append(box)
            return self

        def save(self, buf: BinaryIO, format: str) -> None:  # noqa: A002
            del format
            buf.write(b"png-crop")

    class _Render:
        def to_pil(self) -> _Image:
            return _Image()

    class _Page:
        def get_objects(self) -> list[object]:
            return [_ImageObject(10.0), _ImageObject(50.0)]

        def render(self, scale: float) -> _Render:
            del scale
            renders["n"] += 1
            return _Render()

        def get_width(self) -> float:
            return 100.0

        def get_height(self) -> float:
            return 100.0

    class _ImageObject:
        type = 3

        def __init__(self, x0: float) -> None:
            self._x0 = x0

        def get_bounds(self) -> tuple[float, float, float, float]:
            return (self._x0, 10.0, self._x0 + 20.0, 40.0)

    images, notes = PageElementProducer(rasterize_dpi=72)._enumerate_images(_Page(), 1)
    assert renders["n"] == 1
    assert renders["boxes"] == [(10, 60, 30, 90), (50, 60, 70, 90)]
    assert len(images) == 2
    assert notes == ()
    assert all(image.element.role == "rasterized_region" for image in images)


def test_empty_region_read_is_not_a_complete_subdivided_page() -> None:
    elements = PageElements(
        page_num=1,
        lines=("line one", "line two", "line three", "line four"),
        page_lines=(
            PageLine(text="line one", y_order=0, bbox=BBox(72, 780, 500, 792), band="body", col=0),
            PageLine(text="line two", y_order=1, bbox=BBox(72, 760, 500, 772), band="body", col=0),
            PageLine(text="line three", y_order=2, bbox=BBox(72, 740, 500, 752), band="body", col=0),
            PageLine(text="line four", y_order=3, bbox=BBox(72, 720, 500, 732), band="body", col=0),
        ),
        page_width=595.0,
        page_height=842.0,
    )

    class _Vision:
        def __init__(self) -> None:
            self.calls = 0

        def propose_page_struct(self, man: object, page_num: int, page_elements: object, *, leaf_mode: str = "patch") -> object:
            del man, page_elements, leaf_mode
            # Resolve the live class: another test may have reloaded the
            # vision_producer module, and converge_page imports the class from
            # that live module inside its own body.
            from lawvm.ingest.llm_backends.vision_producer import (
                VisionProducerTruncated as LiveVisionProducerTruncated,
            )

            raise LiveVisionProducerTruncated(page_num=page_num, detail="dense")

        def read_region_cold(
            self,
            man: object,
            page_num: int,
            bbox: object,
            *,
            dpi: int = 300,
            expected_lines: int = 0,
        ) -> str:
            del man, page_num, bbox, dpi, expected_lines
            self.calls += 1
            if self.calls == 1:
                return ""
            return f"kept-{self.calls}"

    vision = _Vision()
    converged = converge_page(vision, _manifestation(), 1, elements, reading_order_text="x")
    assert vision.calls >= 1
    assert converged.convergence.termination == "truncated"
    assert any(reason.startswith("region_unreadable ") for reason in converged.convergence.gate_reasons)
    assert "kept-2" in [node.text for node in converged.nodes]


def test_refine_path_keeps_struct_wire_patch_findings() -> None:
    nodes = (
        StructBuildNode(kind=SourceDocumentNodeKind.PARAGRAPH, text="alpha"),
    )
    updated, count, findings = _apply_delta_wire(nodes, f"1 PATCH 0 N9:{US}")
    assert count == 0
    assert updated[0].text == "alpha"
    assert any("out of range" in finding for finding in findings)

    _bogus, _bogus_count, bogus_findings = _apply_delta_wire(
        nodes, f"1 PATCH 0 N1: BOGUS{US}"
    )
    assert any("un-governed kind" in finding for finding in bogus_findings)


def test_parsed_at_omitted_unless_the_caller_passed_one() -> None:
    assert _optional_parsed_at(None) == {}
    stamped = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
    assert _optional_parsed_at(stamped) == {"parsed_at": stamped.isoformat()}


def test_page_element_notes_are_residual_lines() -> None:
    lines = _producer_residual_lines(("page 1: image 1 unreadable, skipped",))
    assert lines == ["page_elements.note: page 1: image 1 unreadable, skipped"]


def test_model_io_log_caps_prompt_and_failure_list(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    log = tmp_path / "mio.jsonl"
    monkeypatch.setenv("LAWVM_MODEL_IO_LOG", str(log))
    mio = importlib.reload(importlib.import_module("lawvm.ingest.llm_backends.model_io_log"))
    huge = "P" * (mio._MAX_FIELD_CHARS + 50)
    payload = {
        "model": "m",
        "max_tokens": 8,
        "temperature": 0.0,
        "messages": [{"role": "system", "content": huge}],
    }
    completion = "C" * (mio._MAX_FIELD_CHARS + 10)
    mio.record(payload, {"choices": [{"message": {"content": completion}}]}, 1.0)
    row = json.loads(log.read_text().splitlines()[0])
    assert row["messages"][0]["content"].endswith("[lawvm_model_io_log_truncated]")
    assert len(row["messages"][0]["content"]) == mio._MAX_FIELD_CHARS
    assert row["completion"].endswith("[lawvm_model_io_log_truncated]")
    assert row["completion_len"] == len(completion)
    assert huge not in log.read_text()

    def _raise(_messages: object) -> None:
        raise ValueError("sanitizer unavailable")

    monkeypatch.setattr(mio, "_sanitize_messages", _raise)
    for _ in range(mio._MAX_LOG_FAILURES + 5):
        mio.record(payload, {"choices": []}, 1.0)
    recorded = mio.failures()
    assert len(recorded) == mio._MAX_LOG_FAILURES
    assert recorded[-1].rule_id == "lawvm_model_io_log_overflow"
    assert sum(1 for item in recorded if item.rule_id == "lawvm_model_io_log_overflow") == 1


def test_docling_missing_page_raises_and_drops_are_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    producer = DoclingStructuralProducer()
    producer._converted_cache[_DIGEST] = {1: DoclingPageView(elements=())}
    with pytest.raises(DoclingPageUnread) as raised:
        producer.propose_page(_manifestation(), 2)
    assert raised.value.reason == "page_absent"

    class _Table:
        pass

    def _import(name: str) -> SimpleNamespace:
        assert name == "docling_core.types.doc"
        return SimpleNamespace(TableItem=_Table)

    monkeypatch.setattr(importlib, "import_module", _import)

    class _Missing:
        label = "paragraph"
        text = "orphan"
        prov = None

    class _Empty:
        label = "text"
        text = "  "
        prov = (SimpleNamespace(page_no=2),)

    class _Kept:
        label = "text"
        text = "kept on two"
        prov = (SimpleNamespace(page_no=2),)

    class _Doc:
        pages: dict[int, object] = {}

        def iterate_items(self) -> list[tuple[object, int]]:
            return [(_Missing(), 0), (_Empty(), 0), (_Kept(), 0)]

    views = _docling_document_to_page_views(_Doc())
    assert 1 not in views
    assert "missing provenance" in views.unplaced_findings[0]
    first_kept = views[2].elements[0]
    assert isinstance(first_kept, DoclingBlockView)
    assert first_kept.text == "kept on two"
    assert any("empty-text" in finding for finding in views[2].findings)
    assert _docling_item_page(_Missing()) is None

    dropped: list[str] = []
    nodes = docling_document_to_nodes(
        DoclingPageView(elements=(DoclingBlockView(label="text", text="ok"), object())),
        artifact_digest=_DIGEST,
        page_num=1,
        findings=dropped,
    )
    assert len(nodes) == 1
    assert dropped and "ungoverned view kind" in dropped[0]
    with pytest.raises(DoclingItemDropped):
        docling_document_to_nodes(
            DoclingPageView(elements=(object(),)),
            artifact_digest=_DIGEST,
            page_num=1,
        )


def _rank_page() -> PageElements:
    texts = ("Alpha", "Beta", "Gamma")
    boxes = (
        BBox(72, 800, 500, 812),
        BBox(72, 780, 500, 792),
        BBox(72, 760, 500, 772),
    )
    return PageElements(
        page_num=1,
        lines=texts,
        page_lines=tuple(
            PageLine(text=text, y_order=index, bbox=box, band="body")
            for index, (text, box) in enumerate(zip(texts, boxes, strict=True))
        ),
        page_width=595.0,
        page_height=842.0,
    )


class _RankVision:
    """Cold span-copy plus one scripted structural delete. No PDF.

    ``reread_region`` is absent unless a subclass adds it. hasattr is how
    ``converge_page`` decides to re-read, so a correction must not grow the method.
    """

    def __init__(self, wire: str, deltas: tuple[str, ...]) -> None:
        self._wire = wire
        self._deltas = deltas
        self._index = 0
        self.reread_boxes: list[BBox] = []

    def propose_page_struct(
        self,
        man: object,
        page_num: int,
        page_elements: PageElements,
        *,
        leaf_mode: str = "patch",
    ) -> object:
        del man, page_num, leaf_mode
        from lawvm.ingest.llm_backends.vision_producer import StructPageResult
        from lawvm.ingest.struct_wire import parse_struct_wire

        build = parse_struct_wire(self._wire, page_elements.lines, [])
        return StructPageResult(build=build, raw_content=self._wire, images=())

    def propose_page_patch_delta(self, man: object, page_num: int, numbered_lines: str) -> str:
        del man, page_num, numbered_lines
        if self._index < len(self._deltas):
            delta = self._deltas[self._index]
            self._index += 1
            return delta
        return ""

class _RereadRankVision(_RankVision):
    def __init__(self, wire: str, deltas: tuple[str, ...], reread: str) -> None:
        super().__init__(wire, deltas)
        self._reread = reread

    def reread_region(
        self,
        man: object,
        page_num: int,
        bbox: BBox,
        current_text: str,
        *,
        dpi: int = 300,
    ) -> str:
        del man, page_num, current_text, dpi
        self.reread_boxes.append(bbox)
        return self._reread


def _rank_wire() -> tuple[str, str]:
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}4 PARA 0 L99{US}"
    delete_beta = f"1 PATCH 0 N2:{US}"
    return cold, delete_beta


def _rank_boxes(converged, elements: PageElements) -> list[BBox | None]:
    simulacrum = build_page_simulacrum(
        converged, _manifestation(), 1, elements, reading_order_text="Alpha\nBeta\nGamma"
    )
    return [node.anchor.bbox for node in simulacrum.nodes]


def test_structural_delete_keeps_the_survivors_source_line() -> None:
    cold, delete_beta = _rank_wire()
    elements = _rank_page()
    converged = converge_page(
        _RankVision(cold, (delete_beta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "Gamma"]
    assert converged.source_line_bindings == (0, 2)
    assert _rank_boxes(converged, elements) == [
        BBox(72, 800, 500, 812),
        BBox(72, 760, 500, 772),
    ]
    assert not any(
        PAGE_LINE_RANK_SHIFT_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )


def test_delete_and_correction_keep_the_survivors_source_line() -> None:
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L3: Gamma CORRECTED{US}2 PATCH 0 N2:{US}"
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "Gamma CORRECTED"]
    assert converged.source_line_bindings == (0, 2)
    assert _rank_boxes(converged, elements) == [
        BBox(72, 800, 500, 812),
        BBox(72, 760, 500, 772),
    ]
    assert not any(
        PAGE_LINE_RANK_SHIFT_RULE_ID in reason
        or PAGE_LINE_UNBOUND_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )


def test_repeated_identical_lines_keep_their_own_occurrence_through_edits() -> None:
    texts = ("Same", "Same", "Same")
    boxes = (
        BBox(72, 800, 500, 812),
        BBox(72, 780, 500, 792),
        BBox(72, 760, 500, 772),
    )
    elements = PageElements(
        page_num=1,
        lines=texts,
        page_lines=tuple(
            PageLine(text=text, y_order=index, bbox=box, band="body")
            for index, (text, box) in enumerate(zip(texts, boxes, strict=True))
        ),
        page_width=595.0,
        page_height=842.0,
    )
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L3: Same CORRECTED{US}2 PATCH 0 N2:{US}"
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Same\nSame\nSame",
        strict=True,
    )
    simulacrum = build_page_simulacrum(
        converged, _manifestation(), 1, elements, reading_order_text="Same\nSame\nSame"
    )
    assert [node.text for node in simulacrum.nodes] == ["Same", "Same CORRECTED"]
    assert [node.anchor.bbox for node in simulacrum.nodes] == [boxes[0], boxes[2]]
    assert converged.source_line_bindings == (0, 2)


def test_insertion_before_the_survivor_stays_unbound() -> None:
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 T: Alpha{US}3 PARA 0 L2{US}4 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L4: Gamma CORRECTED{US}2 PATCH 0 N3:{US}"
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "Alpha", "Gamma CORRECTED"]
    assert converged.source_line_bindings == (0, None, 2)
    assert _rank_boxes(converged, elements) == [
        BBox(72, 800, 500, 812),
        None,
        BBox(72, 760, 500, 772),
    ]
    assert any(
        PAGE_LINE_UNBOUND_RULE_ID in reason for reason in converged.convergence.gate_reasons
    )
    assert not any(
        PAGE_LINE_RANK_SHIFT_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )


def test_structural_delete_reread_crops_the_survivors_line() -> None:
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L3: Gamma CORRECTED{US}2 PATCH 0 N2:{US}"
    vision = _RereadRankVision(cold, (delta,), "Beta")
    converged = converge_page(
        vision, _manifestation(), 1, elements, reading_order_text="Alpha\nBeta\nGamma"
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "Gamma CORRECTED"]
    assert vision.reread_boxes
    assert all(box.y0 == 760 for box in vision.reread_boxes)
    assert _rank_boxes(converged, elements)[1] == BBox(72, 760, 500, 772)


def _assert_no_rank_shift(converged) -> None:
    assert not any(
        PAGE_LINE_RANK_SHIFT_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )


@pytest.mark.parametrize(
    ("delta", "texts", "bindings", "boxes"),
    [
        (
            f"1 PATCH 0 L1.0-5:{US}",
            ["", "Beta", "Gamma"],
            (1, 2),
            [None, BBox(72, 780, 500, 792), BBox(72, 760, 500, 772)],
        ),
        (
            f"1 PATCH 0 L3:{US}",
            ["Alpha", "Beta", ""],
            (0, 1),
            [BBox(72, 800, 500, 812), BBox(72, 780, 500, 792), None],
        ),
        (
            f"1 PATCH 0 L2.0-4:{US}",
            ["Alpha", "", "Gamma"],
            (0, 2),
            [BBox(72, 800, 500, 812), None, BBox(72, 760, 500, 772)],
        ),
    ],
)
def test_emptying_a_line_keeps_later_leaves_on_their_source_lines(
    delta: str,
    texts: list[str],
    bindings: tuple[int, ...],
    boxes: list[BBox | None],
) -> None:
    # Whole-line and full-character deletion both leave the node in the tree.
    # The emptied leaf drops out of the text-bearing population; it does not
    # take its neighbors' source lines with it, and it does not donate its own.
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == texts
    assert converged.source_line_bindings == bindings
    assert _rank_boxes(converged, elements) == boxes
    _assert_no_rank_shift(converged)
    assert not any(
        PAGE_LINE_BINDING_LOST_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )


def test_emptying_beta_does_not_reread_its_crop_into_gamma() -> None:
    # Gamma stays the text it had. A re-read that returns Beta's line must not
    # run on Beta's crop and must not replace Gamma.
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L2.0-4:{US}2 PATCH 0 L3: Gamma CORRECTED{US}"
    vision = _RereadRankVision(cold, (delta,), "Beta")
    converged = converge_page(
        vision,
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "", "Gamma CORRECTED"]
    assert converged.source_line_bindings == (0, 2)
    assert _rank_boxes(converged, elements) == [
        BBox(72, 800, 500, 812),
        None,
        BBox(72, 760, 500, 772),
    ]
    assert vision.reread_boxes
    assert all(box.y0 == 760 for box in vision.reread_boxes)
    assert all(box.y0 != 780 for box in vision.reread_boxes)
    _assert_no_rank_shift(converged)


def test_empty_and_structural_delete_keep_the_producer_address_map() -> None:
    # Clearing line 2 and deleting original line 3 in one delta must delete Gamma,
    # not Delta. Recomputing the address space after the text population changes
    # would delete Delta.
    texts = ("Alpha", "Beta", "Gamma", "Delta")
    boxes = (
        BBox(72, 800, 500, 812),
        BBox(72, 780, 500, 792),
        BBox(72, 760, 500, 772),
        BBox(72, 740, 500, 752),
    )
    elements = PageElements(
        page_num=1,
        lines=texts,
        page_lines=tuple(
            PageLine(text=text, y_order=index, bbox=box, band="body")
            for index, (text, box) in enumerate(zip(texts, boxes, strict=True))
        ),
        page_width=595.0,
        page_height=842.0,
    )
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}4 PARA 0 L4{US}"
    delta = f"1 PATCH 0 L2:{US}2 PATCH 0 N3:{US}"
    reading_order = "Alpha\nBeta\nGamma\nDelta"
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text=reading_order,
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "", "Delta"]
    assert converged.source_line_bindings == (0, 3)
    simulacrum = build_page_simulacrum(
        converged, _manifestation(), 1, elements, reading_order_text=reading_order
    )
    assert [node.anchor.bbox for node in simulacrum.nodes] == [boxes[0], None, boxes[3]]
    _assert_no_rank_shift(converged)


def test_unaligned_bindings_withhold_every_crop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A binding list that is not the producer map cannot be repaired by rank.
    # The leaves stay; none of them receives another line's bbox.
    elements = _rank_page()
    cold = f"1 PARA 0 L1{US}2 PARA 0 L2{US}3 PARA 0 L3{US}"
    delta = f"1 PATCH 0 L2: Beta CORRECTED{US}"

    def _short(nodes: object, page_elements: object, cold_wire: str) -> list[int]:
        del nodes, page_elements, cold_wire
        return [0]

    monkeypatch.setattr("lawvm.ingest.page_level._bindings_for_cold_read", _short)
    converged = converge_page(
        _RankVision(cold, (delta,)),
        _manifestation(),
        1,
        elements,
        reading_order_text="Alpha\nBeta\nGamma",
        strict=True,
    )
    assert [node.text for node in converged.nodes] == ["Alpha", "Beta CORRECTED", "Gamma"]
    assert converged.source_line_bindings == (None, None, None)
    assert _rank_boxes(converged, elements) == [None, None, None]
    assert any(
        PAGE_LINE_BINDING_LOST_RULE_ID in reason
        for reason in converged.convergence.gate_reasons
    )
    _assert_no_rank_shift(converged)

def test_scanned_empty_crop_keeps_the_regions_already_read(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.ingest.visual as visual

    regions = (
        (BBox(72, 400, 500, 440), 1),
        (BBox(72, 200, 500, 240), 1),
    )
    monkeypatch.setattr(visual, "segment_page_regions", lambda *args, **kwargs: regions)

    class _Vision:
        def __init__(self) -> None:
            self.calls = 0
            self.whole_page = 0

        def appraise_page(self, man: object, page_num: int, page_elements: object) -> PageAppraisal:
            del man, page_num, page_elements
            return PageAppraisal(has_content=True, kind="prose", lines="absent", raw="")

        def read_region_cold(
            self,
            man: object,
            page_num: int,
            bbox: object,
            *,
            dpi: int = 300,
            expected_lines: int = 0,
        ) -> str:
            del man, page_num, bbox, dpi, expected_lines
            self.calls += 1
            if self.calls == 1:
                return "kept region"
            return ""

        def propose_page_struct(self, *args: object, **kwargs: object) -> object:
            del args, kwargs
            self.whole_page += 1
            raise AssertionError("whole-page ladder replaced a partial scanned read")

    vision = _Vision()
    elements = PageElements(page_num=1, lines=(), page_lines=())
    converged = converge_page(vision, _manifestation(), 1, elements, reading_order_text="x")
    assert vision.whole_page == 0
    assert [node.text for node in converged.nodes] == ["kept region"]
    assert any(reason.startswith("region_unreadable ") for reason in converged.convergence.gate_reasons)

def test_struct_ingest_reuses_notes_from_the_first_page_walk(monkeypatch: pytest.MonkeyPatch) -> None:
    from lawvm.ingest.adjudicated_ingest import struct_document_ingest
    from lawvm.ingest.llm_backends.vision_producer import StructPageResult
    from lawvm.ingest.struct_wire import StructBuildResult

    calls = {"n": 0}

    class _Producer:
        fold_profile = DEFAULT_FOLD_PROFILE

        def page_elements(self, pdf_bytes: bytes, page_num: int) -> PageElements:
            del pdf_bytes
            calls["n"] += 1
            return PageElements(
                page_num=page_num,
                lines=("alpha",),
                notes=("page 1: image 1 unreadable, skipped",),
            )

    class _Vision:
        def propose_page_struct(
            self,
            manifestation: object,
            page_num: int,
            page_elements: object,
            *,
            leaf_mode: str = "span",
        ) -> StructPageResult:
            del manifestation, page_num, page_elements, leaf_mode
            return StructPageResult(build=StructBuildResult(roots=()), raw_content="", images=())

    monkeypatch.setattr(
        "lawvm.ingest.adjudicated_ingest.reading_order_pages_from_pdf",
        lambda *_args, **_kwargs: ["alpha"],
    )
    result = struct_document_ingest(
        _manifestation(),
        vision=_Vision(),
        page_element_producer=_Producer(),
    )
    assert calls["n"] == 1
    assert result.page_element_residual_lines == (
        "page_elements.note: page 1: image 1 unreadable, skipped",
    )
def test_structural_pages_keeps_findings_when_a_page_is_absent() -> None:
    producer = DoclingStructuralProducer()
    views = DoclingDocumentViews(
        unplaced_findings=("docling item dropped (missing provenance; label='orphan')",)
    )
    views[1] = DoclingPageView(
        elements=(DoclingBlockView(label="text", text="Alpha"),),
        findings=("docling empty-text item dropped (page=1 label='text')",),
    )
    views[3] = DoclingPageView(
        elements=(DoclingBlockView(label="text", text="Gamma"),),
        findings=("later page finding",),
    )
    producer._converted_cache[_DIGEST] = views
    with pytest.raises(DoclingPageUnread) as raised:
        structural_pages(
            producer, _manifestation(), max_pages=10, expected_page_count=3
        )
    assert raised.value.page_num == 2
    residuals = producer.residuals
    assert any("missing provenance" in line for line in residuals)
    assert any("empty-text" in line for line in residuals)
    assert any("later page finding" in line for line in residuals)
    assert any("lawvm_docling_page_absent" in line and "page=2" in line for line in residuals)


def test_structure_statute_pdf_records_absent_docling_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    import lawvm.ingest.llm_backends.docling_producer as docling_producer
    import lawvm.tools.fi_appendix_structure as appendix

    views = DoclingDocumentViews(unplaced_findings=("unplaced item",))
    views[1] = DoclingPageView(
        elements=(DoclingBlockView(label="text", text="Alpha"),),
        findings=("page one finding",),
    )
    views[3] = DoclingPageView(elements=(DoclingBlockView(label="text", text="Gamma"),))
    monkeypatch.setattr(appendix, "_docling_document", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(docling_producer, "_docling_document_to_page_views", lambda _doc: views)
    monkeypatch.setattr(appendix, "_page_texts", lambda _pdf: ["", "", ""])
    monkeypatch.setattr(
        appendix, "_verify_tables_against_pdfium", lambda *_args, **_kwargs: ()
    )
    diagnostics: list[appendix.AppendixFailure] = []
    report = appendix.structure_statute_pdf("loc", b"%PDF", _DIGEST, diagnostics=diagnostics)
    assert report.tables == ()
    rule_ids = {item.rule_id for item in diagnostics}
    assert "lawvm_docling_page_absent" in rule_ids
    assert "lawvm_docling_page_finding" in rule_ids
    assert "lawvm_docling_unplaced_finding" in rule_ids
    absent = next(item for item in diagnostics if item.rule_id == "lawvm_docling_page_absent")
    assert absent.page_num == 2

def test_region_crops_reuse_one_page_bitmap(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    pytest.importorskip("PIL")
    from lawvm.ingest import visual

    opens = {"n": 0}

    class _Image:
        def __init__(self, width: int, height: int, box: tuple[int, int, int, int] | None = None) -> None:
            self.width = width
            self.height = height
            self.box = box

        def crop(self, box: tuple[int, int, int, int]) -> "_Image":
            return _Image(box[2] - box[0], box[3] - box[1], box)

        def save(self, buf: BinaryIO, format: str) -> None:  # noqa: A002
            del format
            buf.write(repr(self.box).encode())

    class _Render:
        def to_pil(self) -> _Image:
            return _Image(100, 100)

    class _Page:
        def render(self, scale: float) -> _Render:
            assert scale == 1
            return _Render()

        def get_width(self) -> float:
            return 100.0

        def get_height(self) -> float:
            return 100.0

    class _Document:
        def __init__(self, data: bytes) -> None:
            del data
            opens["n"] += 1

        def __len__(self) -> int:
            return 1

        def __getitem__(self, index: int) -> _Page:
            del index
            return _Page()

        def close(self) -> None:
            return None

    fake_pdfium = types.SimpleNamespace(PdfDocument=_Document)
    real_import = importlib.import_module

    def _fake_import(name: str, *args: str | None, **kwargs: object) -> object:
        if name == "pypdfium2":
            return fake_pdfium
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(visual.importlib, "import_module", _fake_import)
    boxes = (BBox(10, 10, 40, 40), BBox(50, 20, 80, 60))
    manifestation = _manifestation()
    alone = [
        visual.render_region_crop(manifestation, 1, box, dpi=72) for box in boxes
    ]
    assert opens["n"] == 2
    opens["n"] = 0
    with visual.reuse_page_bitmap():
        shared = [
            visual.render_region_crop(manifestation, 1, box, dpi=72) for box in boxes
        ]
    assert opens["n"] == 1
    assert shared == alone
    assert shared[0] != shared[1]

    producer = VisionPageProducer(model="fake")
    monkeypatch.setattr(producer, "_render_page_png", lambda *_args, **_kwargs: b"thumb")

    def _reply(payload: object, *, page_num: int) -> str:
        del payload, page_num
        return "I1\nAlpha\nI2\nBeta\n"

    monkeypatch.setattr(producer, "_post_chat", _reply)
    opens["n"] = 0
    texts = producer.read_page_tiled(
        manifestation,
        1,
        ((boxes[0], 1), (boxes[1], 1)),
        crop_dpi=72,
    )
    assert texts == ("Alpha", "Beta")
    assert opens["n"] == 1


def test_tiled_and_cold_readings_stay_with_their_regions(monkeypatch, tmp_path) -> None:
    import lawvm.ingest.visual as visual
    from lawvm.ingest.parsed_store import ParsedIrStore, page_simulacrum_locator

    regions = (
        (BBox(72, 400, 500, 440), 1),
        (BBox(72, 200, 500, 240), 1),
    )
    monkeypatch.setattr(visual, "segment_page_regions", lambda *args, **kwargs: regions)

    class _Vision:
        def __init__(self) -> None:
            self.cold_boxes: list[BBox] = []

        def appraise_page(self, man: object, page_num: int, page_elements: object) -> PageAppraisal:
            del man, page_num, page_elements
            return PageAppraisal(has_content=True, kind="prose", lines="absent", raw="")

        def read_page_tiled(self, man: object, page_num: int, chunk: object, **kwargs: object) -> tuple[str, ...]:
            del man, page_num, chunk, kwargs
            return ("region-one", "")

        def read_region_cold(
            self,
            man: object,
            page_num: int,
            bbox: BBox,
            *,
            dpi: int = 300,
            expected_lines: int = 0,
        ) -> str:
            del man, page_num, dpi, expected_lines
            self.cold_boxes.append(bbox)
            if bbox == regions[0][0]:
                return ""
            return "region-two"

        def propose_page_patch_delta(self, man: object, page_num: int, numbered_lines: str) -> str:
            del man, page_num, numbered_lines
            return ""

    vision = _Vision()
    elements = PageElements(page_num=1, lines=(), page_lines=())
    converged = converge_page(vision, _manifestation(), 1, elements, reading_order_text="x")
    assert vision.cold_boxes == [regions[1][0]]
    assert [node.text for node in converged.nodes] == ["region-one", "region-two"]
    reasons = converged.convergence.gate_reasons
    assert any("region=1" in reason and "status=read" in reason and "source=tiled" in reason for reason in reasons)
    assert any("region=2" in reason and "status=read" in reason and "source=cold" in reason for reason in reasons)
    simulacrum = build_page_simulacrum(
        converged, _manifestation(), 1, elements, reading_order_text="x"
    )
    locator = page_simulacrum_locator(_DIGEST, "ingest", "v1", 1)
    store = ParsedIrStore(str(tmp_path / "sim.farchive"))
    try:
        store.put_page_simulacrum(locator, simulacrum, source_digest=_DIGEST)
        restored = store.get_page_simulacrum(locator)
    finally:
        store.close()
    assert restored is not None
    assert [node.text for node in restored.nodes] == ["region-one", "region-two"]
    restored_reasons = restored.convergence.gate_reasons
    assert any("region=1" in reason and "status=read" in reason and "source=tiled" in reason for reason in restored_reasons)
    assert any("region=2" in reason and "status=read" in reason and "source=cold" in reason for reason in restored_reasons)


def test_conflicting_region_readings_stay_unresolved() -> None:
    regions = ((BBox(72, 400, 500, 440), 1), (BBox(72, 200, 500, 240), 1))
    assert _select_region_text("Region  One", "Region One")[0] == "Region  One"
    nodes, regions_read, complete, findings = _merge_region_readings(
        1,
        regions,
        ("alpha", "tiled-two"),
        (None, "cold-two"),
    )
    assert complete is False
    assert regions_read == 1
    assert [node.text for node in nodes] == ["alpha"]
    assert any(reason.startswith("region_conflict ") and "region=2" in reason for reason in findings)
    assert any("status=conflict" in reason and "region=2" in reason for reason in findings)
    assert not any("tiled-two" == node.text or "cold-two" == node.text for node in nodes)


def test_structural_pages_checks_the_expected_page_population() -> None:
    cases = {
        "first": {2, 3},
        "middle": {1, 3},
        "final": {1, 2},
        "all": set(),
    }
    for name, present in cases.items():
        producer = DoclingStructuralProducer()
        views = DoclingDocumentViews()
        for page_num in present:
            views[page_num] = DoclingPageView(
                elements=(DoclingBlockView(label="text", text=f"p{page_num}"),)
            )
        producer._converted_cache[_DIGEST] = views
        with pytest.raises(DoclingPageUnread) as raised:
            structural_pages(
                producer, _manifestation(), max_pages=10, expected_page_count=3
            )
        missing = min(set(range(1, 4)) - present)
        assert raised.value.page_num == missing, name
        assert raised.value.reason == "page_absent"
        for page_num in range(1, 4):
            if page_num in present:
                continue
            assert any(
                f"page={page_num}" in line and "lawvm_docling_page_absent" in line
                for line in producer.residuals
            ), name


def test_structural_pages_sampling_limit_excludes_the_tail() -> None:
    producer = DoclingStructuralProducer()
    views = DoclingDocumentViews()
    views[1] = DoclingPageView(elements=(DoclingBlockView(label="text", text="one"),))
    views[3] = DoclingPageView(elements=(DoclingBlockView(label="text", text="three"),))
    views[4] = DoclingPageView(elements=(DoclingBlockView(label="text", text="four"),))
    producer._converted_cache[_DIGEST] = views
    with pytest.raises(DoclingPageUnread) as raised:
        structural_pages(producer, _manifestation(), max_pages=2, expected_page_count=4)
    assert raised.value.page_num == 2
    assert any("page=2" in line and "lawvm_docling_page_absent" in line for line in producer.residuals)
    assert not any("page=3" in line or "page=4" in line for line in producer.residuals)


def test_docling_page_with_no_items_is_unread_and_a_blank_is_kept() -> None:
    empty = DoclingStructuralProducer()
    views = DoclingDocumentViews()
    views[1] = DoclingPageView(elements=())
    empty._converted_cache[_DIGEST] = views
    with pytest.raises(DoclingPageUnread) as raised:
        structural_pages(empty, _manifestation(), expected_page_count=1)
    assert raised.value.reason == "no_items"
    assert any("lawvm_docling_page_no_items" in line for line in empty.residuals)
    assert not any("lawvm_docling_page_blank" in line for line in empty.residuals)

    blank = DoclingStructuralProducer()
    kept = DoclingDocumentViews()
    kept[1] = DoclingPageView(elements=(), established_blank=True)
    kept[2] = DoclingPageView(elements=(DoclingBlockView(label="text", text="two"),))
    blank._converted_cache[_DIGEST] = kept
    pages = structural_pages(blank, _manifestation(), expected_page_count=2)
    assert pages[0] == ()
    assert pages[1][0].text == "two"
    assert any("lawvm_docling_page_blank" in line and "page=1" in line for line in blank.residuals)


def _appendix_views(monkeypatch: pytest.MonkeyPatch, page_texts: list[str], views: DoclingDocumentViews):
    import lawvm.ingest.llm_backends.docling_producer as docling_producer
    import lawvm.tools.fi_appendix_structure as appendix

    monkeypatch.setattr(appendix, "_docling_document", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(docling_producer, "_docling_document_to_page_views", lambda _doc: views)
    monkeypatch.setattr(appendix, "_page_texts", lambda _pdf: page_texts)
    monkeypatch.setattr(appendix, "_verify_tables_against_pdfium", lambda *_args, **_kwargs: ())
    return appendix


def test_structure_statute_pdf_checks_missing_first_middle_final_and_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    populations = {
        "first": {2, 3},
        "middle": {1, 3},
        "final": {1, 2},
        "all": set(),
    }
    for name, present in populations.items():
        views = DoclingDocumentViews()
        for page_num in present:
            views[page_num] = DoclingPageView(
                elements=(DoclingBlockView(label="text", text=f"p{page_num}"),)
            )
        appendix = _appendix_views(monkeypatch, ["", "", ""], views)
        diagnostics: list[appendix.AppendixFailure] = []
        appendix.structure_statute_pdf("loc", b"%PDF", _DIGEST, diagnostics=diagnostics)
        absent_pages = {
            item.page_num
            for item in diagnostics
            if item.rule_id == "lawvm_docling_page_absent"
        }
        assert absent_pages == set(range(1, 4)) - present, name


def test_structure_statute_pdf_sampling_limit_excludes_the_tail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = DoclingDocumentViews()
    views[1] = DoclingPageView(elements=(DoclingBlockView(label="text", text="one"),))
    views[4] = DoclingPageView(elements=(DoclingBlockView(label="text", text="tail"),))
    appendix = _appendix_views(monkeypatch, ["", "", "", ""], views)
    diagnostics: list[appendix.AppendixFailure] = []
    appendix.structure_statute_pdf(
        "loc", b"%PDF", _DIGEST, diagnostics=diagnostics, max_pages=2
    )
    absent_pages = {
        item.page_num for item in diagnostics if item.rule_id == "lawvm_docling_page_absent"
    }
    assert absent_pages == {2}
    assert all(item.page_num not in {3, 4} for item in diagnostics)


def test_structure_statute_pdf_no_items_is_not_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    views = DoclingDocumentViews()
    views[1] = DoclingPageView(elements=())
    views[2] = DoclingPageView(elements=(), established_blank=True)
    appendix = _appendix_views(monkeypatch, ["", ""], views)
    diagnostics: list[appendix.AppendixFailure] = []
    appendix.structure_statute_pdf("loc", b"%PDF", _DIGEST, diagnostics=diagnostics)
    rule_ids = {item.rule_id for item in diagnostics}
    assert "lawvm_docling_page_no_items" in rule_ids
    assert "lawvm_docling_page_blank" in rule_ids
    assert "lawvm_docling_page_absent" not in rule_ids
