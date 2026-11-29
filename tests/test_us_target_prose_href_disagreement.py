"""Positive-law target prose and converter href that name different units.

Prose is the enacted target and stays the address.  A contradicting href is
not silent: the resolution has its own status, the operation carries the rule
id, and the instruction reports the finding so a strict consumer can refuse
it.  An href that only stops above or below the prose address is compatible.
"""

from lawvm.core.ir import LegalAddress
from lawvm.us_federal.amendatory import (
    PROSE_HREF_DISAGREEMENT_RULE_ID,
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
