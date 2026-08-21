"""Bounded accounting runner for the Finnish pipeline capture corpus.

The former ``tests/test_fi_pipeline_gold.py`` lane expanded one pytest item
per capture and used collection/case skips when either the capture database or
source XML was unavailable. This module keeps the same canonical owners
(``CaptureStore`` and the four pure FI pipeline functions) while making
availability and selection explicit:

* the capture population is loaded once;
* each selected capture emits one result for each of the four checks;
* source/database availability is a typed batch receipt, not a skipped test;
* a limit or exact ``case_id`` records every unselected stable case id in the
  population receipt; and
* JSONL output is an observation/projection surface only.  It grants no replay
  authority and does not alter the capture store or legal state.

This is deliberately a runner for one phase-local corpus surface, not a
generic test ontology or a second FI compiler.  The old parametrized tests
remain the parity predecessor until a saved run proves exact population and
outcome parity.
"""
import argparse
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, TextIO

from lawvm.core.pipeline_capture import AmendmentCapture, CaptureStore
from lawvm.corpus_store import CorpusStore, get_corpus_store
from lawvm.finland.citation_routing import _johtolause_references_parent
from lawvm.finland.johtolause import extract_legal_ops
from lawvm.finland.kumotaan import _extract_kumotaan_section_refs
from lawvm.finland.metadata import get_johtolause
from lawvm.tools.boundary_clock import boundary_live_utc_clock

SCHEMA = "lawvm.fi_pipeline_gold_batch.v1"
DEFAULT_CAPTURE_DB = Path(".cache/pipeline_gold.db")
DEFAULT_OUTPUT = Path(".tmp/fi_pipeline_gold_batch.jsonl")
CheckName = Literal[
    "johtolause_extraction",
    "peg_ops_count_and_actions",
    "citation_match",
    "kumotaan_refs_overlap_peg_repeal_sections",
]
OutcomeStatus = Literal[
    "pass",
    "failure",
    "typed_unavailable",
    "infrastructure_error",
]
AvailabilityStatus = Literal["available", "typed_unavailable", "infrastructure_error"]
SelectionMode = Literal["all", "limit", "case_id"]
PopulationStatus = Literal["measured", "typed_unavailable"]

CHECK_NAMES: tuple[CheckName, ...] = (
    "johtolause_extraction",
    "peg_ops_count_and_actions",
    "citation_match",
    "kumotaan_refs_overlap_peg_repeal_sections",
)

_HISTORICAL_PREAMBLE_OVERRIDE_RULE_ID = (
    "fi_pipeline_gold_batch.historical_preamble_override"
)

