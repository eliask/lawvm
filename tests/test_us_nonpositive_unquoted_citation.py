"""A non-positive target is never routed by a citation inside a quoted operand.

``resolve_nonpositive_target`` falls back to the unit text for a ``(N U.S.C. M)``
parenthetical when the target phrase has none.  That fallback reads only the
prose before the first quote mark: a citation in the struck or inserted text is
payload, not the target.
"""

from lawvm.us_federal.nonpositive import (
    RULE_PAREN,
    iter_nonpositive_targets,
    resolve_nonpositive_target,
)

_NS = "http://schemas.gpo.gov/xml/uslm"


def _plaw(content: str) -> bytes:
    return (
        f'<lawDoc xmlns="{_NS}"><meta><congress>116</congress>'
        "<docNumber>900</docNumber><approvedDate>2020-01-01</approvedDate></meta>"
        '<main><section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        f"<content>{content}</content></section></main></lawDoc>"
    ).encode()


_PAYLOAD_CITATION = (
    'Section 5 of the Securities Act of 1933 <amendingAction type="amend">is '
    'amended</amendingAction> by <amendingAction type="delete">striking</amendingAction> '
    "“<quotedText>old</quotedText>” and "
    '<amendingAction type="insert">inserting</amendingAction> '
    "“<quotedText>as defined in section 3 of such Act (15 U.S.C. 77c)</quotedText>”."
)


def test_payload_parenthetical_does_not_route_the_measured_target() -> None:
    witnesses = list(iter_nonpositive_targets(_plaw(_PAYLOAD_CITATION), title=15))
    assert witnesses
    for witness in witnesses:
        assert witness.rule_id != RULE_PAREN
        assert witness.paren_cite == ""
        assert witness.address is None or witness.address.path[1] != ("section", "77c")


def test_payload_parenthetical_does_not_route_the_direct_resolver() -> None:
    raw = (
        "Section 5 of the Securities Act of 1933 is amended by striking “old” and "
        "inserting “as defined in section 3 of such Act (15 U.S.C. 77c)”."
    )
    witness = resolve_nonpositive_target(
        target_phrase="Section 5 of the Securities Act of 1933",
        raw_text=raw,
    )
    assert witness.rule_id != RULE_PAREN
    assert witness.paren_cite == ""


def test_prose_parenthetical_before_the_operand_still_routes_the_target() -> None:
    raw = (
        "Section 5 of the Securities Act of 1933 (15 U.S.C. 77e) is amended by "
        "striking “old” and inserting “new (15 U.S.C. 77c)”."
    )
    witness = resolve_nonpositive_target(
        target_phrase="Section 5 of the Securities Act of 1933",
        raw_text=raw,
    )
    assert witness.rule_id == RULE_PAREN
    assert witness.address is not None
    assert witness.address.path == (("title", "15"), ("section", "77e"))
