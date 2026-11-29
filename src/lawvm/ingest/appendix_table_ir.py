"""Pure appendix table IR carriers shared by ingest producers and tooling."""

from dataclasses import dataclass
from collections.abc import Sequence

from lawvm.core.op_equivalence import DEFAULT_FOLD_PROFILE, FoldProfile, text_equivalence

ROUTE_SELF_VERIFIED = "self_verified"
ROUTE_VISION_ESCALATE = "vision_escalate"
ROUTE_NO_WITNESS_DEFERRED = "no_witness_deferred"


@dataclass(frozen=True, slots=True)
class StructuredCell:
    row: int
    col: int
    text: str
    is_header: bool
    bbox: tuple[float, float, float, float] | None


@dataclass(frozen=True, slots=True)
class StructuredTable:
    locator: str
    page_num: int
    table_index: int
    n_rows: int
    n_cols: int
    caption: str
    cells: tuple[StructuredCell, ...]

    def cell_texts(self) -> tuple[str, ...]:
        return tuple(c.text for c in self.cells)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "page_num": self.page_num,
            "table_index": self.table_index,
            "n_rows": self.n_rows,
            "n_cols": self.n_cols,
            "caption": self.caption,
            "cells": [
                {
                    "row": cell.row,
                    "col": cell.col,
                    "text": cell.text,
                    "is_header": cell.is_header,
                    "bbox": cell.bbox,
                }
                for cell in self.cells
            ],
        }


@dataclass(frozen=True, slots=True)
class TableCellDivergence:
    row: int
    col: int
    docling_text: str
    witness_text: str
    descriptor: str = ""


@dataclass(frozen=True, slots=True)
class TableVerification:
    locator: str
    page_num: int
    table_index: int
    n_cells: int
    n_exact: int
    n_no_witness: int
    divergences: tuple[TableCellDivergence, ...]

    @property
    def exact(self) -> bool:
        return not self.divergences

    def to_jsonable(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "page_num": self.page_num,
            "table_index": self.table_index,
            "n_cells": self.n_cells,
            "n_exact": self.n_exact,
            "n_no_witness": self.n_no_witness,
            "exact": self.exact,
            "divergences": [
                {
                    "row": d.row,
                    "col": d.col,
                    "docling": d.docling_text,
                    "witness": d.witness_text,
                }
                for d in self.divergences
            ],
        }


@dataclass(frozen=True, slots=True)
class TextRun:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def center_y(self) -> float:
        return (self.y0 + self.y1) / 2.0


def _page_word_tokens(runs: Sequence[TextRun]) -> list[tuple[str, list[TextRun]]]:
    tokens: list[tuple[str, list[TextRun]]] = []
    cur_text: list[str] = []
    cur_runs: list[TextRun] = []
    for run in runs:
        if run.text == " ":
            if cur_runs:
                tokens.append(("".join(cur_text), cur_runs))
                cur_text, cur_runs = [], []
            continue
        cur_text.append(run.text)
        cur_runs.append(run)
    if cur_runs:
        tokens.append(("".join(cur_text), cur_runs))
    return tokens


def _union_run_bbox(
    runs: Sequence[TextRun],
) -> tuple[float, float, float, float] | None:
    if not runs:
        return None
    return (
        min(r.x0 for r in runs),
        min(r.y0 for r in runs),
        max(r.x1 for r in runs),
        max(r.y1 for r in runs),
    )


def recover_cell_bboxes_from_runs(
    cells: Sequence[tuple[int, int, str]],
    runs: Sequence[TextRun],
    *, fold_profile: FoldProfile = DEFAULT_FOLD_PROFILE,
) -> dict[tuple[int, int], tuple[float, float, float, float]]:
    page_tokens = _page_word_tokens(runs)
    token_texts = [t for t, _ in page_tokens]
    n = len(page_tokens)
    out: dict[tuple[int, int], tuple[float, float, float, float]] = {}
    for row, col, text in cells:
        ctoks = text.split()
        k = len(ctoks)
        if k == 0 or k > n:
            continue
        cell_join = " ".join(ctoks)
        hits = [
            i
            for i in range(n - k + 1)
            if " ".join(token_texts[i : i + k]) == cell_join
        ]
        if len(hits) == 0:
            hits = [
                i
                for i in range(n - k + 1)
                if text_equivalence(" ".join(token_texts[i : i + k]), text, fold_profile).equal
            ]
        if len(hits) != 1:
            continue
        i = hits[0]
        window_runs: list[TextRun] = []
        for j in range(i, i + k):
            window_runs.extend(page_tokens[j][1])
        bbox = _union_run_bbox(window_runs)
        if bbox is not None:
            out[(row, col)] = bbox
    return out


def _route_from_verdict(*, has_divergence: bool, n_exact: int) -> str:
    if has_divergence:
        return ROUTE_VISION_ESCALATE
    if n_exact > 0:
        return ROUTE_SELF_VERIFIED
    return ROUTE_NO_WITNESS_DEFERRED


def table_escalation_route(verification: TableVerification) -> str:
    return _route_from_verdict(
        has_divergence=bool(verification.divergences), n_exact=verification.n_exact
    )


__all__ = [
    "ROUTE_NO_WITNESS_DEFERRED",
    "ROUTE_SELF_VERIFIED",
    "ROUTE_VISION_ESCALATE",
    "StructuredCell",
    "StructuredTable",
    "TableCellDivergence",
    "TableVerification",
    "TextRun",
    "recover_cell_bboxes_from_runs",
    "table_escalation_route",
]