# These six captures predate whole-formula extraction.  The predecessor gold
# lane explicitly compared them with the current extractor's full formula,
# while retaining the old capture row as the saved witness.  Keep the
# exception in this observation runner as a named, finite projection rule;
# it never changes a capture, replay operation, or legal-state value.
_HISTORICAL_PREAMBLE_OVERRIDES: dict[tuple[str, str], str] = {
    (
        "1734/3-000",
        "1929/237",
    ): (
        "Eduskunnan päätöksen mukaisesti kumotaan täten kauppakaaren 15 luvun 11 § ja\n"
        "                \n"
        "                    \n"
        "                        muutetaan\n"
        "                         saman kaaren 1 luvun 8 §, 10 luvun 13 § ja 15 luvun 10 § näin kuuluviksi:"
    ),
    (
        "1734/3-000",
        "1973/390",
    ): (
        "Eduskunnan päätöksen mukaisesti \n"
        "                    muutetaan\n"
        "                     kauppakaaren 12 luvun nimike ja 12 § ja \n"
        "                \n"
        "                \n"
        "                    \n"
        "                        lisätään\n"
        "                          9 lukuun määräajasta velkomisasioissa sekä julkisesta haasteesta velkojille 9 päivänä marraskuuta 1868 annetulla asetuksella kumotun 12 §:n sijaan uusi 12 § sekä uusi 13 § seuraavasti:"
    ),
    (
        "1734/4-000",
        "1921/274",
    ): (
        "Eduskunnan päätöksen mukaisesti kumotaan täten oikeudenkäymiskaaren 22 luku ja säädetään, että saman kaaren 23 luvun 1 ja 5 §, 24 luvun 3, 5 ja 7 §, 27 luvun 9 § ja 30 luvun 13 §\n"
        "                \n"
        "                    \n"
        "                        muutetaan\n"
        "                         näin kuuluviksi:"
    ),
    (
        "1734/4-000",
        "1929/240",
    ): (
        "Eduskunnan päätöksen mukaisesti kumotaan täten oikeudenkäymiskaaren 10 luvun 8 ja 9 § sekä\n"
        "                \n"
        "                    \n"
        "                        muutetaan\n"
        "                         saman luvun 2, 10 ja 11 § näin kuuluviksi:"
    ),
    (
        "1734/4-000",
        "1948/685",
    ): (
        "Eduskunnan päätöksen mukaisesti muutetaan oikeudenkäymiskaaren 10 luvun 10 §, sellaisena kuin se on 13 päivänä kesäkuuta 1929 annetussa laissa, sekä\n"
        "                \n"
        "                    \n"
        "                        lisätään\n"
        "                         sanottuun lukuun 10 a § seuraavasti:"
    ),
    (
        "1734/4-000",
        "1955/3",
    ): (
        "muutetaan\n"
        "                         oikeudenkäymiskaaren 21 luvun 4 §:n 1 momentti, sellaisena kuin se on 7 päivänä syyskuuta 1901 annetussa asetuksessa (36/01), näin kuuluvaksi:"
    ),
}

_OUTCOME_STATUSES: tuple[OutcomeStatus, ...] = (
    "pass",
    "failure",
    "typed_unavailable",
    "infrastructure_error",
)


class GoldBatchDiagnostic(RuntimeError):
    """A named batch-input or exact-selector failure.

    The diagnostic is intentionally distinct from a per-case ``failure`` row:
    an invalid selector or malformed batch input means no authorized case run
    was requested and must fail loudly rather than fall back to a nearby case.
    """


class GoldBatchBoundaryFailure(RuntimeError):
    """Bounded diagnostic for a case, source, or store boundary failure."""

    def __init__(self, rule_id: str, exc: Exception) -> None:
        self.rule_id = rule_id
        self.detail = f"{type(exc).__name__}: {exc}"[:400]
        super().__init__(f"{rule_id}: {self.detail}")


@dataclass(frozen=True, slots=True)
class GoldCase:
    """Stable identity for one captured amendment; identity is not ordinal."""

    statute_id: str
    amendment_id: str

    @property
    def case_id(self) -> str:
        return f"{self.statute_id}/{self.amendment_id}"


@dataclass(frozen=True, slots=True)
class BatchAvailability:
    """One explicit availability decision for the two required input stores."""

    status: AvailabilityStatus
    capture_db: str
    capture_detail: str
    source_store: str
    source_detail: str


@dataclass(frozen=True, slots=True)
class BatchPopulation:
    """Measured population and explicit bounded-selection accounting."""

    status: PopulationStatus
    total_cases: int
    case_ids: tuple[str, ...]
    selected_case_ids: tuple[str, ...]
    not_selected_case_ids: tuple[str, ...]
    selection_mode: SelectionMode
    limit: int | None
    requested_case_id: str | None


@dataclass(frozen=True, slots=True)
class GoldCaseResult:
    """One check result; ``witness_id`` is stable across bounded reruns."""

    case_id: str
    statute_id: str
    amendment_id: str
    check: CheckName
    witness_id: str
    status: OutcomeStatus
    reason_code: str
    detail: str
    source_available: bool | None
    source_snippet: str

    def to_json(self) -> dict[str, object]:
        """Return a projection row; this dict does not cross a semantic waist."""

        return asdict(self)


