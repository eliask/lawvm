"""Check section ownership in the printed layout of a wrapped SFS amendment."""

from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from re import Match
from typing import Any

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from lawvm.sweden.grafter import (
    SEOfficialActText,
    _APPENDIX_RE,
    _CHAPTER_RE,
    _SECTION_RE,
    _clean_official_section_tail,
    _is_se_body_footnote_line,
    _join_wrapped_lines,
    _label_norm,
    _normalize_space,
    _se_has_plain_commencement,
)


@dataclass(frozen=True)
class _BodyType:
    regular: str
    italic: str
    bold: str
    size: float
    line_pitch: float
    column_width: float


# Older and newer SFS editions use a continuous Times body column. Section
# markers are bold at the same size and start at the normal column margin.
_SFS_BODY_TYPES = (
    _BodyType("Times-Roman", "Times-Italic", "Times-Bold", 9.6, 11.8, 294.5),
    _BodyType("TimesNewRomanPSMT", "TimesNewRomanPS-ItalicMT", "TimesNewRomanPS-BoldMT", 11.5, 13.6, 347.1),
)


@dataclass(frozen=True)
class _PrintedLine:
    text: str
    chars: list[dict[str, Any]]
    marker: Match[str] | None
    marker_type: _BodyType | None
    marker_width: int
    masthead_present: bool


def _font(char: dict[str, Any]) -> str:
    return char["fontname"].split("+")[-1]


def _ordinary_body_glyph(char: dict[str, Any], style: _BodyType) -> bool:
    return abs(char["size"] - style.size) < 0.15 and _font(char) in {style.regular, style.italic}


def _without_spaces(text: str) -> str:
    return "".join(text.split())


def _outside_column_numeral(
    line: str, chars: list[dict[str, Any]], numeral: str, margin: float, width: float,
) -> tuple[str, list[dict[str, Any]]]:
    length = len(numeral)
    if line.startswith(numeral + " ") and chars[length - 1]["x1"] < margin - 3:
        return line.removeprefix(numeral + " "), chars[length:]
    if line.endswith(" " + numeral) and chars[-length]["x0"] > margin + width + 3:
        return line.removesuffix(" " + numeral), chars[:-length]
    return line, chars


def _starts_printed_footnote(line: str, chars: list[dict[str, Any]]) -> bool:
    if _is_se_body_footnote_line(line):
        return True
    # The note's superscript can be glued to its lead phrase by the renderer.
    marker_length = len(line) - len(line.lstrip("0123456789"))
    return (
        0 < marker_length < len(chars)
        and all(char["size"] < chars[marker_length]["size"] - 0.5 for char in chars[:marker_length])
        and _is_se_body_footnote_line(line[marker_length:].strip())
    )


def _read_printed_line(row: dict[str, Any], masthead: str) -> _PrintedLine:
    line = _normalize_space(row["text"])
    chars = [char for char in row["chars"] if char["text"].strip()]
    length = len(_without_spaces(masthead))
    masthead_present = True
    if line == masthead:
        line, chars = "", []
    elif line.startswith(masthead + " "):
        line, chars = line.removeprefix(masthead + " "), chars[length:]
    elif line.endswith(" " + masthead):
        line, chars = line.removesuffix(" " + masthead), chars[:-length]
    else:
        masthead_present = False
    marker = _SECTION_RE.match(line)
    marker_width = len(_without_spaces(marker["label"])) + 1 if marker is not None else 0
    marker_type = next(
        (style for style in _SFS_BODY_TYPES if 0 < marker_width < len(chars) and all(
            _font(char) == style.bold and abs(char["size"] - style.size) < 0.15
            for char in chars[:marker_width]
        )),
        None,
    )
    return _PrintedLine(line, chars, marker, marker_type, marker_width, masthead_present)


