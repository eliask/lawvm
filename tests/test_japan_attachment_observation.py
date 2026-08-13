"""Observation-only PDF/image attachment extraction for the Japan frontend."""

from __future__ import annotations

import io
import json
from argparse import Namespace

import pytest

import lawvm.japan.attachment_observation as attachment_observation
from lawvm.japan.attachment_observation import (
    JPAttachmentLayoutObservation,
    JPAttachmentObservation,
    extract_japan_attachment_layout,
    extract_japan_attachment_observation,
)
from lawvm.japan import cli as japan_cli


def _build_pdf(
    *, lines: tuple[str, ...] = (), page_groups: tuple[tuple[str, ...], ...] | None = None
) -> bytes:
    """Build a tiny valid text-layer PDF without an authoring dependency."""

    groups = page_groups if page_groups is not None else (lines,)
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
    }
    page_ids: list[int] = []
    for page_index, group in enumerate(groups):
        page_id = 3 + page_index * 2
        content_id = page_id + 1
        page_ids.append(page_id)
        content_lines = []
        y = 700
        for line in group:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content_lines.append(f"BT /F1 10 Tf 10 {y} Td ({safe}) Tj ET")
            y -= 20
        content = "\n".join(content_lines).encode("latin-1")
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            + f"/Resources << /Font << /F1 {3 + len(groups) * 2} 0 R >> >> ".encode()
            + f"/Contents {content_id} 0 R >>".encode()
        )
        objects[content_id] = (
            b"<< /Length "
            + str(len(content)).encode()
            + b" >>\nstream\n"
            + content
            + b"\nendstream"
        )
    font_id = 3 + len(groups) * 2
    objects[2] = (
        b"<< /Type /Pages /Kids ["
        + " ".join(f"{page_id} 0 R" for page_id in page_ids).encode()
        + f"] /Count {len(page_ids)} >>".encode()
    )
    objects[font_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    output = b"%PDF-1.7\n"
    offsets: dict[int, int] = {}
    for number, body in sorted(objects.items()):
        offsets[number] = len(output)
        output += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref_offset = len(output)
    object_count = max(objects) + 1
    output += f"xref\n0 {object_count}\n0000000000 65535 f \n".encode()
    for number in range(1, object_count):
        output += f"{offsets[number]:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {object_count} /Root 1 0 R >>\nstartxref\n".encode()
        + str(xref_offset).encode()
        + b"\n%%EOF"
    )
    return output


def test_pdf_text_observation_has_source_coordinates_and_neutral_authority() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_observation(
        _build_pdf(lines=("Article one body", "Article two body")),
        locator="jp://law/406/revision/r/attachment/text.pdf",
    )

    assert result.authority.is_neutral
    assert result.value.replay_authorized is False
    assert result.value.complete
    assert result.value.page_count == 1
    assert result.value.pages[0].status == "text"
    assert result.value.pages[0].text_spans[0].char_start == 0
    assert result.value.pages[0].text_spans[0].char_end == len(
        result.value.pages[0].text
    )
    assert result.coverage.is_partition()
    assert result.coverage.is_clean
    assert not result.residuals
    assert result.evidence.witnesses[0].digest is not None


def test_pdf_geometry_layout_preserves_horizontal_lines() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_layout(
        _build_pdf(lines=("Article one body", "Article two body")),
        locator="jp://law/406/revision/r/attachment/layout.pdf",
    )

    assert isinstance(result.value, JPAttachmentLayoutObservation)
    assert result.authority.is_neutral
    assert result.value.replay_authorized is False
    assert result.value.complete
    assert result.value.orientation == "horizontal"
    assert [line.text for line in result.value.lines] == [
        "Article one body",
        "Article two body",
    ]
    assert result.value.lines[0].char_start == 0
    assert result.value.lines[0].char_end == len(result.value.lines[0].text)
    assert result.coverage.is_partition()
    assert result.coverage.is_clean
    assert not result.residuals