@dataclass(frozen=True, slots=True)
class GoldBatchReport:
    """Complete observation report, including residuals and selection receipt."""

    availability: BatchAvailability
    population: BatchPopulation
    results: tuple[GoldCaseResult, ...]

    @property
    def status_counts(self) -> dict[str, int]:
        counts = Counter(result.status for result in self.results)
        return {status: counts.get(status, 0) for status in _OUTCOME_STATUSES}

    def summary_json(self) -> dict[str, object]:
        """Return the JSONL envelope row for this report."""

        return {
            "record_type": "batch_summary",
            "schema": SCHEMA,
            "authority": "observation_only",
            "availability": asdict(self.availability),
            "population": asdict(self.population),
            "status_counts": self.status_counts,
            "result_count": len(self.results),
        }

    def jsonl_rows(self) -> tuple[dict[str, object], ...]:
        """Return summary first, then deterministic selected-case results."""

        return (self.summary_json(),) + tuple(
            {
                "record_type": "case_result",
                "schema": SCHEMA,
                "authority": "observation_only",
                **result.to_json(),
            }
            for result in self.results
        )


SourceLoader = Callable[[str], bytes | None]


def _short(value: object, *, limit: int = 400) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


def _expected_preamble(capture: AmendmentCapture) -> tuple[str, bool]:
    key = (capture.statute_id, capture.amendment_id)
    override = _HISTORICAL_PREAMBLE_OVERRIDES.get(key)
    if override is None:
        return capture.preamble_raw, False
    return override, True


def _case_sort_key(case: GoldCase) -> tuple[str, int, int, str]:
    """Sort by stable source ids, not capture/HTML row ordinal."""

    parts = case.amendment_id.split("/", 1)
    if len(parts) == 2:
        try:
            return (case.statute_id, int(parts[0]), int(parts[1]), case.amendment_id)
        except ValueError:
            pass
    return (case.statute_id, 2**31 - 1, 2**31 - 1, case.amendment_id)


def _capture_cases(db_path: Path) -> tuple[tuple[AmendmentCapture, ...], BatchAvailability]:
    """Load the complete capture population once without creating a missing DB."""

    if not db_path.exists():
        return (), BatchAvailability(
            status="typed_unavailable",
            capture_db="typed_unavailable",
            capture_detail=(
                f"capture database is absent: {db_path}; "
                "run the labelled pipeline capture bench before parity"
            ),
            source_store="not_attempted",
            source_detail="capture population was unavailable",
        )

    try:
        store = CaptureStore(str(db_path), clock=boundary_live_utc_clock())
        captures = [
            capture
            for statute_id in store.statutes()
            for capture in store.load(statute_id)
        ]
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        return (), BatchAvailability(
            status="infrastructure_error",
            capture_db="infrastructure_error",
            capture_detail=(
                "capture population could not be loaded; "
                f"rule_id=fi_pipeline_gold_batch.capture_load; "
                f"{type(exc).__name__}: {_short(exc)}"
            ),
            source_store="not_attempted",
            source_detail="capture population failed before source access",
        )

    captures.sort(key=lambda capture: _case_sort_key(
        GoldCase(capture.statute_id, capture.amendment_id)
    ))
    if not captures:
        return (), BatchAvailability(
            status="typed_unavailable",
            capture_db="typed_unavailable",
            capture_detail=(
                f"capture database contains no rows: {db_path}; "
                "empty is not a measured corpus population"
            ),
            source_store="not_attempted",
            source_detail="capture population was empty",
        )
    return tuple(captures), BatchAvailability(
        status="available",
        capture_db="available",
        capture_detail=f"loaded {len(captures)} capture rows from {db_path}",
        source_store="not_attempted",
        source_detail="source store is opened by the caller",
    )


