"""Integration-M1 PRODUCER run on ONE real born-digital HE .

Runs the REAL production pipeline on **HE 1/2023 vp** (luonnonsuojelulaki amendment — a
born-digital HE with a full AKN twin) straight from ``data/fi_government_proposal.farchive``:

  * loads the PDF + XML BYTES from the farchive and FREEZES their sha256 (committed as expected
    constants — a hash is not the bytes, so no real HE text is committed);
  * extracts the PDF reading through the PRODUCTION reader
    (:func:`lawvm.tools.fi_he_ir_compare.he_pdf_reading_text`) and lowers the XML/AKN reference
    independently;
  * proves POISONED-REFERENCE INVARIANCE — removing/corrupting the reference leaves the frozen
    SOURCE occurrence enumeration byte-identical (source enumeration is reference-independent);
  * INDEPENDENTLY re-enumerates the reference population by a SECOND path (a direct lxml section
    count over the XML ``statuteProvisionsWrapper``) and cross-checks the adapter's universe
    covers every declared section — the load-bearing completeness check;
  * runs :func:`assess_he_operations`, emits the canonical-JSON ``lawvm.assessment_bundle/v1``,
    asserts the structural invariants (totality, one terminal disposition per cell, RX shape),
    writes the bundle to a runtime temp path, and prints the disposition-census HEADLINE;
  * FREEZES the expected census counts so drift is caught.

HONESTY : the observed census on this real HE is **R=0 / C=0 / U=3**. C=0 is mandatory
(v1 refuses Corroborated). R=0 is a VALID #25: it proves the integration + an honest census, NOT
a reliance-positive RX (only ≥1 validated RX would claim that). Most cells Unresolved on a first
real HE is EXPECTED and healthy — nothing here is tuned to manufacture an RX. HE 1/2023's single
enacting clause is coordinated multi-verb ("muutetaan … 67 §:n 1 momentti ja 137 §:n 1 momentin
kohta 20 ja lisätään 137 §:n 1 momenttiin uudet kohdat 21–23"); under the task-#40 span segmentation
the independent lowerer now DOES lower it (§67 → replace, §137 → typed ``ambiguous_span_segmentation``
because both the replace and insert spans name it), but every source op here is SUB-SECTION granular
(momentti / kohta), so the whole-section independent op has no clean-section counterpart and all three
matched cells stay ``independent_path_unavailable`` — R=0 is unchanged by #40 (only the ``lowerer_id``
re-keys ``@b1``→``@b2``).

Skipped cleanly when the farchive is absent (fresh-clone CI stays green), like the other
farchive-dependent regression tests.
"""
import json

import pytest
from lawvm.corpus_store import resolve_farchive_path

_HE_ARCHIVE = resolve_farchive_path("fi_government_proposal.farchive", explicit_env="LAWVM_HE_ARCHIVE_DB")[0]
_SKIP = not _HE_ARCHIVE.exists()
_SKIP_REASON = "data/fi_government_proposal.farchive not available"

# --------------------------------------------------------------------------- #
# The frozen fixture identity + the frozen honest census (drift-catching).     #
# --------------------------------------------------------------------------- #

_PDF_LOCATOR = "akn/fi/doc/government-proposal/2023/1/fin@/main.pdf"
_XML_LOCATOR = "akn/fi/doc/government-proposal/2023/1/fin@/main.xml"
_HE_YEAR = 2023
_HE_NUMBER = 1
_HE_ID = "HE 1/2023 vp"

# Frozen sha256 of the exact farchive-resident source bytes (a hash, NOT the bytes — safe to
# commit). A byte change to either input re-keys these and fails the test.
_EXPECTED_PDF_SHA256 = "f2f3f27b9360b5000e10532eb2224c70b0535b5e47645e66d74e6f9292b8b265"
_EXPECTED_XML_SHA256 = "db2195a3c608e9c60209259894955914274be664f7924d0cba4a646623f61af6"