def _se_independently_printed_appendix_labels(
    pdf_bytes: bytes, act: SEOfficialActText, labels: tuple[str, ...],
) -> tuple[str, ...]:
    """Verify a unique, ordinary-type appendix marker in the signed original."""
    try:
        pdf = pdfplumber.open(BytesIO(pdf_bytes))
    except PdfminerException:
        return ()
    counts: Counter[str] = Counter()
    payloads: dict[str, list[_PrintedLine]] = {}
    unsupported_layout: set[str] = set()
    published = {item.label: item for item in act.appendices}
    active_label = ""
    signed_page: int | None = None
    effective = _normalize_space(act.effective_clause)
    commencements: list[str] = []
    previous = ""
    with pdf:
        if len(pdf.pages) > 16:
            return ()
        for page_index, page in enumerate(pdf.pages, 1):
            page_has_text = False
            for row in page.extract_text_lines():
                line = _read_printed_line(row, f"SFS {act.sfs_id}")
                if not line.text:
                    continue
                first_line = not page_has_text
                page_has_text = True
                if signed_page is None:
                    if _se_has_plain_commencement(line.text, act.act_type):
                        commencements.append(line.text)
                    if line.text.casefold() == "på regeringens vägnar":
                        if previous != effective or commencements != [effective]:
                            return ()
                        signed_page = page_index
                    previous = line.text
                    continue
                match = _APPENDIX_RE.fullmatch(line.text)
                label = _label_norm(match["label"]) if match is not None else ""
                if label in labels:
                    counts[label] += 1
                if (
                    first_line and page_index > signed_page and label in published
                    and _se_is_plain_printed_appendix_marker(line, label)
                ):
                    active_label = label
                    payloads.setdefault(label, [])
                    continue
                if active_label in labels and line.chars:
                    # An isolated print-page numeral in the outer page
                    # margin is outside the appendix wording.
                    if (
                        line.text == str(page_index)
                        and line.chars[0]["top"] > page.height - 165
                        and line.chars[0]["x0"] > page.width - 115
                    ):
                        continue
                    payloads[active_label].append(line)
            if active_label not in labels:
                continue
            if page.images or page.rotation or page.lines or page.rects:
                # The Sweden appendix receiver has no table or map payload.
                unsupported_layout.add(active_label)
            body = payloads[active_label]
            if body:
                margin = body[0].chars[0]["x0"]
                width = max(style.column_width for style in _SFS_BODY_TYPES)
                if any(curve["x0"] < margin + width and curve["x1"] > margin for curve in page.curves):
                    unsupported_layout.add(active_label)
    proven: list[str] = []
    for label in labels:
        body = payloads.get(label, [])
        if counts[label] != 1 or not body or label in unsupported_layout:
            continue
        margin = body[0].chars[0]["x0"]
        width = max(style.column_width for style in _SFS_BODY_TYPES)
        if any(abs(line.chars[0]["x0"] - margin) > 0.8 or line.chars[-1]["x1"] > margin + width + 0.8 for line in body):
            continue
        visible = _join_wrapped_lines([line.text for line in body])
        appendix = published[label]
        if _without_spaces(visible) == _without_spaces(appendix.title + " " + appendix.text):
            proven.append(label)
    return tuple(proven)


def _se_is_plain_printed_appendix_marker(line: _PrintedLine, label: str) -> bool:
    # A glued superscript belongs to documentation, even if pdftotext
    # represented it as an additional digit of the label.
    marker = line.chars
    return (
        _without_spaces(line.text).casefold() == "bilaga" + label
        and len(marker) == len("Bilaga") + len(label)
        and all(abs(char["size"] - marker[0]["size"]) < 0.15 for char in marker)
        and all(abs(char["top"] - marker[0]["top"]) < 0.5 for char in marker)
    )