def test_pdf_geometry_layout_separates_source_page_label_from_pdf_page_index() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_layout(
        _build_pdf(lines=("Gazette page five",)),
        locator="jp://gazette/20211110/page/5.pdf",
        page_number=5,
        page_index=1,
    )

    assert isinstance(result.value, JPAttachmentLayoutObservation)
    assert result.value.page_number == 5
    assert result.value.physical_page_index == 1
    assert result.value.lines[0].page_number == 5
    assert result.value.lines[0].text == "Gazette page five"
    assert result.coverage.is_clean


def test_pdf_geometry_layout_reconstructs_vertical_columns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Page:
        width = 100
        height = 100

        def extract_words(self, **_kwargs: object) -> tuple[dict[str, object], ...]:
            return (
                {"text": "令", "x0": 80, "top": 0, "x1": 88, "bottom": 8},
                {"text": "和", "x0": 80, "top": 8, "x1": 88, "bottom": 16},
                {"text": "三", "x0": 80, "top": 16, "x1": 88, "bottom": 24},
                {"text": "年", "x0": 80, "top": 24, "x1": 88, "bottom": 32},
                {"text": "本文", "x0": 50, "top": 0, "x1": 62, "bottom": 8},
            )

    class _Document:
        pages = (_Page(),)
        closed = False

        def close(self) -> None:
            self.closed = True

    document = _Document()

    class _PdfPlumber:
        @staticmethod
        def open(_stream: object) -> _Document:
            return document

    monkeypatch.setattr(
        attachment_observation.importlib,
        "import_module",
        lambda name: _PdfPlumber if name == "pdfplumber" else pytest.fail(name),
    )
    result = extract_japan_attachment_layout(
        b"%PDF-geometry-witness",
        locator="jp://law/406/revision/r/attachment/vertical.pdf",
    )

    assert result.authority.is_neutral
    assert result.value.orientation == "vertical"
    assert result.value.complete
    assert result.value.lines[0].text == "令和三年"
    assert result.value.lines[0].x0 == 80
    assert document.closed
    assert result.coverage.is_partition()
    assert result.coverage.is_clean
    assert not result.residuals


def test_pdf_geometry_layout_keeps_malformed_word_residual_visible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Page:
        width = 100
        height = 100

        def extract_words(self, **_kwargs: object) -> tuple[dict[str, object], ...]:
            return (
                {"text": "ok", "x0": 10, "top": 10, "x1": 20, "bottom": 20},
                {"text": "bad", "x0": 20, "top": 20, "x1": 10, "bottom": 30},
            )

    class _Document:
        pages = (_Page(),)
        closed = False

        def close(self) -> None:
            self.closed = True

    document = _Document()

    class _PdfPlumber:
        @staticmethod
        def open(_stream: object) -> _Document:
            return document

    monkeypatch.setattr(
        attachment_observation.importlib,
        "import_module",
        lambda name: _PdfPlumber if name == "pdfplumber" else pytest.fail(name),
    )
    result = extract_japan_attachment_layout(
        b"%PDF-geometry-malformed",
        locator="jp://law/406/revision/r/attachment/malformed.pdf",
    )

    assert result.value.processed_word_count == 1
    assert result.value.omitted_word_count == 1
    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert result.has_blocking_residual
    assert "japan_attachment_layout_word_bounds_invalid" in {
        residual.kind for residual in result.residuals
    }
    assert document.closed


def test_pdf_parse_failure_is_a_blocking_typed_residual() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_observation(
        b"%PDF-this-is-not-a-valid-document",
        locator="jp://law/406/revision/r/attachment/bad.pdf",
    )

    assert result.value.complete is False
    assert result.value.extraction_method == "unresolved"
    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert result.has_blocking_residual
    assert result.residuals[0].kind == "japan_attachment_pdf_parse_failed"