# The toolchain identities recorded in the frozen integration artifact.
_EXPECTED_PARSER_ID = "lawvm.finland.he_branch_parser._parse_one_clause@b1"
_EXPECTED_LOWERER_ID = "lawvm.finland.he_independent_lowering.akn_structural@b3"
_EXPECTED_EQUIVALENCE_DIGEST = (
    "strict_byte_identity:e3b0c44298fc1c14:"
    "lawvm.finland.he_independent_lowering.akn_structural@b3"
)

# The two independently-declared statute sections HE 1/2023 amends (luonnonsuojelilaki 9/2023
# §§ 67, 137). Re-derived by a SECOND lxml path in the completeness cross-check below.
_EXPECTED_SECTIONS = {"67", "137"}

# The HONEST frozen census on this real HE. Under the task-#39 locus-FAMILY key the three occurrences
# (replace 67/1, replace 137/1, insert 137/1) merge into three matched-pair cells (P=3, so
# N = S + R + E − P = 3 + 3 + 0 − 3 = 3), each SUB-SECTION granular and therefore
# independent_path_unavailable — R=0.
_EXPECTED_N = 3
_EXPECTED_RX = 0
_EXPECTED_SOURCE_OCC = 3
_EXPECTED_REFERENCE_OCC = 3
_EXPECTED_LAWVM_CENSUS = {
    "unresolved:independent_path_unavailable": 3,
}
_EXPECTED_DF_BY_CLASS = {"unresolved": 3}
_EXPECTED_DF_BY_REASON = {"no_verifying_evidence": 3}

pytestmark = [
    pytest.mark.skipif(_SKIP, reason=_SKIP_REASON),
    pytest.mark.slow,
]


# --------------------------------------------------------------------------- #
# Shared per-module fixtures — one real production run, reused across tests.   #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def _raw_inputs() -> tuple[bytes, bytes, str]:
    """The real PDF + XML bytes and the PRODUCTION-reader reading text (read at RUNTIME)."""
    from farchive import Farchive

    from lawvm.tools.fi_he_ir_compare import he_pdf_reading_text

    fa = Farchive(str(_HE_ARCHIVE))
    try:
        pdf_bytes = fa.get(_PDF_LOCATOR)
        xml_bytes = fa.get(_XML_LOCATOR)
    finally:
        fa.close()
    assert pdf_bytes, f"HE 1/2023 main.pdf missing from farchive: {_PDF_LOCATOR}"
    assert xml_bytes, f"HE 1/2023 main.xml missing from farchive: {_XML_LOCATOR}"
    reading_text = he_pdf_reading_text(str(_HE_ARCHIVE), _PDF_LOCATOR)
    return pdf_bytes, xml_bytes, reading_text


@pytest.fixture(scope="module")
def _run():
    """One full production assessment + its frozen integration identity."""
    from lawvm.tools.fi_he_assessment_bundle import run_from_farchive

    report, identity = run_from_farchive(
        farchive_path=str(_HE_ARCHIVE),
        pdf_locator=_PDF_LOCATOR,
        xml_locator=_XML_LOCATOR,
        he_year=_HE_YEAR,
        he_number=_HE_NUMBER,
        he_id=_HE_ID,
    )
    return report, identity


# --------------------------------------------------------------------------- #
# 1. Fixture presence + born-digital + frozen source hashes.                   #
# --------------------------------------------------------------------------- #


def test_fixture_is_present_born_digital_and_hash_frozen(_raw_inputs) -> None:
    import hashlib

    pdf_bytes, xml_bytes, reading_text = _raw_inputs
    # Frozen source hashes — a byte change fails here .
    assert hashlib.sha256(pdf_bytes).hexdigest() == _EXPECTED_PDF_SHA256
    assert hashlib.sha256(xml_bytes).hexdigest() == _EXPECTED_XML_SHA256
    # Born-digital: the native pdfium TEXT LAYER is dense (no scanned/geom fallback, no garble).
    nonspace = len("".join(reading_text.split()))
    assert nonspace > 400, f"expected a dense born-digital text layer; got {nonspace} non-space chars"