def _select_captures(
    captures: Sequence[AmendmentCapture],
    *,
    limit: int | None,
    case_id: str | None,
) -> tuple[tuple[AmendmentCapture, ...], BatchPopulation]:
    if limit is not None and limit <= 0:
        raise GoldBatchDiagnostic(
            f"--limit must be positive; got {limit}; "
            "rule_id=fi_pipeline_gold_batch.selection"
        )
    if limit is not None and case_id is not None:
        raise GoldBatchDiagnostic(
            "--limit and --case-id are mutually exclusive; "
            "rule_id=fi_pipeline_gold_batch.selection"
        )

    case_by_id = {
        f"{capture.statute_id}/{capture.amendment_id}": capture
        for capture in captures
    }
    all_ids = tuple(case_by_id)
    if case_id is not None:
        selected = case_by_id.get(case_id)
        if selected is None:
            raise GoldBatchDiagnostic(
                f"exact case selector did not resolve: {case_id!r}; "
                "rule_id=fi_pipeline_gold_batch.exact_case_selector"
            )
        selected_captures = (selected,)
        mode: SelectionMode = "case_id"
    elif limit is not None:
        selected_captures = tuple(captures[:limit])
        mode = "limit"
    else:
        selected_captures = tuple(captures)
        mode = "all"
    selected_ids = tuple(
        f"{capture.statute_id}/{capture.amendment_id}" for capture in selected_captures
    )
    selected_set = set(selected_ids)
    not_selected = tuple(case for case in all_ids if case not in selected_set)
    return selected_captures, BatchPopulation(
        status="measured",
        total_cases=len(captures),
        case_ids=all_ids,
        selected_case_ids=selected_ids,
        not_selected_case_ids=not_selected,
        selection_mode=mode,
        limit=limit,
        requested_case_id=case_id,
    )


def _capture_ops(capture: AmendmentCapture) -> tuple[tuple[str, str], ...]:
    expected: list[tuple[str, str]] = []
    for index, raw_op in enumerate(capture.peg_ops):
        action = raw_op.get("action")
        target = raw_op.get("target")
        if not isinstance(action, str) or not isinstance(target, str):
            raise ValueError(
                "captured PEG op has non-string action/target at "
                f"index {index}; rule_id=fi_pipeline_gold_batch.capture_shape"
            )
        expected.append((action, target))
    return tuple(expected)


def _whole_section_repeal_labels(capture: AmendmentCapture) -> frozenset[str]:
    if capture.extraction_path != "grammar":
        return frozenset()
    labels: set[str] = set()
    for index, raw_op in enumerate(capture.peg_ops):
        action = raw_op.get("action")
        target = raw_op.get("target")
        if not isinstance(action, str) or not isinstance(target, str):
            raise ValueError(
                "captured PEG op has non-string action/target at "
                f"index {index}; rule_id=fi_pipeline_gold_batch.capture_shape"
            )
        if action != "repeal":
            continue
        parts = target.split("/")
        if len(parts) == 1 and parts[0].startswith("section:"):
            labels.add(parts[0].split(":", 1)[1])
    return frozenset(labels)


def _result(
    capture: AmendmentCapture,
    check: CheckName,
    *,
    status: OutcomeStatus,
    reason_code: str,
    detail: str,
    source_available: bool | None,
    source_snippet: str = "",
) -> GoldCaseResult:
    case_id = f"{capture.statute_id}/{capture.amendment_id}"
    return GoldCaseResult(
        case_id=case_id,
        statute_id=capture.statute_id,
        amendment_id=capture.amendment_id,
        check=check,
        witness_id=f"{case_id}::{check}",
        status=status,
        reason_code=reason_code,
        detail=_short(detail),
        source_available=source_available,
        source_snippet=_short(source_snippet),
    )


