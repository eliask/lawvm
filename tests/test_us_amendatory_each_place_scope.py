"""``each place`` / ``both places`` is read from the instruction prose only.

The all-occurrence selector (``occurrence=-1``) is an instruction about where
the strike applies.  The same words inside a struck or inserted operand are
payload and must not widen a single replacement to every occurrence.
"""

from pathlib import Path

from lawvm.us_federal.amendatory import EACH_PLACE_APPLIES_RULE_ID, lower_plaw_amendatory

_NS = "http://schemas.gpo.gov/xml/uslm"


def _plaw(body: str) -> bytes:
    return (
        f'<lawDoc xmlns="{_NS}"><meta><congress>116</congress>'
        "<docNumber>900</docNumber><approvedDate>2020-01-01</approvedDate>"
        f"</meta><main>{body}</main></lawDoc>"
    ).encode()


def _strike_insert(old: str, new: str, *, between: str = " ") -> bytes:
    return _plaw(
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United States '
        'Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        f"“<quotedText>{old}</quotedText>”{between}and "
        '<amendingAction type="insert">inserting</amendingAction> '
        f"“<quotedText>{new}</quotedText>”.</content></section>"
    )


def _selector_occurrence(blob: bytes) -> tuple[int, tuple[str, ...]]:
    report = lower_plaw_amendatory(blob)
    (op,) = report.operations()
    assert op.text_patch is not None
    return op.text_patch.selector.occurrence, op.provenance_tags


def test_each_place_in_the_inserted_operand_does_not_widen_the_selector() -> None:
    occurrence, tags = _selector_occurrence(
        _strike_insert("old", "old, applied in each place where the debtor resides")
    )
    assert occurrence != -1
    assert EACH_PLACE_APPLIES_RULE_ID not in tags


def test_both_places_in_the_struck_operand_does_not_widen_the_selector() -> None:
    occurrence, tags = _selector_occurrence(
        _strike_insert("in both places of business", "in the place of business")
    )
    assert occurrence != -1
    assert EACH_PLACE_APPLIES_RULE_ID not in tags


def test_each_place_in_the_instruction_prose_selects_every_occurrence() -> None:
    occurrence, tags = _selector_occurrence(
        _strike_insert("old", "new", between=" each place it appears ")
    )
    assert occurrence == -1
    assert EACH_PLACE_APPLIES_RULE_ID in tags


def test_both_places_in_the_instruction_prose_selects_every_occurrence() -> None:
    occurrence, tags = _selector_occurrence(
        _strike_insert("old", "new", between=" in both places it appears ")
    )
    assert occurrence == -1
    assert EACH_PLACE_APPLIES_RULE_ID in tags


def test_real_pl111_240_s2022b3_payload_each_place_does_not_widen_the_strike() -> None:
    # Exact USLM excerpt of PL 111-240 §2022.  (b)(3) strikes "and" at the end of
    # clause (ii) of section 168(k)(4)(D) and adds clauses whose inserted text
    # says "... each place it appears in subparagraph (A) thereof."  That
    # phrase is payload: the "and" strike is not an all-occurrence strike.
    # (a)(2) says "by striking "January 1, 2010" each place it appears" in its
    # own prose and stays an all-occurrence replacement.
    blob = (
        Path(__file__).parent / "fixtures" / "us_federal" / "PLAW-111publ240-s2022.xml"
    ).read_bytes()
    report = lower_plaw_amendatory(blob, proof_title="26")
    selectors = {}
    for op in report.operations():
        assert op.text_patch is not None
        selectors[(str(op.target), op.text_patch.selector.match_text)] = op
    struck_and = selectors[("title:26/section:168/subsection:k/paragraph:4", "and")]
    assert struck_and.text_patch is not None
    assert struck_and.text_patch.selector.occurrence != -1
    assert EACH_PLACE_APPLIES_RULE_ID not in struck_and.provenance_tags
    every_date = selectors[("title:26/section:168/subsection:k", "January 1, 2010")]
    assert every_date.text_patch is not None
    assert every_date.text_patch.selector.occurrence == -1
    assert EACH_PLACE_APPLIES_RULE_ID in every_date.provenance_tags


def test_page_stamp_inside_each_place_wording_keeps_every_occurrence() -> None:
    # PL 114-94 §1109(c)(5) is published as "each <page>129 STAT. 1344</page>
    # place it appears"; the Statutes-at-Large stamp is pagination, not text.
    occurrence, tags = _selector_occurrence(
        _strike_insert(
            "old",
            "new",
            between=' each <page identifier="/us/stat/129/1344">129 STAT. 1344</page> '
            "place it appears ",
        )
    )
    assert occurrence == -1
    assert EACH_PLACE_APPLIES_RULE_ID in tags