# --------------------------------------------------------------------------- #
# 2. The production census HEADLINE + frozen expected counts (honest, drift).  #
# --------------------------------------------------------------------------- #


def test_production_census_headline_is_frozen_and_honest(_run, capsys) -> None:
    from lawvm.core.source_document.disposition import ReferenceExact, Unresolved

    report, _identity = _run
    n = report.unit_count
    r = report.reference_exact_count
    bundle = json.loads(report.canonical_json())
    by_class = bundle["disposition_census"]["by_class"]
    by_reason = bundle["disposition_census"]["by_reason"]
    unresolved = by_class.get("unresolved", 0)

    # The HEADLINE (printed for the integrator / operator).
    print(
        f"REFERENCE_EXACT: {r} / CORROBORATED: 0 / UNRESOLVED: {unresolved} "
        f"(R+0+U = {r + 0 + unresolved} = N={n})"
    )
    print(f"  lawvm-native census: {report.lawvm_census}")
    print(f"  projected by_reason: {by_reason}")

    # Frozen honest census — drift is caught.
    assert n == _EXPECTED_N
    assert r == _EXPECTED_RX
    assert report.lawvm_census == _EXPECTED_LAWVM_CENSUS
    assert by_class == _EXPECTED_DF_BY_CLASS
    assert by_reason == _EXPECTED_DF_BY_REASON
    # C=0 is MANDATORY: v1 refuses Corroborated — no cell may carry it. lawvm has NO local
    # Corroborated type : every local unit is a ReferenceExact or Unresolved, which
    
    assert "corroborated" not in by_class
    assert all(
        isinstance(u.disposition, (ReferenceExact, Unresolved)) for u in report.account.units
    )
    # R + C(0) + U == N (the headline arithmetic is exact and total).
    assert r + 0 + unresolved == n


# --------------------------------------------------------------------------- #
# 3. Totality: every (unit,dimension) has exactly ONE terminal disposition.    #
# --------------------------------------------------------------------------- #


def test_universe_is_total_one_terminal_disposition_per_cell(_run) -> None:
    from lawvm.core.source_document.disposition import census_key
    from lawvm.finland.assessment_bundle_wire import structural_check

    report, _identity = _run
    bundle = report.bundle
    structural_check(bundle)

    # exactly one disposition per unit; census sums to the unit count.
    unit_ids = [u.unit_id for u in report.account.units]
    assert len(unit_ids) == len(set(unit_ids)), "a unit appears twice — not one terminal cell"
    assert sum(report.lawvm_census.values()) == report.unit_count

    # every ledger cell is in the universe, and the ledger is total over the universe.
    universe = {row["unit"] for row in bundle["unit_universe"]}
    ledger_units = [row["unit"] for row in bundle["disposition_ledger"]]
    assert set(ledger_units) == universe
    assert len(ledger_units) == len(universe) == report.unit_count

    # declared census == re-derived census (no fabrication).
    rederived: dict[str, int] = {}
    for u in report.account.units:
        rederived[census_key(u.disposition)] = rederived.get(census_key(u.disposition), 0) + 1
    assert rederived == report.lawvm_census
    assert sum(bundle["disposition_census"]["by_class"].values()) == report.unit_count


# --------------------------------------------------------------------------- #
# 4. Any emitted reference_exact obeys the reliance-grade wire shape.          #
# --------------------------------------------------------------------------- #


