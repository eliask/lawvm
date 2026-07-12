"""The HE-PAYLOAD claim family's Disposition derivation (the first adopting family).

Two contracts:
  1. :func:`lawvm.tools.fi_he_ir_compare.payload_disposition` maps each existing payload STATUS
     to the correct typed :class:`Disposition` (closed + total), with the declared
     ``equivalence_id`` (reference-equivalent-under-the-shared-parser + inert prose folds).
  2. :func:`lawvm.tools.fi_he_ir_corpus.payload_disposition_census` REPRODUCES the payload
     status counts exactly (a read-only 1:1 re-projection), and is ADDITIVE — the default corpus
     wire output (JSON + text) is byte-identical; the census appears only under the opt-in flag.

Hermetic — no farchive, no geom, no vision.
"""
from __future__ import annotations

from typing import cast

from lawvm.core.source_document.disposition import (
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
)
from lawvm.tools.fi_he_ir_compare import (
    FI_HE_PAYLOAD_EQUIVALENCE_ID,
    FI_HE_PAYLOAD_STRATUM,
    FOLD_SET_FINGERPRINT,
    PARSER_ID,
    HECompareResult,
    OpDivergence,
    _PDF_PAYLOAD_CORROBORATED,
    _PDF_PAYLOAD_MISMATCH,
    _PDF_PAYLOAD_WITNESS_DISAGREEMENT,
    payload_disposition,
)
from lawvm.tools.fi_he_ir_corpus import (
    _row_from_result,
    aggregate_rows,
    payload_disposition_census,
    payload_status_counts,
    report_to_json,
    render_report,
)


# --------------------------------------------------------------------------- #
# 1. The per-status mapping.                                                    #
# --------------------------------------------------------------------------- #


class TestPayloadDispositionMapping:
    def test_exact_is_reference_exact(self) -> None:
        d = payload_disposition("exact", reference_id="fi/2020/1/§3")
        assert isinstance(d, ReferenceExact)
        assert d.reference_id == "fi/2020/1/§3"
        assert d.equivalence_id == FI_HE_PAYLOAD_EQUIVALENCE_ID

    def test_equivalence_id_carries_both_qualifiers(self) -> None:
        # The declared vocabulary: reference-equivalent-UNDER-the-shared-parser (a caveat, not
        # operation-correctness) AND modulo the inert prose fold set.
        assert FI_HE_PAYLOAD_EQUIVALENCE_ID == (
            f"reference_equivalent_under_parser:{PARSER_ID}"
            f"+prose_inert:{FOLD_SET_FINGERPRINT}"
        )
        assert "he_branch_parser" in PARSER_ID

    def test_fold_fingerprint_is_stable_and_short(self) -> None:
        assert isinstance(FOLD_SET_FINGERPRINT, str)
        assert len(FOLD_SET_FINGERPRINT) == 16
        # Re-keys off the DECLARED fold set (a hash of EncodingFold member values).
        import hashlib

        from lawvm.finland.op_equivalence import EncodingFold

        joined = "|".join(sorted(f.value for f in EncodingFold))
        assert FOLD_SET_FINGERPRINT == hashlib.sha256(joined.encode()).hexdigest()[:16]

    def test_corroborated_status_is_unresolved_pending_calibration(self) -> None:
        # A settled pixel-pair candidate, but with NO calibrated risk bound yet the mission
        # forbids an uncalibrated ``Corroborated`` (cold-start rule): it is Unresolved, carrying
        # the pattern+stratum a Tier-2 bound must be measured over.
        d = payload_disposition(_PDF_PAYLOAD_CORROBORATED)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.CALIBRATION_INSUFFICIENT
        assert d.required_action == f"calibrate:independent_pixel_pair@{FI_HE_PAYLOAD_STRATUM}"

    def test_mismatch_is_unresolved_content_difference(self) -> None:
        d = payload_disposition(_PDF_PAYLOAD_MISMATCH)
        assert d == Unresolved(reason=UnresolvedReason.CONTENT_DIFFERENCE)

    def test_witness_disagreement(self) -> None:
        d = payload_disposition(_PDF_PAYLOAD_WITNESS_DISAGREEMENT)
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.WITNESS_DISAGREEMENT

    def test_source_semantic_split(self) -> None:
        d = payload_disposition("source_semantic_split")
        assert isinstance(d, Unresolved)
        assert d.reason is UnresolvedReason.SOURCE_SEMANTIC_SPLIT
        assert d.required_action == "vision_reread"

    def test_unknown_status_raises(self) -> None:
        import pytest

        with pytest.raises(ValueError):
            payload_disposition("not_a_payload_status")