def _run_check(
    capture: AmendmentCapture,
    check: CheckName,
    source: bytes | None,
    source_error: str | None,
) -> GoldCaseResult:
    """Run one check at its canonical owner, with a named failure boundary."""

    source_available = source is not None
    if check == "johtolause_extraction":
        if source_error is not None:
            return _result(
                capture,
                check,
                status="infrastructure_error",
                reason_code="source_loader_error",
                detail=source_error,
                source_available=None,
            )
        if source is None:
            return _result(
                capture,
                check,
                status="typed_unavailable",
                reason_code="source_missing",
                detail=f"source XML unavailable for {capture.amendment_id}",
                source_available=False,
            )
        actual = get_johtolause(source)
        expected, used_override = _expected_preamble(capture)
        if actual == expected:
            if used_override:
                return _result(
                    capture,
                    check,
                    status="pass",
                    reason_code="historical_capture_override",
                    detail=(
                        "canonical metadata extraction matched the finite "
                        f"historical projection; rule_id={_HISTORICAL_PREAMBLE_OVERRIDE_RULE_ID}"
                    ),
                    source_available=True,
                )
            return _result(
                capture,
                check,
                status="pass",
                reason_code="exact_match",
                detail="canonical metadata extraction matched the capture",
                source_available=True,
            )
        return _result(
            capture,
            check,
            status="failure",
            reason_code="captured_value_mismatch",
            detail=f"got={actual!r}; expected={expected!r}",
            source_available=True,
            source_snippet=actual or expected,
        )

    if check == "peg_ops_count_and_actions":
        if capture.extraction_path != "grammar":
            return _result(
                capture,
                check,
                status="typed_unavailable",
                reason_code="not_applicable",
                detail=(
                    "capture used a non-grammar extraction path; PEG grammar "
                    "parity check is not applicable"
                ),
                source_available=source_available,
            )
        expected = _capture_ops(capture)
        actual = tuple(
            (operation.action.value, str(operation.target))
            for operation in extract_legal_ops(capture.preamble_normalized)
        )
        if actual == expected:
            return _result(
                capture,
                check,
                status="pass",
                reason_code="exact_match",
                detail="canonical PEG extraction matched action/target pairs",
                source_available=source_available,
            )
        return _result(
            capture,
            check,
            status="failure",
            reason_code="captured_value_mismatch",
            detail=f"got={actual!r}; expected={expected!r}",
            source_available=source_available,
            source_snippet=capture.preamble_normalized,
        )

    if check == "citation_match":
        actual_citation = _johtolause_references_parent(
            capture.preamble_raw, capture.statute_id
        )
        if actual_citation == capture.citation_match:
            return _result(
                capture,
                check,
                status="pass",
                reason_code="exact_match",
                detail="canonical citation routing matched the capture",
                source_available=source_available,
            )
        return _result(
            capture,
            check,
            status="failure",
            reason_code="captured_value_mismatch",
            detail=(
                f"got={actual_citation!r}; expected={capture.citation_match!r}"
            ),
            source_available=source_available,
            source_snippet=capture.preamble_raw,
        )

    labels = _whole_section_repeal_labels(capture)
    if not labels:
        return _result(
            capture,
            check,
            status="typed_unavailable",
            reason_code="not_applicable",
            detail="capture has no grammar whole-section repeal operation",
            source_available=source_available,
        )
    refs = _extract_kumotaan_section_refs(capture.preamble_raw)
    if not refs or set(refs) & labels:
        return _result(
            capture,
            check,
            status="pass",
            reason_code="conservative_overlap_or_empty",
            detail="kumotaan references are empty or overlap a captured repeal",
            source_available=source_available,
        )
    return _result(
        capture,
        check,
        status="failure",
        reason_code="no_repeal_overlap",
        detail=f"refs={refs!r}; captured_repeal_labels={sorted(labels)!r}",
        source_available=source_available,
        source_snippet=capture.preamble_raw,
    )


def _run_capture(
    capture: AmendmentCapture,
    *,
    source_loader: SourceLoader | None,
) -> tuple[GoldCaseResult, ...]:
    source: bytes | None = None
    source_error: str | None = None
    if source_loader is not None:
        try:
            source = source_loader(capture.amendment_id)
        except Exception as exc:  # named case-boundary: preserve infrastructure rows
            failure = GoldBatchBoundaryFailure(
                "fi_pipeline_gold_batch.source_loader", exc
            )
            source_error = (
                "source loader failed; rule_id=fi_pipeline_gold_batch.source_loader; "
                f"{failure.detail}"
            )
    results: list[GoldCaseResult] = []
    for check_name in CHECK_NAMES:
        check = check_name  # the tuple is the single check-family declaration
        try:
            results.append(_run_check(capture, check, source, source_error))
        except Exception as exc:  # named case-check boundary; no silent fallback
            failure = GoldBatchBoundaryFailure(
                "fi_pipeline_gold_batch.case_check", exc
            )
            results.append(
                _result(
                    capture,
                    check,
                    status="infrastructure_error",
                    reason_code="case_check_boundary",
                    detail=(
                        "canonical check raised at the batch boundary; "
                        f"rule_id=fi_pipeline_gold_batch.case_check; "
                        f"{failure.detail}"
                    ),
                    source_available=(None if source_error is not None else source is not None),
                    source_snippet=capture.preamble_raw,
                )
            )
    return tuple(results)