def test_reference_exact_cells_are_reliance_grade_or_absent(_run) -> None:
    from lawvm.finland.assessment_bundle_wire import STRICT_EQUIVALENCE_SPEC_REF

    report, _identity = _run
    bundle = report.bundle
    ledger = {row["unit"]: row for row in bundle["disposition_ledger"]}
    rx_cells = [row for row in bundle["disposition_ledger"] if row["disposition"]["variant"] == "reference_exact"]

    # This real HE yields NO reference_exact (honest R=0). Assert the wire agrees.
    assert len(rx_cells) == _EXPECTED_RX
    assert bundle["candidate_claims"] == []
    assert bundle["reference_claims"] == []
    assert bundle["comparison_evidence"] == []
    
    # with R=0 it names a single unit with a reference_exact-only basis — necessarily UNSATISFIED
    # (that cell is Unresolved), i.e. a fail-closed non-sealable view, NOT a silently-absent one.
    view = bundle["view_requirements"]
    assert len(view) == 1
    assert all(v["accepted_bases"] == ["reference_exact"] for v in view)
    named = view[0]["unit"]
    assert ledger[named]["disposition"]["variant"] == "unresolved", (
        "R=0 view must name an UNRESOLVED cell (fail-closed, non-sealable)"
    )

    # GENERAL invariant (runs regardless of R): if an RX were emitted it MUST carry disjoint
    # lineage + both-equal claim values + the strict spec + an empty fired receipt.
    sigs = {s["signature_ref"]: {c["value"] for c in s["components"]} for s in bundle["dependency_signatures"]}
    cand_claims = {c["unit"]: c for c in bundle["candidate_claims"]}
    ref_claims = {c["unit"]: c for c in bundle["reference_claims"]}
    evidence = {e["evidence_ref"]: e for e in bundle["comparison_evidence"]}
    for row in rx_cells:
        d = row["disposition"]
        assert d["equivalence_spec_ref"] == STRICT_EQUIVALENCE_SPEC_REF
        cand = sigs[d["candidate_dependency_signature_ref"]]
        ref = sigs[d["reference_dependency_signature_ref"]]
        assert cand and ref and not (cand & ref), "RX lineages must be non-empty + disjoint"
        assert cand_claims[row["unit"]]["value"] == ref_claims[row["unit"]]["value"]
        (ev_ref,) = d["comparison_evidence_refs"]
        assert evidence[ev_ref]["fired_difference_classes"] == []
        _ = ledger  # ledger totality already covered above


# --------------------------------------------------------------------------- #
# 5. POISONED-REFERENCE INVARIANCE of the frozen source enumeration.           #
# --------------------------------------------------------------------------- #


def test_poisoned_reference_leaves_source_enumeration_invariant(_raw_inputs) -> None:
    from lawvm.finland.he_disposition_adapter import HEAssessmentInputs, assess_he_operations

    _pdf, xml_bytes, reading_text = _raw_inputs

    def _source_receipt(reference_bytes: bytes) -> dict:
        report = assess_he_operations(
            HEAssessmentInputs(
                xml_bytes=reference_bytes,
                reading_text=reading_text,
                he_year=_HE_YEAR,
                he_number=_HE_NUMBER,
                he_id=_HE_ID,
                source_package_refs=("xml:x", "pdf:p"),
            )
        )
        bundle = json.loads(report.canonical_json())
        return next(r for r in bundle["universe_enumeration_receipts"] if r["side"] == "source")

    intact = _source_receipt(xml_bytes)
    removed = _source_receipt(b"")  # reference REMOVED
    corrupted = _source_receipt(b"<garbage not xml")  # reference CORRUPTED

    # The SOURCE occurrence population is enumerated with NO input from the reference: poisoning
    # (removing / corrupting) the reference must leave it byte-identical.
    assert intact == removed
    assert intact == corrupted
    assert intact["occurrence_count"] == _EXPECTED_SOURCE_OCC


# --------------------------------------------------------------------------- #
# 6. INDEPENDENT re-enumeration completeness cross-check.                      #
# --------------------------------------------------------------------------- #