def _se_printed_body_disagreement(pdf_bytes: bytes, act: SEOfficialActText) -> str:
    """Return the first unproved part of the layout, or an empty string."""
    labels = tuple(provision.label for provision in act.provisions)
    if not labels:
        return "The printed replacement has no section payload."
    try:
        pdf = pdfplumber.open(BytesIO(pdf_bytes))
    except PdfminerException:
        return "The original PDF layout could not be read."

    paragraphs: list[list[str]] = []
    body_type: _BodyType | None = None
    masthead = f"SFS {act.sfs_id}"
    commencement = _normalize_space(act.effective_clause)
    first_page_id = False
    ended = False
    column_by_page_side: dict[int, float] = {}
    with pdf:
        if len(pdf.pages) > 16:
            return "The PDF is outside the supported single-column layout."
        for page_index, page in enumerate(pdf.pages, 1):
            lines = [_read_printed_line(row, masthead) for row in page.extract_text_lines()]
            if page_index == 1:
                first_page_id = any(line.masthead_present for line in lines)
            side = page_index % 2
            anchors = [line.chars[0]["x0"] for line in lines if line.marker_type is not None]
            margin = anchors[0] if anchors else column_by_page_side.get(side)
            if anchors:
                if any(abs(anchor - anchors[0]) > 0.8 for anchor in anchors[1:]):
                    return "The PDF section anchors do not share one body column."
                earlier_margin = column_by_page_side.setdefault(side, anchors[0])
                if abs(earlier_margin - anchors[0]) > 0.8:
                    return "The PDF changes the body column on the same side of the printed sheet."
            previous_top: float | None = None
            footnotes_started = False
            for printed_line in lines:
                line, chars = printed_line.text, printed_line.chars
                if not line:
                    continue
                marker, marker_type = printed_line.marker, printed_line.marker_type
                if marker is not None and marker_type is not None:
                    if len(paragraphs) >= len(labels) or _label_norm(marker["label"]) != labels[len(paragraphs)]:
                        return "The PDF section anchors do not match the replacement list."
                    if body_type is not None and (marker_type != body_type or ended or footnotes_started):
                        return "An additional section boundary occurs outside the replacement body."
                    body_type = marker_type
                    assert margin is not None
                    body_chars = chars[printed_line.marker_width:]
                    while (
                        body_chars and body_chars[0]["text"].isdecimal()
                        and body_chars[0]["size"] < body_type.size - 0.5
                    ):
                        body_chars = body_chars[1:]
                    if not body_chars or not all(_ordinary_body_glyph(char, body_type) for char in body_chars):
                        return f"The PDF does not establish the body following section {labels[len(paragraphs)]}."
                    marker_right = chars[printed_line.marker_width - 1]["x1"]
                    if (
                        not marker_right - 0.8 <= body_chars[0]["x0"] <= marker_right + body_type.size * 2
                        or body_chars[-1]["x1"] > margin + body_type.column_width + 1.5
                    ):
                        return f"The first line of section {labels[len(paragraphs)]} leaves its printed section column."
                    paragraphs.append([_clean_official_section_tail(line, marker["tail"])])
                    previous_top = chars[0]["top"]
                    continue
                if body_type is None or ended:
                    continue
                if line == commencement:
                    if footnotes_started:
                        return "The PDF commencement follows a printed page-footnote boundary."
                    ended = True
                    continue
                if margin is None:
                    return "No numbered section establishes this page's body column."
                numeral = str(page_index)
                if line == numeral and (
                    chars[-1]["x1"] < margin - 3 or chars[0]["x0"] > margin + body_type.column_width + 3
                ):
                    continue
                line, chars = _outside_column_numeral(line, chars, numeral, margin, body_type.column_width)

                regular = [char for char in chars if _ordinary_body_glyph(char, body_type)]
                if not regular and chars and all(char["size"] < body_type.size - 0.5 for char in chars):
                    if not footnotes_started and not _starts_printed_footnote(line, chars):
                        return f"The PDF body has smaller text without a page-note anchor: {line[:140]}"
                    # An explicitly marked page-note suffix ends this page's
                    # body. The extracted body must exclude that suffix too.
                    footnotes_started = True
                    continue
                if footnotes_started:
                    return "The page's section body resumes after a printed footnote."
                if len(regular) < len(chars):
                    return f"The PDF body contains an unproved layout line: {line[:140]}"
                if not regular:
                    return "The PDF body contains an unreadable line."
                if (
                    not margin - 0.8 <= regular[0]["x0"] <= margin + body_type.size + 0.8
                    or regular[-1]["x1"] > margin + body_type.column_width + 1.5
                ):
                    return f"The PDF body contains text outside its section column: {line[:140]}"
                top = regular[0]["top"]
                if previous_top is not None and abs(top - previous_top - body_type.line_pitch) > 0.8:
                    return "The PDF has a layout break inside a replacement section."
                previous_top = top
                paragraphs[-1].append(line)

    if not first_page_id or not ended or len(paragraphs) != len(labels):
        return "The PDF does not establish the complete replacement body and commencement boundary."
    for provision, lines in zip(act.provisions, paragraphs, strict=True):
        if _without_spaces(_join_wrapped_lines(lines)) != _without_spaces(provision.text):
            return f"The extracted text of section {provision.label} differs from the printed section body."
    return ""


