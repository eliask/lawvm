"""Guard-liveness tests for the bounded IAE-02 stage-account comparator."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.phase_result import Finding
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.tools.certificate_bundle import (
    build_stage_account_row,
    stage_account_root,
    stage_coverage_subroot,
)
from lawvm.tools.stage_account_compare import (
    StageAccountComparisonError,
    StageAccountComparisonErrorCode,
    compare_stage_account_rows,
)

_CORPUS = resolve_farchive_path("finlex.farchive")[0]
_corpus_skip = pytest.mark.skipif(
    not _CORPUS.exists(), reason="data/finlex.farchive not present"
)


def _row(
    stage_id: str, *, changed: bool = False, owned: int = 1, residual_count: int = 1
) -> dict[str, Any]:
    residual = Residual(
        kind="typed_residual",
        reason="comparison_fixture",
        scope="chapter:1/section:1",
        source_unit_id="fixture",
        text="changed" if changed else "stable",
        blocking=False,
    )
    finding = Finding(
        kind="PARSE.DUPLICATE_TARGET_OP",
        role="observation",
        stage="parse",
        detail={"changed": changed},
        blocking=False,
    )
    return build_stage_account_row(
        stage_id,
        StageResult(
            value=None,
            residuals=(residual,),
            findings=(finding,),
            coverage=CoverageCertificate(
                unit="rows", total=2, owned=owned, residual=residual_count
            ),
        ),
    )


def _long_residual_row(
    stage_id: str,
    *,
    reverse: bool = False,
    owned: int = 0,
    total: int = 2,
) -> dict[str, Any]:
    common = "shared-prefix-" + ("x" * 420)
    residuals = (
        Residual(
            kind="typed_residual",
            reason="long_row_a",
            scope="chapter:1/section:1",
            source_unit_id="fixture-a",
            text=common + "-a",
            blocking=False,
        ),
        Residual(
            kind="typed_residual",
            reason="long_row_b",
            scope="chapter:1/section:1",
            source_unit_id="fixture-b",
            text=common + "-b",
            blocking=False,
        ),
    )
    if reverse:
        residuals = tuple(reversed(residuals))
    return build_stage_account_row(
        stage_id,
        StageResult(
            value=None,
            residuals=residuals,
            coverage=CoverageCertificate(
                unit="rows",
                total=total,
                owned=owned,
                residual=2,
            ),
        ),
    )


def test_equal_rows_use_root_fast_path_and_keep_declared_dispositions() -> None:
    result = compare_stage_account_rows([_row("stage.a")], [_row("stage.a")])
    assert result.equivalent is True
    assert result.replay_authorized is False
    assert result.mismatches == ()
    assert {row.component: row.disposition for row in result.dispositions} == {
        "value": "not_represented",
        "evidence": "not_represented",
        "residuals": "represented",
        "findings": "represented",
        "coverage": "represented",
        "authority": "not_represented",
    }
    assert "equivalent=True" in result.human_projection()


def test_stage_account_aggregate_is_set_semantic_for_row_order() -> None:
    expected = [_row("stage.a"), _row("stage.b")]
    actual = list(reversed(expected))
    result = compare_stage_account_rows(expected, actual)
    assert result.equivalent is True
    assert next(row for row in result.relations if row.field == "stage_ids").relation == "set"
    assert next(row for row in result.relations if row.field == "residual_rows").relation == "set"


def test_stage_id_difference_is_a_machine_row() -> None:
    result = compare_stage_account_rows([_row("stage.a")], [_row("stage.b")])
    assert result.equivalent is False
    assert any(row.field == "stage_ids" for row in result.mismatches)
    assert any(row.field == "aggregate_root" for row in result.mismatches)


def test_governed_residual_finding_and_coverage_differences_are_separate() -> None:
    expected = _row("stage.a")
    actual = _row("stage.a", changed=True)
    result = compare_stage_account_rows([expected], [actual])
    fields = {row.field for row in result.mismatches}
    assert {"residual_rows", "finding_rows", "aggregate_root"} <= fields

    changed_coverage = _row("stage.a", owned=2, residual_count=0)
    coverage_result = compare_stage_account_rows([expected], [changed_coverage])
    assert any(row.field == "coverage_row" for row in coverage_result.mismatches)


@pytest.mark.parametrize(
    ("bad_rows", "code"),
    [
        ([{**_row("stage.a"), "unknown": 1}], StageAccountComparisonErrorCode.UNKNOWN_PART),
        ([_row("stage.a"), _row("stage.a")], StageAccountComparisonErrorCode.DUPLICATE_STAGE),
    ],
)
def test_unknown_and_duplicate_parts_refuse_comparison(
    bad_rows: list[dict[str, Any]], code: StageAccountComparisonErrorCode
) -> None:
    with pytest.raises(StageAccountComparisonError) as exc_info:
        compare_stage_account_rows([_row("stage.a")], bad_rows)
    assert exc_info.value.code is code


def test_duplicate_account_row_and_corrupt_declared_root_refuse() -> None:
    duplicate = _row("stage.a")
    duplicate["residual_rows"].append(copy.deepcopy(duplicate["residual_rows"][0]))
    with pytest.raises(StageAccountComparisonError) as exc_info:
        compare_stage_account_rows([_row("stage.a")], [duplicate])
    assert exc_info.value.code is StageAccountComparisonErrorCode.DUPLICATE_ROW

    with pytest.raises(StageAccountComparisonError) as exc_info:
        compare_stage_account_rows(
            [_row("stage.a")], [_row("stage.a")], actual_declared_root="sha256:" + "0" * 64
        )
    assert exc_info.value.code is StageAccountComparisonErrorCode.DECLARED_ROOT


def test_long_distinct_rows_are_not_collapsed_by_bounded_display_projection() -> None:
    row = _long_residual_row("stage.long")

    result = compare_stage_account_rows([row], [row])

    assert result.equivalent is True


def test_residual_row_comparison_obeys_declared_set_semantics() -> None:
    expected = _long_residual_row("stage.long")
    actual = _long_residual_row("stage.long", reverse=True, owned=1, total=3)

    result = compare_stage_account_rows([expected], [actual])

    assert result.equivalent is False
    assert any(row.field == "coverage_row" for row in result.mismatches)
    assert not any(row.field == "residual_rows" for row in result.mismatches)


def test_forged_coverage_arithmetic_refuses_after_roots_are_recomputed() -> None:
    forged = copy.deepcopy(_row("stage.a"))
    coverage = forged["coverage_row"]
    coverage["total"] = 999
    coverage["is_partition"] = True
    forged["coverage_subroot"] = stage_coverage_subroot(coverage)
    forged["stage_account_root"] = stage_account_root(forged)

    with pytest.raises(StageAccountComparisonError) as exc_info:
        compare_stage_account_rows([_row("stage.a")], [forged])

    assert exc_info.value.code is StageAccountComparisonErrorCode.CORRUPT_PART


def test_human_projection_is_bounded() -> None:
    result = compare_stage_account_rows(
        [_row("stage.a"), _row("stage.b")], [_row("stage.a", changed=True), _row("stage.c")]
    )
    projection = result.human_projection(max_rows=1)
    assert "additional mismatch row(s) omitted" in projection
    assert len(projection) < 2_000


@_corpus_skip
@pytest.mark.slow
def test_real_certificate_bundle_rows_use_owner_comparator(
    tmp_path: Path,
) -> None:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    destination = tmp_path / "bundle"
    build_certificate_bundle(
        "482/2024",
        destination,
        granularity="section",
        graph_store_root=tmp_path / "graph",
    )
    rows = [
        json.loads(line)
        for line in (destination / "stages/stage_accounts.jsonl").read_text().splitlines()
    ]
    result = compare_stage_account_rows(rows, rows)
    assert result.equivalent is True
    assert result.replay_authorized is False


__all__ = []