def test_independent_reenumeration_matches_adapter_universe(_raw_inputs) -> None:
    from lxml import etree

    from lawvm.finland.he_disposition_adapter import (
        lower_reference_occurrences,
        lower_source_occurrences,
    )
    from lawvm.tools.fi_he_ir_compare import _section_label_of

    _pdf, xml_bytes, reading_text = _raw_inputs

    # SECOND, independent enumeration path for the reference: a direct lxml walk of the XML's
    # declared amended sections (the ``statuteProvisionsWrapper`` <section> eIds), NOT the
    # adapter's parse_he_branch flatten. If the adapter silently dropped a section this diverges.
    root = etree.fromstring(xml_bytes)
    ns = {"a": "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"}
    lxml_sections = {
        (s.get("eId") or "").rsplit("_", 1)[-1]
        for s in root.findall(
            './/a:hcontainer[@name="statuteProvisionsWrapper"]//a:section', ns
        )
    }
    assert lxml_sections == _EXPECTED_SECTIONS, "independent lxml section count drifted"

    # The adapter's REFERENCE occurrence population, re-enumerated, must COVER every section the
    # independent path found (completeness) and match the frozen expected occurrence count.
    ref_occ, branch_id = lower_reference_occurrences(
        xml_bytes, he_year=_HE_YEAR, he_number=_HE_NUMBER, he_id=_HE_ID
    )
    ref_sections = {_section_label_of(o.raw_ref) for o in ref_occ}
    assert ref_sections == lxml_sections, "adapter reference universe misses a declared section"
    assert len(ref_occ) == _EXPECTED_REFERENCE_OCC

    # The SOURCE population, re-enumerated, covers the same declared sections (frozen count).
    src_occ = lower_source_occurrences(reading_text, _HE_ID, branch_id)
    src_sections = {_section_label_of(o.raw_ref) for o in src_occ}
    assert src_sections == _EXPECTED_SECTIONS
    assert len(src_occ) == _EXPECTED_SOURCE_OCC


# --------------------------------------------------------------------------- #
# 7. Frozen toolchain identities recorded in the integration artifact.         #
# --------------------------------------------------------------------------- #


def test_frozen_toolchain_identities_are_recorded(_run) -> None:
    from lawvm.finland.he_disposition_adapter import PRODUCER_ID

    _report, identity = _run
    assert identity.pdf_locator == _PDF_LOCATOR
    assert identity.xml_locator == _XML_LOCATOR
    assert identity.pdf_sha256 == _EXPECTED_PDF_SHA256
    assert identity.xml_sha256 == _EXPECTED_XML_SHA256
    assert identity.parser_id == _EXPECTED_PARSER_ID
    assert identity.lowerer_id == _EXPECTED_LOWERER_ID
    assert identity.equivalence_impl_digest == _EXPECTED_EQUIVALENCE_DIGEST
    assert identity.producer_id == PRODUCER_ID
    # code_revision is captured at runtime (a 40-hex sha in a git checkout, else empty).
    assert identity.code_revision == "" or len(identity.code_revision) == 40


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #


def test_reemit_bundle_to_caller_path_is_identical(_run, tmp_path) -> None:
    from lawvm.finland.assessment_bundle_wire import canonical_json, structural_check
    from lawvm.tools.fi_he_assessment_bundle import run_from_farchive

    report, _identity = _run
    out = tmp_path / "he_1_2023_assessment_bundle.json"

    # The integrator's re-emit call: same farchive bytes → same bundle, written to --out.
    reemit_report, reemit_identity = run_from_farchive(
        farchive_path=str(_HE_ARCHIVE),
        pdf_locator=_PDF_LOCATOR,
        xml_locator=_XML_LOCATOR,
        he_year=_HE_YEAR,
        he_number=_HE_NUMBER,
        he_id=_HE_ID,
        out_path=out,
    )
    assert out.exists(), "run_from_farchive did not write the bundle to --out"
    on_disk = out.read_text(encoding="utf-8")

    # The re-emitted file is byte-identical to the canonical bundle (deterministic, reproducible).
    assert on_disk == reemit_report.canonical_json()
    assert on_disk == canonical_json(report.bundle)
    assert reemit_identity.pdf_sha256 == _EXPECTED_PDF_SHA256

    # The re-loaded bundle still passes the structural conformance gate.
    structural_check(json.loads(on_disk))