# --------------------------------------------------------------------------- #
# 2. The census reproduces the status counts EXACTLY.                          #
# --------------------------------------------------------------------------- #


def _div(kind: str, ref: str) -> OpDivergence:
    return OpDivergence(kind, ref, None, None, "detail")


def _compared(he_id: str, *, payload_compared: int, divs=()) -> HECompareResult:
    return HECompareResult(
        he_id=he_id,
        branch_id="fi/he/2020/1",
        compare_status="compared",
        divergences=tuple(divs),
        xml_op_count=5,
        pdf_op_count=5,
        payload_compared=payload_compared,
    )


def _typed(he_id: str, status: str) -> HECompareResult:
    return HECompareResult(he_id, "fi/he/2020/1", status, (), 0, 0, "detail")


def _corpus_rows():
    # HE A: 3 ops compared, 1 payload_mismatch → 2 exact + 1 content_difference.
    a = _compared(
        "HE 1/2020 vp",
        payload_compared=3,
        divs=(_div(_PDF_PAYLOAD_MISMATCH, "a/1"),),
    )
    # HE B: 2 ops compared, 1 corroborated + 1 witness_disagreement → 0 exact.
    b = _compared(
        "HE 2/2020 vp",
        payload_compared=2,
        divs=(
            _div(_PDF_PAYLOAD_CORROBORATED, "b/1"),
            _div(_PDF_PAYLOAD_WITNESS_DISAGREEMENT, "b/2"),
        ),
    )
    # HE C: a scan+hidden-OCR sandwich (payload unreadable) — one HE-level Unresolved.
    c = _typed("HE 3/2020 vp", "source_semantic_split")
    # HE D: a benign non-compared stratum contributes NO payload claim.
    d = _typed("HE 4/2020 vp", "new_statute_only")
    return [_row_from_result(r) for r in (a, b, c, d)]


class TestCensusReproducesStatusCounts:
    def test_status_counts(self) -> None:
        counts = payload_status_counts(_corpus_rows())
        assert counts["exact"] == 2
        assert counts["payload_mismatch"] == 1
        assert counts["payload_corroborated"] == 1
        assert counts["payload_witness_disagreement"] == 1
        assert counts["source_semantic_split"] == 1

    def test_census_reproduces_each_status_count(self) -> None:
        rows = _corpus_rows()
        census = payload_disposition_census(rows)
        status = payload_status_counts(rows)
        # 1:1 re-projection: ReferenceExact == exact, Unresolved{split} == the split HEs, etc.
        assert census["reference_exact"] == status["exact"] == 2
        # payload_corroborated is a settled candidate with no calibrated bound → cold-start
        # Unresolved(calibration_insufficient), NEVER an uncalibrated ``corroborated`` headline.
        assert (
            census["unresolved:calibration_insufficient"]
            == status["payload_corroborated"]
            == 1
        )
        assert census.get("corroborated", 0) == 0
        assert census["unresolved:content_difference"] == status["payload_mismatch"] == 1
        assert (
            census["unresolved:witness_disagreement"]
            == status["payload_witness_disagreement"]
            == 1
        )
        assert (
            census["unresolved:source_semantic_split"]
            == status["source_semantic_split"]
            == 1
        )

    def test_census_conserves_total(self) -> None:
        rows = _corpus_rows()
        assert sum(payload_disposition_census(rows).values()) == sum(
            payload_status_counts(rows).values()
        )

    def test_aggregate_report_carries_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert report.payload_disposition_census["reference_exact"] == 2
        assert report.payload_disposition_census["unresolved:source_semantic_split"] == 1


# --------------------------------------------------------------------------- #
# 3. Additive: the census is emitted ONLY under the opt-in flag.               #
# --------------------------------------------------------------------------- #


class TestAdditiveEmission:
    def test_json_default_omits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert "payload_disposition_census" not in report_to_json(report)

    def test_json_flag_emits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        out = report_to_json(report, include_disposition_census=True)
        census = cast("dict[str, int]", out["payload_disposition_census"])
        assert census["reference_exact"] == 2

    def test_json_default_is_a_subset_of_flagged(self) -> None:
        report = aggregate_rows(_corpus_rows())
        default = report_to_json(report)
        flagged = report_to_json(report, include_disposition_census=True)
        # The ONLY difference is the additive census key — every pre-existing field is unchanged.
        assert set(flagged) - set(default) == {"payload_disposition_census"}
        for k in default:
            assert flagged[k] == default[k]

    def test_text_render_default_omits_census(self) -> None:
        report = aggregate_rows(_corpus_rows())
        assert "DISPOSITION CENSUS" not in render_report(report)
        assert "DISPOSITION CENSUS" in render_report(
            report, include_disposition_census=True
        )