def run_batch(
    db_path: Path = DEFAULT_CAPTURE_DB,
    *,
    source_loader: SourceLoader | None = None,
    limit: int | None = None,
    case_id: str | None = None,
    source_store_status: AvailabilityStatus = "available",
    source_store_detail: str = "source loader supplied by caller",
) -> GoldBatchReport:
    """Run the bounded capture account and return all receipts/results."""

    captures, availability = _capture_cases(db_path)
    if availability.status != "available":
        return GoldBatchReport(
            availability=availability,
            population=BatchPopulation(
                status="typed_unavailable",
                total_cases=0,
                case_ids=(),
                selected_case_ids=(),
                not_selected_case_ids=(),
                selection_mode=("case_id" if case_id is not None else "limit" if limit is not None else "all"),
                limit=limit,
                requested_case_id=case_id,
            ),
            results=(),
        )

    selected, population = _select_captures(captures, limit=limit, case_id=case_id)
    overall_status: AvailabilityStatus = availability.status
    if source_store_status != "available":
        overall_status = source_store_status
    report_availability = BatchAvailability(
        status=overall_status,
        capture_db=availability.capture_db,
        capture_detail=availability.capture_detail,
        source_store=source_store_status,
        source_detail=source_store_detail,
    )
    results = tuple(
        result
        for capture in selected
        for result in _run_capture(capture, source_loader=source_loader)
    )
    return GoldBatchReport(
        availability=report_availability,
        population=population,
        results=results,
    )


def write_jsonl(report: GoldBatchReport, stream: TextIO) -> None:
    """Write a complete report; summary accounts for intentionally unselected ids."""

    for row in report.jsonl_rows():
        stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _default_source_access() -> tuple[SourceLoader | None, AvailabilityStatus, str, CorpusStore | None]:
    try:
        store = get_corpus_store(readonly=True)
    except Exception as exc:  # named availability boundary for the corpus store
        failure = GoldBatchBoundaryFailure(
            "fi_pipeline_gold_batch.source_store", exc
        )
        return (
            None,
            "typed_unavailable",
            (
                "source corpus could not be opened; "
                f"rule_id=fi_pipeline_gold_batch.source_store; "
                f"{failure.detail}"
            ),
            None,
        )
    return store.read_source, "available", "source corpus opened read-only", store


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_CAPTURE_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, help="bound execution while accounting for all ids")
    selection.add_argument("--case-id", help="rerun exactly one statute/amendment id")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    source_loader, source_status, source_detail, source_store = _default_source_access()
    try:
        report = run_batch(
            args.db,
            source_loader=source_loader,
            limit=args.limit,
            case_id=args.case_id,
            source_store_status=source_status,
            source_store_detail=source_detail,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as output:
            write_jsonl(report, output)
    except GoldBatchDiagnostic as exc:
        print(f"error: {exc}")
        return 2
    finally:
        if source_store is not None:
            source_store.close()
    print(
        f"wrote {len(report.results)} result rows for "
        f"{len(report.population.selected_case_ids)} selected cases to {args.out}"
    )
    return 1 if any(
        report.status_counts[status] for status in ("failure", "infrastructure_error")
    ) else 0


if __name__ == "__main__":  # pragma: no cover - exercised by CLI smoke tests
    raise SystemExit(main())
