"""Positive-law target prose and converter href that name different units.

Prose is the enacted target and stays the address.  A contradicting href is
not silent: the resolution has its own status, the operation carries the rule
id, and the report retains the finding as evidence.  An href that only stops
above or below the prose address is compatible.
"""

from lawvm.core.ir import LegalAddress
from lawvm.us_federal.amendatory import (
    PROSE_HREF_DISAGREEMENT_RULE_ID,
    RULE_REDESIGNATE_RANGE_THOUGH,
    lower_plaw_amendatory,
)

_NS = "http://schemas.gpo.gov/xml/uslm"


def _plaw(phrase: str, href: str) -> bytes:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        f'<content><ref href="{href}">{phrase}</ref>, '
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>old</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>new</quotedText>”.</content></section>"
    )
    return (
        f'<lawDoc xmlns="{_NS}"><meta><congress>116</congress>'
        "<docNumber>900</docNumber><approvedDate>2020-01-01</approvedDate>"
        f"</meta><main>{body}</main></lawDoc>"
    ).encode()


def test_contradicting_href_is_reported_and_the_prose_target_kept() -> None:
    report = lower_plaw_amendatory(
        _plaw("Section 101 of title 11, United States Code", "/us/usc/t11/s102")
    )
    (op,) = report.operations()
    assert op.target == LegalAddress(path=(("title", "11"), ("section", "101")))
    assert "target_resolution:prose_href_disagree" in op.provenance_tags
    assert PROSE_HREF_DISAGREEMENT_RULE_ID in op.provenance_tags
    (instruction,) = report.instructions
    assert instruction.finding is not None
    assert instruction.finding.rule_id == PROSE_HREF_DISAGREEMENT_RULE_ID
    assert "/us/usc/t11/s102" in instruction.finding.message
    assert [f.rule_id for f in report.findings] == [PROSE_HREF_DISAGREEMENT_RULE_ID]


def test_contradicting_href_below_the_section_is_reported() -> None:
    report = lower_plaw_amendatory(
        _plaw("Section 101(b) of title 11, United States Code", "/us/usc/t11/s101/c")
    )
    (op,) = report.operations()
    assert PROSE_HREF_DISAGREEMENT_RULE_ID in op.provenance_tags


def test_href_that_stops_at_the_section_is_compatible() -> None:
    report = lower_plaw_amendatory(
        _plaw("Section 101(b) of title 11, United States Code", "/us/usc/t11/s101")
    )
    (op,) = report.operations()
    assert op.target == LegalAddress(
        path=(("title", "11"), ("section", "101"), ("subsection", "b"))
    )
    assert "target_resolution:prose" in op.provenance_tags
    assert PROSE_HREF_DISAGREEMENT_RULE_ID not in op.provenance_tags
    assert report.instructions[0].finding is None


def test_agreeing_href_keeps_the_agreement_status() -> None:
    report = lower_plaw_amendatory(
        _plaw("Section 101 of title 11, United States Code", "/us/usc/t11/s101")
    )
    (op,) = report.operations()
    assert "target_resolution:prose_href_agree" in op.provenance_tags
    assert PROSE_HREF_DISAGREEMENT_RULE_ID not in op.provenance_tags


def test_prose_href_disagreement_is_retained_beside_primary_finding() -> None:
    plaw = (
        b'<lawDoc xmlns="http://schemas.gpo.gov/xml/uslm"><meta>'
        b"<congress>116</congress><docNumber>900</docNumber>"
        b"<approvedDate>2020-01-01</approvedDate></meta><main>"
        b'<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        b'<content><ref href="/us/usc/t23/s168">Section 167 of title 23, United '
        b'States Code</ref>, <amendingAction type="amend">is amended</amendingAction> '
        b'by <amendingAction type="redesignate">redesignating</amendingAction> '
        b'subsections <amendingAction type="redesignate">(b) though (e)'
        b'</amendingAction> as subsections <amendingAction type="redesignate">'
        b'(e) through (h)</amendingAction>, respectively; and</content>'
        b"</section></main></lawDoc>"
    )

    report = lower_plaw_amendatory(plaw, statute_id="PL 116-900", proof_title="23")

    (instruction,) = report.instructions
    assert instruction.operation is not None
    operations = (instruction.operation, *instruction.extra_operations)
    assert len(operations) == 4
    for operation in operations:
        assert PROSE_HREF_DISAGREEMENT_RULE_ID in operation.provenance_tags
        assert operation.target.path[:2] == (
            ("title", "23"),
            ("section", "167"),
        )
    assert instruction.finding is not None
    assert instruction.finding.rule_id == RULE_REDESIGNATE_RANGE_THOUGH
    href_findings = [
        finding
        for finding in report.findings
        if finding.rule_id == PROSE_HREF_DISAGREEMENT_RULE_ID
    ]
    assert len(href_findings) == 1
    (href_finding,) = href_findings
    assert href_finding.target_phrase == "Section 167 of title 23, United States Code"
    assert href_finding.target_href == "/us/usc/t23/s168"
    assert href_finding.raw_text
