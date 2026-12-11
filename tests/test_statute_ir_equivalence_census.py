"""Sequence-A UNIVERSAL STATUTE IR-equivalence disposition census over a FROZEN slice (task #48).

The statute analogue of ``tests/test_seqA_he_op_census.py``: a reproducible, anti-benchmaxxing census
that formalizes "verified disposition with an honestly-typed tail" for an INDEPENDENT statute PDF↔XML
SECTION equivalence lane. The two lanes are engine-disjoint by construction — the SOURCE is the pdfium
text-layer spine reading (:mod:`lawvm.finland.statute_pdf_source_lowering`), the REFERENCE is the
lxml/libxml2 XML reading (:func:`lawvm.finland.xml_ir.fi_xml_to_ir_node`) — so a REFERENCE_EXACT rests
on two disjoint reading engines, NEVER a shared XML↔XML parser (which is what the ~93.1% statute
IR-equivalence campaign measures, and what #18 demoted).

It ranges over a PRE-DECLARED, OBJECTIVE slice — every statute for which the farchive holds BOTH an
opendata full-text statute PDF and an ``sd`` original XML (:mod:`lawvm.finland.statute_seqA_slice`) —
and asserts manifest integrity, the assessed-stratum discipline, occurrence conservation
(N == S + R + E − P), and the FROZEN census (headline = R / C=0 / U by reason, never a %).

HONEST SHAPE — a TINY PILOT with RX=0. The available same-document born-digital statute PDF↔XML pairing
in the farchive is ONE statute (1121/2018, 15 sections); the farchive holds statute XML at scale but
almost no full-text statute PDFs. Over that slice the census is **REFERENCE_EXACT = 0 / CORROBORATED = 0
/ UNRESOLVED = 15 (N = 15)**: two independent readings of a prose statute SECTION body do NOT coincide
byte-for-byte under the strict empty-fold relation (the XML carries the section-number token; the pdfium
layer carries reading-order / soft-hyphen artefacts). RX=0 is the HONEST expected outcome — a low R is
not a failure, and nothing was tuned toward the reference to manufacture a match. Growing the slice is
an ACQUISITION task (fetch the opendata full-text statute PDFs at scale), explicit future work.

Skipped cleanly when the farchive is absent (fresh-clone CI stays green); marked slow.
"""
import ast
import inspect
import json
from pathlib import Path

import pytest

from lawvm.finland import statute_ir_equivalence_slice as slice_mod

_FARCHIVE = Path(slice_mod.FARCHIVE_REL)
_SKIP = not _FARCHIVE.exists()
_SKIP_REASON = f"{slice_mod.FARCHIVE_REL} not available"

pytestmark = [
    pytest.mark.skipif(_SKIP, reason=_SKIP_REASON),
    pytest.mark.slow,
]

# --------------------------------------------------------------------------- #
# The FROZEN census (drift-catching). Integers + loci + hashes only.           #
# --------------------------------------------------------------------------- #

_EXPECTED_STATUTE_COUNT = 1
_EXPECTED_N = 15

# Occurrence-conservation inventory: N == S + R + E − P.
_EXPECTED_S_SOURCE_OCC = 15
_EXPECTED_R_REFERENCE_OCC = 15
_EXPECTED_P_MATCHED_PAIR_UNITS = 15
_EXPECTED_E_STANDALONE_SENTINELS = 0

# The reliance-grade WIRE census — RX is a DISCOVERED residual; for this pilot it is 0.
_EXPECTED_WIRE_REFERENCE_EXACT = 0
_EXPECTED_WIRE_BY_CLASS = {"unresolved": 15}
_EXPECTED_WIRE_BY_REASON = {"content_difference": 15}

# The lawvm-native ACCOUNT census.
_EXPECTED_NATIVE_CENSUS = {"unresolved:content_difference": 15}

# The ASSESSED source-stratum distribution — a REPORTED census fact, NOT a pre-filter.
_EXPECTED_BY_STRATUM = {"born_digital": 1}

# The frozen per-statute provenance (loci + source hashes only; no statute text).
_EXPECTED_PDF_SHA256 = "5f3caef02391d8e187946ce9de976fa54532b71c430eeb5edc42db6b5ac9f22a"
_EXPECTED_XML_SHA256 = "d433b5244f52a987fda524b3afa5e80abd65d963d7f2652a992b8ac26d1da19b"
_EXPECTED_NONSPACE = 9165