def _se_closed_printed_section(
    lines: list[_PrintedLine], start: int, end: int,
) -> str | None:
    """Read one section between two numbered anchors on a printed page."""
    first, following = lines[start], lines[end]
    style = first.marker_type
    if (
        style is None or following.marker_type != style or first.marker is None
        or abs(first.chars[0]["x0"] - following.chars[0]["x0"]) > 0.8
    ):
        return None
    margin = first.chars[0]["x0"]
    first_body = first.chars[first.marker_width:]
    while first_body and first_body[0]["text"].isdecimal() and first_body[0]["size"] < style.size - 0.5:
        first_body = first_body[1:]
    if (
        not first_body or not all(_ordinary_body_glyph(char, style) for char in first_body)
        or first_body[0]["x0"] > first.chars[first.marker_width - 1]["x1"] + 2 * style.size
        or first_body[-1]["x1"] > margin + style.column_width + 1.5
    ):
        return None
    wording = [_clean_official_section_tail(first.text, first.marker["tail"])]
    last_top = first_body[0]["top"]
    for line in lines[start + 1:end]:
        if not line.text:
            continue
        if (
            not all(_ordinary_body_glyph(char, style) for char in line.chars)
            or not margin - 0.8 <= line.chars[0]["x0"] <= margin + style.size + 0.8
            or line.chars[-1]["x1"] > margin + style.column_width + 1.5
            or abs(line.chars[0]["top"] - last_top - style.line_pitch) > 0.8
        ):
            return None
        wording.append(line.text)
        last_top = line.chars[0]["top"]
    return _without_spaces(_join_wrapped_lines(wording))


def _se_independently_printed_sections(pdf_bytes: bytes, act: SEOfficialActText) -> dict[str, str]:
    """Find sections whose complete wording agrees with an independent layout read."""
    try:
        pdf = pdfplumber.open(BytesIO(pdf_bytes))
    except PdfminerException:
        return {}
    seen: dict[str, list[tuple[str, str | None]]] = {}
    chapter_label = ""
    with pdf:
        if len(pdf.pages) > 16:
            return {}
        for page in pdf.pages:
            lines = [_read_printed_line(row, f"SFS {act.sfs_id}") for row in page.extract_text_lines()]
            boundaries: list[int] = []
            chapter_at: dict[int, str] = {}
            for index, line in enumerate(lines):
                if (
                    (header := _CHAPTER_RE.fullmatch(line.text))
                    and all(_font(char) in {"Times-Bold", "TimesNewRomanPS-BoldMT"} for char in line.chars)
                ):
                    if not header["title"]:
                        chapter_label = _label_norm(header["label"])
                        boundaries.append(index)
                    elif chapter_label:
                        chapter_label = "unproved"
                        boundaries.append(index)
                if line.marker_type is not None:
                    boundaries.append(index)
                    chapter_at[index] = chapter_label
            for start, end in zip(boundaries, boundaries[1:], strict=False):
                marker = lines[start].marker
                if marker is not None and start in chapter_at:
                    seen.setdefault(_label_norm(marker["label"]), []).append(
                        (chapter_at[start], _se_closed_printed_section(lines, start, end))
                    )
            if boundaries and (terminal := boundaries[-1]) in chapter_at:
                marker = lines[terminal].marker
                assert marker is not None
                seen.setdefault(_label_norm(marker["label"]), []).append((chapter_at[terminal], None))
    return {
        provision.label: sightings[0][0]
        for provision in act.provisions
        if len(sightings := seen.get(provision.label, ())) == 1
        and sightings[0][1] == _without_spaces(provision.text)
    }
