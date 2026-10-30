"""Interaction-review fixes for ingest geometry, residuals, and Docling (2026-10-30).

Synthetic where the production function is called directly. Not a corpus proof.
"""
from __future__ import annotations

import importlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from lawvm.core.source_document.anchors import BBox
from lawvm.core.source_document.extraction import SourceManifestation
from lawvm.ingest.llm_backends.docling_producer import (
    DoclingBlockView,
    DoclingItemDropped,
    DoclingPageUnread,
    DoclingPageView,
    DoclingStructuralProducer,
    _docling_document_to_page_views,
    _docling_item_page,
    docling_document_to_nodes,
)
from lawvm.ingest.llm_backends.vision_producer import VisionProducerTruncated
from lawvm.ingest.page_elements import PageElementProducer, PageElements, PageLine
from lawvm.ingest.page_level import _apply_delta_wire, converge_page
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

        def save(self, buf: object, format: str) -> None:  # noqa: A002
            del format
            buf.write(b"png-page")  # type: ignore[attr-defined]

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
            raise VisionProducerTruncated(page_num=page_num, detail="dense")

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
    class _Elements:
        notes = ("page 1: image 1 unreadable, skipped",)

    class _Producer:
        def page_elements(self, pdf_bytes: bytes, page_num: int) -> _Elements:
            del pdf_bytes, page_num
            return _Elements()

    lines = _producer_residual_lines(_Producer(), _manifestation(), 1)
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
    assert views[2].elements[0].text == "kept on two"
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