# The DISCOVERED reliance-grade RX cells. Each cell is a 5-field record — (statute_id, section_locus,
# dimension, pdf_sha256 [SOURCE], xml_sha256 [REFERENCE]); statute sections carry no HE-style locus
# family/structural-address split, so there are 5 fields, not the HE lane's 7. For this pilot the set
# is EMPTY (RX=0) — a low R reported honestly, never a fabricated certification.
_EXPECTED_RX_CELLS: tuple[tuple[str, str, str, str, str], ...] = ()

@pytest.fixture(scope="module")
def _census():
    from lawvm.tools.fi_statute_ir_census import assess_slice

    return assess_slice(str(_FARCHIVE), verify_rx=True)


# --------------------------------------------------------------------------- #
# 1. Manifest integrity: the frozen slice IS the objective criterion's output. #
# --------------------------------------------------------------------------- #


def test_frozen_manifest_is_the_objective_criterion_output() -> None:
    rederived = slice_mod.enumerate_slice_from_farchive(str(_FARCHIVE))
    assert rederived == slice_mod.slice_members()
    assert rederived == slice_mod.SLICE_STATUTES
    assert len(rederived) == _EXPECTED_STATUTE_COUNT
    assert list(rederived) == sorted(rederived)


# --------------------------------------------------------------------------- #
# 2. Born-digital is an ASSESSED STRATUM: classified, NOT filtered.             #
# --------------------------------------------------------------------------- #


def test_born_digital_is_an_assessed_stratum_not_a_filter(_census) -> None:
    assert len(_census.per_statute) == _EXPECTED_STATUTE_COUNT
    assert dict(_census.by_stratum) == _EXPECTED_BY_STRATUM
    assert sum(_census.by_stratum.values()) == _EXPECTED_STATUTE_COUNT
    for s in _census.per_statute:
        assert s.stratum == slice_mod.classify_source_stratum(s.born_digital_nonspace)
        assert s.stratum == slice_mod.STRATUM_BORN_DIGITAL
        assert s.born_digital_nonspace == _EXPECTED_NONSPACE


# --------------------------------------------------------------------------- #
# 3. Occurrence conservation reconciles the denominator: N == S + R + E − P.    #
# --------------------------------------------------------------------------- #


def test_occurrence_conservation_reconciles_the_denominator(_census) -> None:
    c = _census
    assert c.source_occurrences == _EXPECTED_S_SOURCE_OCC
    assert c.reference_occurrences == _EXPECTED_R_REFERENCE_OCC
    assert c.matched_pair_units == _EXPECTED_P_MATCHED_PAIR_UNITS
    assert c.standalone_sentinel_units == _EXPECTED_E_STANDALONE_SENTINELS
    assert (
        c.source_occurrences
        + c.reference_occurrences
        + c.standalone_sentinel_units
        - c.matched_pair_units
        == c.total_units
        == _EXPECTED_N
    )


# --------------------------------------------------------------------------- #
# 4. THE FROZEN CENSUS HEADLINE (honest; drift-catching). C = 0 is mandatory.   #
# --------------------------------------------------------------------------- #


def test_frozen_disposition_census_headline(_census, capsys) -> None:
    from lawvm.tools.fi_statute_ir_census import census_headline

    c = _census
    print(census_headline(c))

    assert c.statute_count == _EXPECTED_STATUTE_COUNT
    assert c.total_units == _EXPECTED_N

    assert c.wire_reference_exact == _EXPECTED_WIRE_REFERENCE_EXACT
    assert dict(c.wire_by_class) == _EXPECTED_WIRE_BY_CLASS
    assert dict(c.wire_by_reason) == _EXPECTED_WIRE_BY_REASON
    assert dict(c.native_census) == _EXPECTED_NATIVE_CENSUS

    # C = 0 is MANDATORY: v1 refuses Corroborated — no census carries it.
    assert "corroborated" not in c.wire_by_class
    assert not any(k.startswith("corroborated") for k in c.native_census)

    # R + C(0) + U == N, and both censuses are TOTAL over the universe.
    u_wire = c.wire_by_class["unresolved"]
    assert c.wire_reference_exact + 0 + u_wire == _EXPECTED_N
    assert sum(c.wire_by_class.values()) == _EXPECTED_N
    assert sum(c.native_census.values()) == _EXPECTED_N
    assert sum(c.wire_by_reason.values()) == u_wire