def test_pdf_page_inventory_failure_is_typed_and_closes_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Document:
        closed = False

        @property
        def pages(self) -> tuple[object, ...]:
            raise RuntimeError("page inventory unavailable")

        def close(self) -> None:
            self.closed = True

    document = _Document()

    class _PdfPlumber:
        @staticmethod
        def open(_stream: object) -> _Document:
            return document

    monkeypatch.setattr(
        attachment_observation.importlib,
        "import_module",
        lambda name: _PdfPlumber if name == "pdfplumber" else pytest.fail(name),
    )
    result = extract_japan_attachment_observation(
        b"%PDF-page-inventory-witness",
        locator="jp://law/406/revision/r/attachment/inventory.pdf",
    )

    assert result.value.complete is False
    assert result.value.page_count == 0
    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert [residual.kind for residual in result.residuals] == [
        "japan_attachment_pdf_page_inventory_failed"
    ]
    assert document.closed


def test_image_observation_keeps_raw_image_as_image_only_without_ocr() -> None:
    image_module = pytest.importorskip("PIL.Image")
    image_bytes = io.BytesIO()
    image_module.new("RGB", (13, 17), color=(255, 255, 255)).save(
        image_bytes, format="PNG"
    )
    result = extract_japan_attachment_observation(
        image_bytes.getvalue(),
        locator="jp://law/406/revision/r/attachment/form.png",
    )

    assert result.value.kind == "image"
    assert result.value.image_width == 13
    assert result.value.image_height == 17
    assert result.value.pages[0].status == "image_only"
    assert result.value.extraction_method == "source_image_no_ocr"
    assert result.value.complete
    assert result.authority.is_neutral
    assert not result.residuals


def test_pdf_page_cap_remains_visible_in_coverage_and_residuals() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_observation(
        _build_pdf(page_groups=(("body one",), ("body two",))),
        locator="jp://law/406/revision/r/attachment/capped.pdf",
        max_pages=1,
    )
    assert not result.value.complete
    assert result.value.page_count == 2
    assert result.value.omitted_page_count == 1
    assert result.coverage.residual == 1
    assert result.residuals[0].kind == "japan_attachment_pdf_page_scope_capped"
    assert result.coverage.is_partition()


def test_pdf_text_budget_is_a_typed_unresolved_page_not_silent_truncation() -> None:
    pytest.importorskip("pdfplumber")
    result = extract_japan_attachment_observation(
        _build_pdf(lines=("long body text",)),
        locator="jp://law/406/revision/r/attachment/text-budget.pdf",
        max_text_chars=3,
    )
    assert result.value.pages[0].status == "unresolved"
    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert result.residuals[0].kind == "japan_attachment_pdf_text_scope_capped"


def test_unknown_attachment_kind_does_not_become_replay_input() -> None:
    result = extract_japan_attachment_observation(
        b"not a supported attachment",
        locator="jp://law/406/revision/r/attachment/data.bin",
    )
    assert isinstance(result.value, JPAttachmentObservation)
    assert result.value.kind == "unknown"
    assert result.value.replay_authorized is False
    assert result.residuals[0].kind == "japan_attachment_media_type_unresolved"
    assert result.has_blocking_residual


def test_observe_attachment_cli_is_read_only_and_projects_residuals(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class _Archive:
        def get(self, locator: str) -> bytes | None:
            assert locator.endswith("/attachment/data.bin")
            return b"not a supported attachment"

        def close(self) -> None:
            pass

    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _Archive())
    japan_cli.main(
        Namespace(
            japan_command="observe-attachment",
            locator="jp://law/406/revision/r/attachment/data.bin",
            dest=None,
            media_type=None,
            max_pages=10,
            max_text_chars=100,
        )
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["observation"]["replay_authorized"] is False
    assert payload["replay_authorized"] is False
    assert payload["residuals"][0]["kind"] == "japan_attachment_media_type_unresolved"