def test_frozen_per_statute_provenance(_census) -> None:
    (s,) = _census.per_statute
    assert (s.year, s.number) == (2018, 1121)
    assert s.statute_id == "1121/2018"
    assert s.unit_count == _EXPECTED_N
    assert s.reference_exact == 0
    assert s.sentinel_count == 0
    assert s.pdf_sha256 == _EXPECTED_PDF_SHA256
    assert s.xml_sha256 == _EXPECTED_XML_SHA256


# --------------------------------------------------------------------------- #
# 5. RELIANCE-GRADE RX: the discovered set is frozen (empty for this pilot).     #
# --------------------------------------------------------------------------- #


def test_discovered_rx_cells_are_frozen_and_reliance_grade(_census) -> None:
    from lawvm.tools.fi_he_op_census import verify_rx_cell_reliance_grade
    from lawvm.tools.fi_statute_ir_census import assess_slice

    c = _census
    observed = tuple(
        (cell.statute_id, cell.section_locus, cell.dimension, cell.pdf_sha256, cell.xml_sha256)
        for cell in c.rx_cells
    )
    # The DISCOVERED reliance-positives are frozen exactly — EMPTY (RX=0) for this pilot. A low R is
    # reported honestly; nothing was tuned toward the reference to manufacture a match.
    assert observed == _EXPECTED_RX_CELLS
    assert len(observed) == _EXPECTED_WIRE_REFERENCE_EXACT

    # Structural guarantee: were ANY reference_exact cell ever emitted, it would be re-proven
    # reliance-grade (disjoint lineage + byte-identity payload + strict spec + empty fired receipt) by
    # the shared verifier. Re-run and prove EVERY emitted RX row (currently none) is reliance-grade.
    fresh = assess_slice(str(_FARCHIVE), verify_rx=True)
    from lawvm.finland.statute_disposition_adapter import run_from_farchive

    for year, number in fresh.statutes:
        report, _identity = run_from_farchive(
            farchive_path=str(_FARCHIVE),
            pdf_locator=slice_mod.pdf_locator(year, number),
            xml_locator=slice_mod.xml_locator(year, number),
            year=year,
            number=number,
            statute_id=slice_mod.statute_id(year, number),
        )
        bundle = json.loads(report.canonical_json())
        for row in bundle["disposition_ledger"]:
            if row["disposition"]["variant"] == "reference_exact":
                verify_rx_cell_reliance_grade(bundle, row)


# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #


def test_emit_dir_reemits_per_statute_bundles(tmp_path) -> None:
    from lawvm.finland.assessment_bundle_wire import structural_check
    from lawvm.tools.fi_statute_ir_census import assess_slice

    out_dir = tmp_path / "bundles"
    census = assess_slice(str(_FARCHIVE), emit_dir=out_dir, verify_rx=True)
    assert census.statute_count == _EXPECTED_STATUTE_COUNT
    emitted = sorted(p.name for p in out_dir.glob("*.json"))
    assert emitted == ["statute_1121_2018_bundle.json"]
    for p in out_dir.glob("*.json"):
        structural_check(json.loads(p.read_text(encoding="utf-8")))


# --------------------------------------------------------------------------- #
# 7. THE INDEPENDENCE FIREWALL (reliance-critical): the PDF source lowerer must  #
#    NOT import the XML reference lowerer / any lxml XML-parse symbol.           #
# --------------------------------------------------------------------------- #


class TestIndependenceImportFirewall:
    """An AST-level gate: the PDF source lowerer derives sections from the pdfium text-layer spine, so
    importing the XML reference lowerer or lxml — which would collapse the two disjoint lineages into
    one shared-parser lane (a false-certification hazard #18) — must FAIL the build. Mirrors the
    ``he_independent_lowering`` ⟂ ``he_branch_parser`` firewall.
    """

    @staticmethod
    def _imported_names() -> set[str]:
        import lawvm.finland.statute_pdf_source_lowering as mod

        tree = ast.parse(inspect.getsource(mod))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    names.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod_name = node.module or ""
                names.add(mod_name)
                for alias in node.names:
                    names.add(f"{mod_name}.{alias.name}")
        return names

    def test_never_imports_xml_reference_lowerer_or_lxml(self) -> None:
        forbidden_substrings = ("xml_statute", "xml_ir", "lxml", "fi_xml_to_ir_node")
        imported = self._imported_names()
        offenders = {
            n for n in imported if any(sub in n for sub in forbidden_substrings)
        }
        assert not offenders, (
            "INDEPENDENCE FIREWALL BREACH: the PDF source lowerer imported an XML/lxml reference "
            f"symbol {offenders} — that collapses the two disjoint lineages into one."
        )
